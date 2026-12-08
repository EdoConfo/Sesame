"""Tests for the dataset download script, offline, against a local HTTP server."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import sys
import tarfile
import threading
import urllib.request
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "download_datasets.py"
ENV_VARS = ("SESAME_CONFIG", "SESAME_MODELS_DIR", "SESAME_DATA_DIR")
DEFAULT_NAMES = ["asvspoof2019-la", "ravdess"]
CONTENT = b"0123456789" * 100
HTTP_OK = 200
HTTP_PARTIAL_CONTENT = 206
HTTP_NOT_FOUND = 404
HTTP_RANGE_NOT_SATISFIABLE = 416

ArchiveBuilder = Callable[[dict[str, bytes]], bytes]


def load_script() -> ModuleType:
    """Import scripts/download_datasets.py, which is not part of the package."""
    spec = importlib.util.spec_from_file_location("download_datasets", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look the module up by name while the class is created.
    sys.modules["download_datasets"] = module
    spec.loader.exec_module(module)
    return module


download_datasets = load_script()


@dataclass
class FileServer:
    """State of the local HTTP server shared with its request handler.

    Attributes:
        url: Address of the server, without a trailing slash.
        files: Content served for each path, e.g. ``{"/a.zip": b"..."}``.
        honor_range: Whether range requests get only the bytes asked for.
        range_headers: Range header of every request, None when there was none.
    """

    url: str = ""
    files: dict[str, bytes] = field(default_factory=dict[str, bytes])
    honor_range: bool = True
    range_headers: list[str | None] = field(default_factory=list[str | None])


def make_handler(state: FileServer) -> type[BaseHTTPRequestHandler]:
    """Build a request handler that serves the files of ``state``."""

    class Handler(BaseHTTPRequestHandler):
        """Serve known paths, with or without range support, and 404 otherwise."""

        def do_GET(self) -> None:
            """Answer one GET request."""
            range_header = self.headers.get("Range")
            state.range_headers.append(range_header)
            content = state.files.get(self.path)
            if content is None:
                self.send_error(HTTP_NOT_FOUND)
                return
            status = HTTP_OK
            if range_header is not None and state.honor_range:
                start = int(range_header.removeprefix("bytes=").removesuffix("-"))
                if start >= len(content):
                    self.send_error(HTTP_RANGE_NOT_SATISFIABLE)
                    return
                content = content[start:]
                status = HTTP_PARTIAL_CONTENT
            self.send_response(status)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format: str, *args: object) -> None:
            """Keep the test output free of request logs."""

    return Handler


@pytest.fixture
def server() -> Iterator[FileServer]:
    """Run a local HTTP server on a free port for the duration of a test."""
    state = FileServer()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    state.url = f"http://127.0.0.1:{httpd.server_address[1]}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield state
    httpd.shutdown()
    httpd.server_close()
    thread.join()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every test independent of the variables set on the machine running it."""
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any request that is not sent to the local server."""
    real_urlopen = download_datasets.urllib.request.urlopen

    def local_only(
        request: str | urllib.request.Request, *args: object, **kwargs: object
    ) -> object:
        url = request if isinstance(request, str) else request.full_url
        assert url.startswith("http://127.0.0.1:"), f"unexpected request to {url}"
        return real_urlopen(request, *args, **kwargs)

    monkeypatch.setattr(download_datasets.urllib.request, "urlopen", local_only)


def names(datasets: list[Any]) -> list[str]:
    """Return the names of a list of datasets."""
    return [dataset.name for dataset in datasets]


def md5(content: bytes) -> str:
    """Return the MD5 checksum of some bytes as hexadecimal digits."""
    return hashlib.md5(content, usedforsecurity=False).hexdigest()


def zip_bytes(members: dict[str, bytes]) -> bytes:
    """Build a zip archive in memory with the given members."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, content in members.items():
            bundle.writestr(name, content)
    return buffer.getvalue()


