# Storage adapters

Implementations of the ports in `sesame/ports/storage.py`:

| Port | What it keeps |
| --- | --- |
| `ProfileStore` | Enrolled profiles, unique by identifier and by name key |
| `AttemptStore` | Verification attempts, their ground truth in demo mode, and the lockout state of each claimed name |

Every store is keyed by the keyed hash (HMAC) of the claimed name and only ever receives name
keys and ciphertexts: never a name, an answer or a voiceprint in clear.

## In memory (`memory.py`) — tests and fake profile

`MemoryProfileStore` and `MemoryAttemptStore` keep everything in the memory of the process, so
tests, the services and the API run with no database and no secret. Everything is lost when the
process stops. This is the default backend (`storage.backend: memory` in
`config/default.yaml`).

Attempt identifiers follow a sequence (`attempt-1`, `attempt-2`, ...), so tests are repeatable.
`MemoryAttemptStore.label_of` reads back a label set with `set_label`; it is not part of the
port and only lets tests check what was stored.

## Contract suite

Every adapter here must pass the contract suite in `tests/contracts/test_storage.py`. To run it
against a new adapter, subclass the contract classes in `tests/adapters/storage/` and override
`make_adapter`, as `tests/adapters/storage/test_memory.py` does for the in-memory stores:

```python
class TestMyProfileStore(ProfileStoreContract):
    def make_adapter(self) -> ProfileStore:
        return MyProfileStore()
```

Each test calls `make_adapter` for a new store and expects it to be empty.
