"""Download MetroPT-3 from the UCI Machine Learning Repository and check it arrived whole.

    uv run python scripts/download_data.py

The file (218 MB) goes to data/metropt3.csv, which git ignores. Running it again only
checks the copy that is already there.

Data: Davari, Veloso, Ribeiro and Gama, "MetroPT-3 Dataset", UCI Machine Learning
Repository, 2021, https://doi.org/10.24432/C5VW3R. Licence: CC BY 4.0.
"""

import argparse
import hashlib
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

URL = "https://archive.ics.uci.edu/static/public/791/metropt+3+dataset.zip"
PAGE = "https://archive.ics.uci.edu/dataset/791/metropt+3+dataset"
CSV_NAME = "MetroPT3(AirCompressor).csv"
CSV_SHA256 = "db30ccb4ea402e3c8bf2c99db06e288d4f2a772f6928f9dbe26a920d69793e24"
EXPECTED_ROWS = 1_516_948

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "data" / "metropt3.csv"
CHUNK = 1024 * 1024


class BadDownload(Exception):
    """The file is there but is not the dataset we expect."""


def fetch(url: str, destination: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as response, destination.open("wb") as out:  # noqa: S310
        shutil.copyfileobj(response, out, CHUNK)


def extract_csv(archive: Path, destination: Path) -> None:
    """Copy the one file we need out of the zip, by its exact name."""
    try:
        with (
            zipfile.ZipFile(archive) as bundle,
            bundle.open(CSV_NAME) as source,
            destination.open("wb") as out,
        ):
            shutil.copyfileobj(source, out, CHUNK)
    except (zipfile.BadZipFile, KeyError) as error:
        raise BadDownload(f"The download is not the expected zip file: {error}") from error


def check(csv_path: Path, expected_rows: int = EXPECTED_ROWS, sha256: str = CSV_SHA256) -> int:
    """Return the number of data rows, or raise BadDownload if the file is not the one we expect."""
    digest = hashlib.sha256()
    lines = 0
    with csv_path.open("rb") as file:
        while chunk := file.read(CHUNK):
            digest.update(chunk)
            lines += chunk.count(b"\n")
    rows = lines - 1  # the first line is the header
    if rows != expected_rows:
        raise BadDownload(f"Expected {expected_rows:,} rows but found {rows:,}")
    if digest.hexdigest() != sha256:
        raise BadDownload(f"The checksum is {digest.hexdigest()}, not {sha256}")
    return rows


def download(
    url: str, target: Path, expected_rows: int = EXPECTED_ROWS, sha256: str = CSV_SHA256
) -> None:
    """Fetch and check in a temporary folder, so a broken download never replaces a good file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        archive, csv_path = Path(folder) / "download.zip", Path(folder) / "download.csv"
        fetch(url, archive)
        extract_csv(archive, csv_path)
        check(csv_path, expected_rows, sha256)
        csv_path.replace(target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--url", default=URL, help="where to fetch the zip from")
    args = parser.parse_args()
    try:
        if not TARGET.exists():
            print(f"Downloading 218 MB from {args.url}")
            download(args.url, TARGET)
        rows = check(TARGET)
    except (BadDownload, urllib.error.URLError, TimeoutError) as error:
        sys.exit(
            f"The download failed: {error}\n"
            f"By hand: open {PAGE}, press Download, and unzip {CSV_NAME}\n"
            f"as {TARGET}. Then run this script again."
        )
    print(f"{TARGET.relative_to(ROOT)} has {rows:,} rows, as expected")


if __name__ == "__main__":
    main()
