"""Tests for the admin use case: users, thresholds, demo mode and Whisper engine."""

import math
from dataclasses import replace

import pytest

from sesame.adapters.crypto.fake import FakeNameCipher, FakeNameKeyer
from sesame.adapters.storage.memory import MemoryProfileStore
from sesame.config import AsrEngine, Settings, load_settings
from sesame.domain.models import Language, Profile, StoredAnswer
from sesame.ports.crypto import DecryptionError
from sesame.ports.storage import ProfileNotFoundError
from sesame.services.admin import (
    AdminService,
    EngineUnavailableError,
    EnrolledUser,
    InvalidThresholdsError,
    Thresholds,
)

CIPHER = FakeNameCipher()
KEYER = FakeNameKeyer()
BOTH_ENGINES: tuple[AsrEngine, ...] = ("faster_whisper", "mlx_whisper")


def _profile(profile_id: str, name: str, language: Language = "en") -> Profile:
    """Build a profile whose name is stored as the fake ciphertext.

    Args:
        profile_id: Identifier of the profile.
        name: Normalized claimed name.
        language: Preferred language of the user.

    Returns:
        The profile, with one placeholder answer.
    """
    answer = StoredAnswer(
        question_id="q01",
        answer_hash=b"hash",
        salt=b"salt",
        embedding_ciphertext=None,
        is_duress=False,
    )
    return Profile(
        id=profile_id,
        name_key=KEYER.name_key(name),
        name_ciphertext=CIPHER.encrypt_name(name),
        language=language,
        name_embedding_ciphertext=b"voiceprint",
        prosody_baseline_ciphertext=b"baseline",
        embedding_model="test-encoder",
        answers=(answer,),
    )


@pytest.fixture
def settings() -> Settings:
    """Return the default settings from the configuration file."""
    return load_settings()


@pytest.fixture
def profiles() -> MemoryProfileStore:
    """Return a store holding two users, enrolled in reverse alphabetical order."""
    store = MemoryProfileStore()
    store.add(_profile("profile-mario", "mario rossi", "it"))
    store.add(_profile("profile-alice", "alice smith"))
    return store


@pytest.fixture
def admin(settings: Settings, profiles: MemoryProfileStore) -> AdminService:
    """Return the service on a machine where only faster-whisper runs."""
    return AdminService(settings, profiles, CIPHER, available_engines=("faster_whisper",))


def test_list_users_decrypts_names_sorted(admin: AdminService) -> None:
    """The list shows each decrypted name with its identifier and language, sorted by name."""
    assert admin.list_users() == (
        EnrolledUser(id="profile-alice", name="alice smith", language="en"),
        EnrolledUser(id="profile-mario", name="mario rossi", language="it"),
    )


def test_list_users_is_empty_without_profiles(settings: Settings) -> None:
    """With nobody enrolled the list is empty."""
    service = AdminService(settings, MemoryProfileStore(), CIPHER, BOTH_ENGINES)

    assert service.list_users() == ()


def test_list_users_reports_an_undecryptable_name(settings: Settings) -> None:
    """A name that the cipher cannot decrypt is reported, never shown as garbage."""
    store = MemoryProfileStore()
    broken = _profile("profile-broken", "eve")
    store.add(
        Profile(
            id=broken.id,
            name_key=broken.name_key,
            name_ciphertext=b"not a ciphertext",
            language=broken.language,
            name_embedding_ciphertext=broken.name_embedding_ciphertext,
            prosody_baseline_ciphertext=broken.prosody_baseline_ciphertext,
            embedding_model=broken.embedding_model,
            answers=broken.answers,
        )
    )
    service = AdminService(settings, store, CIPHER, BOTH_ENGINES)

    with pytest.raises(DecryptionError):
        service.list_users()


def test_delete_user_removes_the_profile(admin: AdminService, profiles: MemoryProfileStore) -> None:
    """Deleting a user removes the profile, answers included, and keeps the others."""
    admin.delete_user("profile-mario")

    assert profiles.get_by_name_key(KEYER.name_key("mario rossi")) is None
    assert [user.id for user in admin.list_users()] == ["profile-alice"]


def test_delete_unknown_user_is_rejected(admin: AdminService) -> None:
    """Deleting an identifier that is not stored fails and changes nothing."""
    with pytest.raises(ProfileNotFoundError):
        admin.delete_user("profile-nobody")

    assert len(admin.list_users()) == 2


def _valid_t_final(settings: Settings) -> float:
    """Return a t_final other than the current one that only the voice can reach."""
    weights = settings.verification.weights
    return (weights.answers + weights.digits + settings.verification.t_final) / 2


def test_thresholds_start_from_the_file(admin: AdminService, settings: Settings) -> None:
    """Before any change the thresholds are those of the configuration file."""
    verification = settings.verification

    assert admin.thresholds() == Thresholds(
        t_low=verification.t_low,
        t_high=verification.t_high,
        t_final=verification.t_final,
        t_voice=verification.t_voice,
    )