def tar_bytes(members: dict[str, bytes]) -> bytes:
    """Build a gzipped tar archive in memory with the given members."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        for name, content in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            bundle.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def files_below(root: Path) -> list[str]:
    """List every file below a folder as sorted paths relative to it."""
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())


def fake_dataset(name: str, server: FileServer, filename: str, content: bytes) -> object:
    """Describe a one-file dataset served by the local server, with its checksum."""
    server.files[f"/{filename}"] = content
    remote = download_datasets.RemoteFile(
        url=f"{server.url}/{filename}", filename=filename, md5=md5(content)
    )
    return download_datasets.Dataset(
        name=name,
        description=f"{name} test data",
        license=f"{name} license",
        citation=f"{name} citation",
        source=(remote,),
    )


def test_default_selection() -> None:
    """Without options, ASVspoof 2019 LA and RAVDESS are selected."""
    assert names(download_datasets.select_datasets(None, set())) == DEFAULT_NAMES


@pytest.mark.parametrize(
    ("option", "name"), [("--with-asvspoof5", "asvspoof5"), ("--with-cremad", "cremad")]
)
def test_option_adds_dataset(option: str, name: str) -> None:
    """Each opt-in dataset is selected only with its option."""
    selected = names(download_datasets.select_datasets(None, {option}))
    assert name in selected
    assert set(DEFAULT_NAMES) < set(selected)
    assert len(selected) == len(DEFAULT_NAMES) + 1


def test_both_options_select_every_dataset() -> None:
    """With both options every dataset is selected, in the declared order."""
    selected = download_datasets.select_datasets(None, {"--with-asvspoof5", "--with-cremad"})
    assert names(selected) == names(list(download_datasets.DATASETS))


def test_only_selects_one_dataset() -> None:
    """--only selects just the named dataset, an opt-in one included."""
    assert names(download_datasets.select_datasets("cremad", set())) == ["cremad"]


def test_unknown_dataset_rejected() -> None:
    """An unknown name is an error."""
    with pytest.raises(download_datasets.DownloadError):
        download_datasets.select_datasets("timit", set())


def test_fetch_whole_file(tmp_path: Path, server: FileServer) -> None:
    """A new download asks for the whole file and leaves no partial file."""
    server.files["/data.bin"] = CONTENT
    destination = tmp_path / "data.bin"
    download_datasets.fetch(f"{server.url}/data.bin", destination)
    assert destination.read_bytes() == CONTENT
    assert server.range_headers == [None]
    assert not (tmp_path / "data.bin.part").exists()


def test_fetch_resumes_part_file(tmp_path: Path, server: FileServer) -> None:
    """An existing partial file is completed with a range request for the rest."""
    server.files["/data.bin"] = CONTENT
    (tmp_path / "data.bin.part").write_bytes(CONTENT[:300])
    destination = tmp_path / "data.bin"
    download_datasets.fetch(f"{server.url}/data.bin", destination)
    assert server.range_headers == ["bytes=300-"]
    assert destination.read_bytes() == CONTENT
    assert not (tmp_path / "data.bin.part").exists()


def test_fetch_starts_over_when_range_ignored(tmp_path: Path, server: FileServer) -> None:
    """A server that ignores the range sends the whole file, which replaces the partial one."""
    server.files["/data.bin"] = CONTENT
    server.honor_range = False
    (tmp_path / "data.bin.part").write_bytes(CONTENT[:300])
    destination = tmp_path / "data.bin"
    download_datasets.fetch(f"{server.url}/data.bin", destination)
    assert server.range_headers == ["bytes=300-"]
    assert destination.read_bytes() == CONTENT


def test_fetch_complete_part_file(tmp_path: Path, server: FileServer) -> None:
    """A complete partial file is kept when the server answers that the range is past the end."""
    server.files["/data.bin"] = CONTENT
    (tmp_path / "data.bin.part").write_bytes(CONTENT)
    destination = tmp_path / "data.bin"
    download_datasets.fetch(f"{server.url}/data.bin", destination)
    assert destination.read_bytes() == CONTENT


def test_fetch_keeps_part_file_after_error(tmp_path: Path, server: FileServer) -> None:
    """A failed download raises and keeps the partial file for the next run."""
    (tmp_path / "data.bin.part").write_bytes(CONTENT[:300])
    destination = tmp_path / "data.bin"
    with pytest.raises(download_datasets.DownloadError):
        download_datasets.fetch(f"{server.url}/missing.bin", destination)
    assert (tmp_path / "data.bin.part").read_bytes() == CONTENT[:300]
    assert not destination.exists()


def test_verify_keeps_matching_file(tmp_path: Path) -> None:
    """A file with the published checksum is kept."""
    path = tmp_path / "data.bin"
    path.write_bytes(CONTENT)
    download_datasets.verify(path, md5(CONTENT))
    assert path.is_file()


def test_verify_without_checksum(tmp_path: Path) -> None:
    """With no published checksum the file is kept as it is."""
    path = tmp_path / "data.bin"
    path.write_bytes(CONTENT)
    download_datasets.verify(path, None)
    assert path.is_file()


def test_verify_deletes_wrong_checksum(tmp_path: Path) -> None:
    """A file with a different checksum is deleted so the next run downloads it again."""
    path = tmp_path / "data.bin"
    path.write_bytes(CONTENT)
    with pytest.raises(download_datasets.DownloadError):
        download_datasets.verify(path, md5(b"something else"))
    assert not path.exists()


@pytest.mark.parametrize(("filename", "build"), [("a.zip", zip_bytes), ("a.tar.gz", tar_bytes)])
def test_extract_archive(tmp_path: Path, filename: str, build: ArchiveBuilder) -> None:
    """Zip and tar archives are extracted into the target folder, nested members included."""
    archive = tmp_path / filename
    archive.write_bytes(build({"top.txt": b"top", "inner/deep.txt": b"deep"}))
    target = tmp_path / "target"
    target.mkdir()
    download_datasets.extract(archive, target)
    assert files_below(target) == ["inner/deep.txt", "top.txt"]
    assert (target / "inner" / "deep.txt").read_bytes() == b"deep"


@pytest.mark.parametrize(("filename", "build"), [("a.zip", zip_bytes), ("a.tar.gz", tar_bytes)])
def test_extract_refuses_member_outside(
    tmp_path: Path, filename: str, build: ArchiveBuilder
) -> None:
    """A member that would land outside the folder stops the extraction and deletes the archive."""
    archive = tmp_path / filename
    archive.write_bytes(build({"../escaped.txt": b"bad"}))
    target = tmp_path / "target"
    target.mkdir()
    with pytest.raises(download_datasets.DownloadError):
        download_datasets.extract(archive, target)
    assert not (tmp_path / "escaped.txt").exists()
    assert files_below(target) == []
    assert not archive.exists()


def test_extract_damaged_archive(tmp_path: Path) -> None:
    """A damaged archive is an error and is deleted so the next run downloads it again."""
    archive = tmp_path / "a.zip"
    archive.write_bytes(b"not a zip")
    with pytest.raises(download_datasets.DownloadError):
        download_datasets.extract(archive, tmp_path)
    assert not archive.exists()


def test_present_dataset_skipped(
    tmp_path: Path, server: FileServer, capsys: pytest.CaptureFixture[str]
) -> None:
    """A dataset whose folder exists is not downloaded again, but its terms are printed."""
    dataset = fake_dataset("demo", server, "a.zip", zip_bytes({"clip.txt": b"x"}))
    (tmp_path / "demo").mkdir()
    folder = download_datasets.download_dataset(dataset, tmp_path)
    assert folder == tmp_path / "demo"
    assert server.range_headers == []
    output = capsys.readouterr().out
    assert "demo license" in output
    assert "demo citation" in output


def test_partial_renamed_on_success(tmp_path: Path, server: FileServer) -> None:
    """A complete dataset is extracted, cleaned of its downloads and renamed."""
    dataset = fake_dataset("demo", server, "a.zip", zip_bytes({"clips/one.txt": b"x"}))
    folder = download_datasets.download_dataset(dataset, tmp_path)
    assert folder == tmp_path / "demo"
    assert files_below(folder) == ["clips/one.txt"]
    assert not (tmp_path / "demo.partial").exists()


def test_plain_file_kept_as_is(tmp_path: Path, server: FileServer) -> None:
    """A file that is not an archive is moved into the dataset folder unchanged."""
    dataset = fake_dataset("demo", server, "README.txt", b"read me")
    folder = download_datasets.download_dataset(dataset, tmp_path)
    assert (folder / "README.txt").read_bytes() == b"read me"


def test_partial_kept_after_failure(tmp_path: Path, server: FileServer) -> None:
    """A failed download keeps the partial folder and creates no dataset folder."""
    dataset = fake_dataset("demo", server, "a.zip", zip_bytes({"clip.txt": b"x"}))
    del server.files["/a.zip"]
    with pytest.raises(download_datasets.DownloadError):
        download_datasets.download_dataset(dataset, tmp_path)
    assert (tmp_path / "demo.partial").is_dir()
    assert not (tmp_path / "demo").exists()


def test_failed_checksum_keeps_partial(tmp_path: Path, server: FileServer) -> None:
    """A download with the wrong checksum is deleted and the dataset stays partial."""
    dataset = fake_dataset("demo", server, "a.zip", zip_bytes({"clip.txt": b"x"}))
    server.files["/a.zip"] = zip_bytes({"clip.txt": b"changed"})
    with pytest.raises(download_datasets.DownloadError):
        download_datasets.download_dataset(dataset, tmp_path)
    assert files_below(tmp_path / "demo.partial") == []
    assert not (tmp_path / "demo").exists()


def test_nothing_written_outside_data_folder(
    tmp_path: Path, server: FileServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every file the script writes is inside its dataset folder in the data folder."""
    datasets = (
        fake_dataset("first", server, "a.zip", zip_bytes({"one.txt": b"1"})),
        fake_dataset("second", server, "b.tar.gz", tar_bytes({"two.txt": b"2"})),
    )
    monkeypatch.setattr(download_datasets, "DATASETS", datasets)
    data_dir = tmp_path / "data"
    monkeypatch.setenv("SESAME_DATA_DIR", str(data_dir))
    assert download_datasets.main([]) == 0
    assert [path.name for path in tmp_path.iterdir()] == ["data"]
    assert files_below(data_dir) == ["datasets/first/one.txt", "datasets/second/two.txt"]


