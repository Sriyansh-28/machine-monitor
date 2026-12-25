import hashlib
import zipfile
from pathlib import Path

import pytest

from training.download import CSV_NAME, BadDownload, download

CSV = b"index,timestamp,TP2\n0,2020-02-01 00:00:00,1.5\n10,2020-02-01 00:00:10,1.6\n"
SHA256 = hashlib.sha256(CSV).hexdigest()


def zip_url(folder: Path, content: bytes = CSV, name: str = CSV_NAME) -> str:
    archive = folder / "source.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(name, content)
    return archive.as_uri()


def test_a_good_download_lands_in_place(tmp_path: Path) -> None:
    target = tmp_path / "data" / "metropt3.csv"
    download(zip_url(tmp_path), target, expected_rows=2, sha256=SHA256)
    assert target.read_bytes() == CSV


@pytest.mark.parametrize(
    ("rows", "sha256", "reason"),
    [(3, SHA256, "Expected 3 rows but found 2"), (2, "0" * 64, "checksum")],
)
def test_the_wrong_content_is_refused(tmp_path: Path, rows: int, sha256: str, reason: str) -> None:
    target = tmp_path / "metropt3.csv"
    with pytest.raises(BadDownload, match=reason):
        download(zip_url(tmp_path), target, expected_rows=rows, sha256=sha256)
    assert not target.exists()


def test_a_broken_download_never_replaces_a_good_file(tmp_path: Path) -> None:
    target = tmp_path / "metropt3.csv"
    target.write_bytes(CSV)
    cut_short = tmp_path / "cut.zip"
    zip_url(tmp_path)
    cut_short.write_bytes((tmp_path / "source.zip").read_bytes()[:60])
    with pytest.raises(BadDownload, match="not the expected zip"):
        download(cut_short.as_uri(), target, expected_rows=2, sha256=SHA256)
    assert target.read_bytes() == CSV


def test_a_zip_without_the_csv_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BadDownload, match="not the expected zip"):
        download(zip_url(tmp_path, name="other.csv"), tmp_path / "out.csv", 2, SHA256)
