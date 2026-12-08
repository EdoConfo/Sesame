# pyright: strict
"""Download the public datasets used in the experiments into the shared data folder.

The folder is the one named by ``SESAME_DATA_DIR`` (default ``~/sesame-data``),
outside the repository, so every working copy on the computer shares one copy. Each
dataset goes into ``<data folder>/datasets/<name>/``. It is first built in
``<name>.partial`` and renamed when complete, so a dataset counts as present only
once fully downloaded. Inside the partial folder every file is downloaded into
``<file>.part`` and resumed from where it stopped, checked against its published
MD5 checksum when there is one, then extracted; an interrupted run resumes when the
script is run again. The license and the citation of every selected dataset are
printed, also when the dataset is already present.

Usage, from the repository root:
    uv run --project system/backend python scripts/download_datasets.py
    uv run --project system/backend python scripts/download_datasets.py --with-cremad
    uv run --project system/backend python scripts/download_datasets.py --only ravdess
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from sesame.config import ConfigError, load_settings

DATASETS_FOLDER = "datasets"
PARTIAL_SUFFIX = ".partial"
PART_SUFFIX = ".part"
DONE_SUFFIX = ".done"
DOWNLOADS_FOLDER = ".downloads"
DOWNLOAD_CHUNK_BYTES = 1 << 20
REQUEST_TIMEOUT_SECONDS = 60
HTTP_PARTIAL_CONTENT = 206
HTTP_RANGE_NOT_SATISFIABLE = 416
PROGRESS_EVERY_FILES = 500
ZIP_SUFFIX = ".zip"
TAR_SUFFIXES = (".tar", ".tar.gz", ".tgz")


class DownloadError(Exception):
    """Raised when a dataset cannot be downloaded, verified or extracted."""


@dataclass(frozen=True)
class RemoteFile:
    """One file of a dataset at a fixed URL.

    Attributes:
        url: Address of the file, pinned to a record or version.
        filename: Name of the file once downloaded.
        md5: Published MD5 checksum as 32 hexadecimal digits, or None if none is published.
    """

    url: str
    filename: str
    md5: str | None = None

    @property
    def is_archive(self) -> bool:
        """Tell whether the file is an archive to extract.

        Returns:
            True for zip and tar files, False for files kept as they are.
        """
        return self.filename.endswith((ZIP_SUFFIX, *TAR_SUFFIXES))


@dataclass(frozen=True)
class LfsFolder:
    """A folder of a GitHub repository whose files are stored with Git LFS.

    Attributes:
        repo: Repository on GitHub, as ``owner/name``.
        commit: Commit of the repository, pinned so every computer gets the same files.
        folder: Folder inside the repository; it keeps its name inside the dataset folder.
    """

    repo: str
    commit: str
    folder: str


@dataclass(frozen=True)
class Dataset:
    """One public dataset and where it comes from.

    Attributes:
        name: Name used with ``--only`` and as the folder inside ``datasets/``.
        description: What the dataset is used for, printed before downloading it.
        license: License of the dataset, with the address of its text.
        citation: Reference to cite when the dataset is used.
        source: The files to download.
        option: Option that adds the dataset to a run, or None if it is always downloaded.
    """

    name: str
    description: str
    license: str
    citation: str
    source: tuple[RemoteFile, ...] | LfsFolder
    option: str | None = None


def zenodo_file(record: str, filename: str, md5: str) -> RemoteFile:
    """Describe a file of a Zenodo record.

    Args:
        record: Number of the record, which pins its version.
        filename: Name of the file in the record.
        md5: MD5 checksum published by Zenodo for the file.

    Returns:
        The file with its download address.
    """
    url = f"https://zenodo.org/api/records/{record}/files/{filename}/content"
    return RemoteFile(url=url, filename=filename, md5=md5)


ASVSPOOF5_RECORD = "14498691"
# Checksums as listed by the Zenodo record, version v0.1.
ASVSPOOF5_FILES: tuple[tuple[str, str], ...] = (
    ("README.txt", "784002b8449ba1eeecc042bfad285de7"),
    ("LICENSE.txt", "9cbefc63251e8cbc8eb22e62cd6fe584"),
    ("ASVspoof5_protocols.tar.gz", "865d0e894ea9f686f0f37e5ae3ae3616"),
    ("flac_T_aa.tar", "b0cc86b14826a7701b52aad4f53daf9c"),
    ("flac_T_ab.tar", "d05be3f4be7a343fdbdd0ed29fdff2e1"),
    ("flac_T_ac.tar", "70d1ba4ad75a20aef3dae541fbd321e3"),
    ("flac_T_ad.tar", "c9bb56af2cc410d98338d74babcb95c9"),
    ("flac_T_ae.tar", "a3969816982f3e52300d6147ad796df7"),
    ("flac_D_aa.tar", "df0be44957623991028cce59792beb17"),
    ("flac_D_ab.tar", "1e8cd685d89b64502692f1bcf1a13db3"),
    ("flac_D_ac.tar", "5e0031f08c30e4bdbf0c59f91b2d662b"),
    ("flac_E_aa.tar", "a8c800766f3d4ef87971e2b4f29663e2"),
    ("flac_E_ab.tar", "c35064188f54f07c87aba58de22534a0"),
    ("flac_E_ac.tar", "ed7cbcd1b2847998b72472ddf6b445e3"),
    ("flac_E_ad.tar", "626a080e994b05df49c577d7b3dede8d"),
    ("flac_E_ae.tar", "05f19a5e64fa556714ae1b38eb2ea70b"),
    ("flac_E_af.tar", "2ca2f52a3bbf827f7ec155ecb47e85d6"),
    ("flac_E_ag.tar", "671200b5de2fc1e74a563b07b057af8f"),
    ("flac_E_ah.tar", "eaf885b1299a61eb07f71e82e96dba37"),
    ("flac_E_ai.tar", "b2625683bf440abae2af901a45542ad9"),
    ("flac_E_aj.tar", "c50281c8233af6f3b0899604d21ade44"),
)

DATASETS: tuple[Dataset, ...] = (
    Dataset(
        name="asvspoof2019-la",
        description="ASVspoof 2019 logical access (synthetic and converted speech)",
        license=(
            "Open Data Commons Attribution License (ODC-By) 1.0, "
            "https://opendatacommons.org/licenses/by/1.0/"
        ),
        citation=(
            "J. Yamagishi, M. Todisco, M. Sahidullah, H. Delgado, X. Wang, N. Evans, "
            "T. Kinnunen, K. A. Lee, V. Vestman, A. Nautsch. ASVspoof 2019: The 3rd "
            "Automatic Speaker Verification Spoofing and Countermeasures Challenge "
            "database. University of Edinburgh, CSTR, 2019. doi:10.7488/ds/2555"
        ),
        source=(
            # The address and the checksum are the ones listed for LA.zip on the
            # DataShare item page; the old /bitstream/handle/ link only redirects here.
            RemoteFile(
                url=(
                    "https://datashare.ed.ac.uk/bitstreams/"
                    "a9f87c35-f055-4015-80e2-2fdff0d46269/download"
                ),
                filename="LA.zip",
                md5="30c98f11d8b2bc21f2c257bfd78bb5c5",
            ),
        ),
    ),
    Dataset(
        name="asvspoof5",
        description="ASVspoof 5 (spoofing and deepfake speech, about 142 GB)",
        license=(
            "Open Data Commons Attribution License (ODC-By) 1.0, "
            "https://opendatacommons.org/licenses/by/1.0/; bona fide speech under "
            "CC BY 4.0, https://creativecommons.org/licenses/by/4.0/"
        ),
        citation=(
            "X. Wang, H. Delgado, H. Tak, J. Jung, H. Shim, M. Todisco, I. Kukanov, "
            "X. Liu, M. Sahidullah, T. Kinnunen, N. Evans, K. A. Lee, J. Yamagishi. "
            "ASVspoof 5: crowdsourced speech data, deepfakes, and adversarial attacks "
            "at scale. Proc. ASVspoof 2024 Workshop, 1-8, 2024. "
            "doi:10.21437/ASVspoof.2024-1"
        ),
        source=tuple(
            zenodo_file(ASVSPOOF5_RECORD, filename, md5) for filename, md5 in ASVSPOOF5_FILES
        ),
        # Opt-in: it is far larger than every other dataset together.
        option="--with-asvspoof5",
    ),
    Dataset(
        name="ravdess",
        description="RAVDESS emotional speech, audio only (about 200 MB)",
        license="CC BY-NC-SA 4.0, https://creativecommons.org/licenses/by-nc-sa/4.0/",
        citation=(
            "S. R. Livingstone, F. A. Russo. The Ryerson Audio-Visual Database of "
            "Emotional Speech and Song (RAVDESS): A dynamic, multimodal set of facial "
            "and vocal expressions in North American English. PLoS ONE 13(5): "
            "e0196391, 2018. doi:10.1371/journal.pone.0196391"
        ),
        source=(
            # Only the speech recordings: the songs and the videos are not used.
            zenodo_file(
                "1188976", "Audio_Speech_Actors_01-24.zip", "bc696df654c87fed845eb13823edef8a"
            ),
        ),
    ),
    Dataset(
        name="cremad",
        description="CREMA-D emotional speech, WAV audio only",
        license=(
            "Open Database License (ODbL) 1.0, "
            "https://opendatacommons.org/licenses/odbl/1.0/; contents under the "
            "Database Contents License 1.0, https://opendatacommons.org/licenses/dbcl/1.0/"
        ),
        citation=(
            "H. Cao, D. G. Cooper, M. K. Keutmann, R. C. Gur, A. Nenkova, R. Verma. "
            "CREMA-D: Crowd-sourced Emotional Multimodal Actors Dataset. IEEE "
            "Transactions on Affective Computing 5(4): 377-390, 2014. "
            "doi:10.1109/TAFFC.2014.2336244"
        ),
        source=LfsFolder(
            repo="CheyneyComputerScience/CREMA-D",
            commit="1658cd342dff90010aa843eaeebd53610a08b1dc",
            folder="AudioWAV",
        ),
        option="--with-cremad",
    ),
)


def option_dest(option: str) -> str:
    """Turn a command-line option into the name of its parsed attribute.

    Args:
        option: Option as typed, e.g. ``--with-cremad``.

    Returns:
        The attribute name, e.g. ``with_cremad``.
    """
    return option.removeprefix("--").replace("-", "_")


def select_datasets(only: str | None, enabled_options: set[str]) -> list[Dataset]:
    """Choose the datasets to download.

    Args:
        only: Name of the single dataset to download, or None for the usual selection.
        enabled_options: Options given on the command line, e.g. ``{"--with-cremad"}``.

    Returns:
        The datasets to download, in the order of ``DATASETS``: with ``only`` that
        dataset alone, otherwise every dataset without an option plus those whose
        option is enabled.

    Raises:
        DownloadError: If ``only`` names a dataset that does not exist.
    """
    if only is None:
        return [
            dataset
            for dataset in DATASETS
            if dataset.option is None or dataset.option in enabled_options
        ]
    for dataset in DATASETS:
        if dataset.name == only:
            return [dataset]
    names = ", ".join(dataset.name for dataset in DATASETS)
    raise DownloadError(f"Unknown dataset '{only}'. Choose one of: {names}.")


def ensure_inside(path: Path, root: Path) -> Path:
    """Check that a path stays inside a folder.

    Args:
        path: Path about to be written.
        root: Folder the path must stay in.

    Returns:
        The path, unchanged.

    Raises:
        DownloadError: If the path resolves outside the folder, e.g. through ``..``.
    """
    if not path.resolve().is_relative_to(root.resolve()):
        raise DownloadError(f"Refusing to write {path}: it is outside {root}.")
    return path


def fetch(url: str, destination: Path) -> None:
    """Download a URL into a file, resuming an earlier interrupted download.

    The bytes go into ``<destination>.part``, which is renamed only once the
    server has sent everything; if it already exists, the download asks the server
    for the rest only.

    Args:
        url: Address to download.
        destination: File that receives the content.

    Raises:
        DownloadError: If the download fails; the partial file is kept.
    """
    part = destination.with_name(f"{destination.name}{PART_SUFFIX}")
    offset = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            # A server that ignores the range sends the whole file again.
            resumed = offset > 0 and response.status == HTTP_PARTIAL_CONTENT
            with part.open("ab" if resumed else "wb") as file:
                shutil.copyfileobj(response, file, DOWNLOAD_CHUNK_BYTES)
    except urllib.error.HTTPError as error:
        # Asking for the bytes after the end means the partial file is already complete.
        if not (offset > 0 and error.code == HTTP_RANGE_NOT_SATISFIABLE):
            raise DownloadError(f"Cannot download {url}: {error}") from error
    except OSError as error:
        raise DownloadError(f"Cannot download {url}: {error}") from error
    part.replace(destination)


def md5_of(path: Path) -> str:
    """Compute the MD5 checksum of a file.

    Args:
        path: File to read.

    Returns:
        The checksum as 32 lower-case hexadecimal digits.
    """
    # MD5 only because it is what the publishers list; it guards against corruption.
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as file:
        while chunk := file.read(DOWNLOAD_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def verify(path: Path, expected_md5: str | None) -> None:
    """Check a downloaded file against its published checksum, if there is one.

    Args:
        path: Downloaded file.
        expected_md5: Published checksum, or None to skip the check.

    Raises:
        DownloadError: If the checksum differs; the file is deleted so the next run
            downloads it again.
    """
    if expected_md5 is None:
        return
    actual = md5_of(path)
    if actual != expected_md5:
        path.unlink()
        raise DownloadError(
            f"Checksum mismatch for {path.name}: expected {expected_md5}, got {actual}."
        )


def extract(archive: Path, target: Path) -> None:
    """Extract a zip or tar archive into a folder, refusing members that leave it.

    Args:
        archive: Archive to extract.
        target: Folder that receives the content.

    Raises:
        DownloadError: If the archive is damaged or a member would land outside the
            folder; the archive is deleted so the next run downloads it again.
    """
    try:
        if archive.name.endswith(ZIP_SUFFIX):
            with zipfile.ZipFile(archive) as bundle:
                for member in bundle.namelist():
                    ensure_inside(target / member, target)
                bundle.extractall(target)
        else:
            with tarfile.open(archive) as bundle:
                # The "data" filter rejects absolute paths, links out of the folder and devices.
                bundle.extractall(target, filter="data")
    except (zipfile.BadZipFile, tarfile.TarError, DownloadError, OSError) as error:
        archive.unlink(missing_ok=True)
        raise DownloadError(f"Cannot extract {archive.name}: {error}") from error


def install_file(remote: RemoteFile, partial: Path) -> None:
    """Download, verify and extract one file of a dataset, unless it is already done.

    Args:
        remote: File to install.
        partial: Partial folder of the dataset.

    Raises:
        DownloadError: If a step fails; the next run resumes from that step.
    """
    downloads = partial / DOWNLOADS_FOLDER
    marker = downloads / f"{remote.filename}{DONE_SUFFIX}"
    if marker.exists():
        print(f"       {remote.filename}: already done", flush=True)
        return
    downloads.mkdir(parents=True, exist_ok=True)
    downloaded = ensure_inside(downloads / remote.filename, partial)
    if not downloaded.exists():
        print(f"       {remote.filename}: downloading", flush=True)
        fetch(remote.url, downloaded)
    verify(downloaded, remote.md5)
    if remote.is_archive:
        print(f"       {remote.filename}: extracting", flush=True)
        extract(downloaded, partial)
        downloaded.unlink()
    else:
        downloaded.replace(ensure_inside(partial / remote.filename, partial))
    marker.touch()


def read_json(url: str) -> object:
    """Download and parse a JSON document.

    Args:
        url: Address of the document.

    Returns:
        The parsed document.

    Raises:
        DownloadError: If the request fails or the answer is not JSON.
    """
    try:
        with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return cast(object, json.load(response))
    except (OSError, ValueError) as error:
        raise DownloadError(f"Cannot read {url}: {error}") from error


def list_lfs_folder(source: LfsFolder) -> list[str]:
    """List the names of the files in a folder of a GitHub repository.

    Args:
        source: Repository, commit and folder.

    Returns:
        The file names, sorted.

    Raises:
        DownloadError: If the listing cannot be read or is incomplete.
    """
    url = f"https://api.github.com/repos/{source.repo}/git/trees/{source.commit}:{source.folder}"
    listing = read_json(url)
    if not isinstance(listing, dict):
        raise DownloadError(f"Unexpected answer from {url}.")
    tree = cast(dict[str, object], listing)
    entries = tree.get("tree")
    if tree.get("truncated") is not False or not isinstance(entries, list):
        raise DownloadError(f"Incomplete file list from {url}.")
    names: list[str] = []
    for entry in cast(list[object], entries):
        if not isinstance(entry, dict):
            raise DownloadError(f"Unexpected answer from {url}.")
        item = cast(dict[str, object], entry)
        path = item.get("path")
        if item.get("type") == "blob" and isinstance(path, str):
            names.append(path)
    return sorted(names)


def install_lfs_folder(source: LfsFolder, partial: Path) -> None:
    """Download every file of a Git LFS folder that is not present yet.

    No checksum is published for these files, so each is only checked to be
    complete; files already present are skipped.

    Args:
        source: Repository, commit and folder.
        partial: Partial folder of the dataset.

    Raises:
        DownloadError: If a file cannot be downloaded; the next run resumes it.
    """
    names = list_lfs_folder(source)
    folder = partial / source.folder
    folder.mkdir(parents=True, exist_ok=True)
    base = f"https://media.githubusercontent.com/media/{source.repo}/{source.commit}"
    for index, name in enumerate(names, start=1):
        destination = ensure_inside(folder / name, partial)
        if not destination.exists():
            fetch(f"{base}/{source.folder}/{name}", destination)
        if index % PROGRESS_EVERY_FILES == 0 or index == len(names):
            print(f"       {index}/{len(names)} files", flush=True)


def print_terms(dataset: Dataset) -> None:
    """Print the license and the citation of a dataset.

    Args:
        dataset: Dataset to describe.
    """
    print(f"       License:  {dataset.license}", flush=True)
    print(f"       Citation: {dataset.citation}", flush=True)


def download_dataset(dataset: Dataset, datasets_dir: Path) -> Path:
    """Download one dataset into its folder, unless it is already there.

    Args:
        dataset: Dataset to download.
        datasets_dir: Folder of every dataset inside the shared data folder.

    Returns:
        The folder of the dataset.

    Raises:
        DownloadError: If a download fails; the partial folder is kept so the next
            run resumes it.
    """
    final = datasets_dir / dataset.name
    if final.is_dir():
        print(f"[skip] {dataset.name}: already present", flush=True)
        print_terms(dataset)
        return final
    print(f"[get]  {dataset.name}: {dataset.description}", flush=True)
    print_terms(dataset)
    partial = datasets_dir / f"{dataset.name}{PARTIAL_SUFFIX}"
    partial.mkdir(parents=True, exist_ok=True)
    if isinstance(dataset.source, LfsFolder):
        install_lfs_folder(dataset.source, partial)
    else:
        for remote in dataset.source:
            install_file(remote, partial)
    # Only the completion markers are left in it.
    shutil.rmtree(partial / DOWNLOADS_FOLDER, ignore_errors=True)
    partial.rename(final)
    return final


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Read the command-line options.

    Args:
        argv: Arguments without the program name, or None for ``sys.argv``.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(
        description="Download the public datasets into the shared data folder."
    )
    parser.add_argument(
        "--only",
        metavar="NAME",
        choices=[dataset.name for dataset in DATASETS],
        help="download only this dataset",
    )
    for dataset in DATASETS:
        if dataset.option is not None:
            parser.add_argument(
                dataset.option,
                action="store_true",
                help=f"also download {dataset.name}",
            )
    return parser.parse_args(argv)


def enabled_options(args: argparse.Namespace) -> set[str]:
    """Collect the dataset options given on the command line.

    Args:
        args: Parsed options.

    Returns:
        The options that are set, as typed, e.g. ``{"--with-cremad"}``.
    """
    return {
        dataset.option
        for dataset in DATASETS
        if dataset.option is not None and getattr(args, option_dest(dataset.option))
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Download the selected datasets and print the license and citation of each.

    Args:
        argv: Arguments without the program name, or None for ``sys.argv``.

    Returns:
        The exit code: 0 on success, 1 if a download failed, 2 on a wrong option
        or configuration.
    """
    args = parse_args(argv)
    try:
        data_dir = load_settings().paths.data_dir
        datasets = select_datasets(cast(str | None, args.only), enabled_options(args))
    except (ConfigError, DownloadError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    datasets_dir = data_dir / DATASETS_FOLDER
    print(f"Datasets folder: {datasets_dir}", flush=True)
    datasets_dir.mkdir(parents=True, exist_ok=True)
    for dataset in datasets:
        try:
            folder = download_dataset(dataset, datasets_dir)
        except DownloadError as error:
            print(f"error: {error}", file=sys.stderr)
            print("Run the script again to resume.", file=sys.stderr)
            return 1
        print(f"{dataset.name}: {folder}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