def test_set_thresholds_changes_only_the_given_ones(
    admin: AdminService, settings: Settings
) -> None:
    """Thresholds left out keep their value, and the settings in use follow the change."""
    new_t_final = _valid_t_final(settings)

    result = admin.set_thresholds(t_final=new_t_final)

    assert result == Thresholds(
        t_low=settings.verification.t_low,
        t_high=settings.verification.t_high,
        t_final=new_t_final,
        t_voice=settings.verification.t_voice,
    )
    assert admin.thresholds() == result
    assert admin.settings.verification.t_final == new_t_final


def test_set_thresholds_changes_t_voice(admin: AdminService) -> None:
    """The voice threshold changes alone, and the settings in use follow it."""
    before = admin.thresholds()
    new_t_voice = before.t_voice / 2

    result = admin.set_thresholds(t_voice=new_t_voice)

    assert result == replace(before, t_voice=new_t_voice)
    assert admin.settings.verification.t_voice == new_t_voice


@pytest.mark.parametrize("value", [-0.1, 1.1, math.nan])
def test_set_thresholds_rejects_invalid_t_voice(admin: AdminService, value: float) -> None:
    """A voice threshold outside [0, 1] is rejected and nothing changes."""
    before = admin.thresholds()

    with pytest.raises(InvalidThresholdsError):
        admin.set_thresholds(t_voice=value)

    assert admin.thresholds() == before


def test_set_thresholds_accepts_equal_step_up_bounds(admin: AdminService) -> None:
    """`t_low` equal to `t_high` is allowed: the middle zone is simply empty."""
    middle = admin.thresholds().t_high

    assert admin.set_thresholds(t_low=middle, t_high=middle).t_low == middle


def test_set_thresholds_rejects_t_low_above_t_high(admin: AdminService) -> None:
    """`t_low` above `t_high` is rejected and the thresholds stay as they were."""
    before = admin.thresholds()

    with pytest.raises(InvalidThresholdsError):
        admin.set_thresholds(t_low=before.t_high + 1.0)
    with pytest.raises(InvalidThresholdsError):
        admin.set_thresholds(t_low=0.9, t_high=0.1)

    assert admin.thresholds() == before


def test_set_thresholds_rejects_t_final_reached_without_voice(
    admin: AdminService, settings: Settings
) -> None:
    """A t_final that answers and digits alone reach is rejected and nothing changes."""
    before = admin.thresholds()
    weights = settings.verification.weights

    with pytest.raises(InvalidThresholdsError):
        admin.set_thresholds(t_final=weights.answers + weights.digits)

    assert admin.thresholds() == before


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_set_thresholds_rejects_non_finite_values(admin: AdminService, value: float) -> None:
    """A threshold that is not a finite number is rejected and nothing changes."""
    before = admin.thresholds()

    with pytest.raises(InvalidThresholdsError):
        admin.set_thresholds(t_final=value)

    assert admin.thresholds() == before


def test_runtime_changes_stay_in_memory(admin: AdminService, settings: Settings) -> None:
    """Changes never reach the file: a new service from the file starts from its values."""
    admin.set_thresholds(
        t_final=_valid_t_final(settings), t_voice=settings.verification.t_voice / 2
    )
    admin.set_demo_mode(not settings.demo_mode)

    reloaded = load_settings()

    assert reloaded == settings
    assert AdminService(reloaded, MemoryProfileStore(), CIPHER, BOTH_ENGINES).settings == settings


def test_set_demo_mode_turns_it_on_and_off(admin: AdminService) -> None:
    """Demo mode follows the last request and nothing else in the settings changes."""
    start = admin.settings

    admin.set_demo_mode(True)
    assert admin.settings.demo_mode is True
    admin.set_demo_mode(False)
    assert admin.settings.demo_mode is False

    assert admin.settings.verification == start.verification
    assert admin.settings.asr == start.asr


def test_available_engines_are_listed(settings: Settings) -> None:
    """The engines given by the wiring are listed in a stable order."""
    service = AdminService(
        settings, MemoryProfileStore(), CIPHER, ("mlx_whisper", "faster_whisper")
    )

    assert service.available_engines() == BOTH_ENGINES


def test_switch_engine_to_an_available_one(settings: Settings) -> None:
    """Switching to an engine that runs here changes only the engine in use."""
    service = AdminService(settings, MemoryProfileStore(), CIPHER, BOTH_ENGINES)

    assert service.switch_engine("mlx_whisper") == "mlx_whisper"
    assert service.settings.asr.engine == "mlx_whisper"
    assert service.settings.asr.model == settings.asr.model
    assert service.switch_engine("faster_whisper") == "faster_whisper"
    assert service.settings.asr.engine == "faster_whisper"


@pytest.mark.parametrize("engine", ["mlx_whisper", "whisper_cpp", ""])
def test_switch_engine_rejects_unavailable_ones(admin: AdminService, engine: str) -> None:
    """An engine that cannot run here, or does not exist, is rejected and nothing changes."""
    before = admin.settings.asr.engine

    with pytest.raises(EngineUnavailableError):
        admin.switch_engine(engine)

    assert admin.settings.asr.engine == before