def test_main_reads_folder_from_env_and_prints_terms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The data folder comes from SESAME_DATA_DIR and every dataset's terms are printed."""
    for name in DEFAULT_NAMES:
        (tmp_path / "datasets" / name).mkdir(parents=True)
    monkeypatch.setenv("SESAME_DATA_DIR", str(tmp_path))
    assert download_datasets.main([]) == 0
    output = capsys.readouterr().out
    for dataset in download_datasets.select_datasets(None, set()):
        assert dataset.license in output
        assert dataset.citation in output


def test_main_returns_1_on_failed_download(
    tmp_path: Path, server: FileServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed download returns 1 and keeps the partial folder."""
    dataset = fake_dataset("demo", server, "a.zip", zip_bytes({"clip.txt": b"x"}))
    del server.files["/a.zip"]
    monkeypatch.setattr(download_datasets, "DATASETS", (dataset,))
    monkeypatch.setenv("SESAME_DATA_DIR", str(tmp_path))
    assert download_datasets.main([]) == 1
    assert (tmp_path / "datasets" / "demo.partial").is_dir()


def test_main_returns_2_on_wrong_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A configuration file that cannot be read returns 2 and writes nothing."""
    monkeypatch.setenv("SESAME_CONFIG", str(tmp_path / "missing.yaml"))
    assert download_datasets.main([]) == 2
    assert list(tmp_path.iterdir()) == []


def test_main_rejects_unknown_option_value() -> None:
    """An unknown dataset name on the command line exits with code 2."""
    with pytest.raises(SystemExit) as raised:
        download_datasets.main(["--only", "timit"])
    assert raised.value.code == 2
