"""Upload validation and storage. Files are judged by their content, not only by their name."""

import hashlib
import shutil
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.config import get_config
from app.errors import AppError

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGIC = b"PK\x03\x04"
BINARY_MAGICS = (ZIP_MAGIC, OLE_MAGIC, b"%PDF", b"\x89PNG", b"GIF8", b"\xff\xd8\xff", b"\x1f\x8b", b"Rar!",
                 b"7z\xbc\xaf", b"\x7fELF", b"SQLite format 3")
MAX_ZIP_ENTRIES = 2_000
MAX_UNCOMPRESSED = 800 * 1024 * 1024
ALLOWED = "Upload an Excel workbook (.xlsx) or a CSV file (.csv)."


@dataclass
class StoredUpload:
    path: Path
    file_type: str
    size: int
    sha256: str


def _unsupported(reason: str) -> AppError:
    return AppError("UNSUPPORTED_FILE_TYPE", f"{reason} {ALLOWED}", [{"code": "ALLOWED", "detail": ".xlsx, .csv"}])


def receive(filename: str, stream: BinaryIO) -> StoredUpload:
    """Copy to a temporary file while hashing and enforcing the size limit, then validate the content."""
    cfg = get_config()
    suffix = Path(filename).suffix.lower()
    if suffix not in (".xlsx", ".csv"):
        raise _unsupported(f"{suffix} files are not supported." if suffix else "Files without an extension are not supported.")
    limit = cfg.max_upload_mb * 1024 * 1024
    incoming = cfg.data_path / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    path = incoming / f"{uuid.uuid4().hex}{suffix}"
    try:
        with path.open("wb") as out:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise AppError("FILE_TOO_LARGE", f"The file is larger than the {cfg.max_upload_mb} MB limit.")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise AppError("EMPTY_FILE", "The file is empty.")
        check_xlsx(path) if suffix == ".xlsx" else check_csv(path)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return StoredUpload(path, suffix[1:].upper(), size, digest.hexdigest())


def check_csv(path: Path) -> None:
    with path.open("rb") as handle:
        head = handle.read(8192)
    if head.startswith(BINARY_MAGICS):
        raise _unsupported("The file's content is not CSV text.")
    utf16 = head.startswith((b"\xff\xfe", b"\xfe\xff"))
    if b"\x00" in head and not utf16:
        raise _unsupported("The file contains binary data.")


def check_xlsx(path: Path) -> None:
    with path.open("rb") as handle:
        head = handle.read(8)
    if head == OLE_MAGIC:
        if "EncryptedPackage".encode("utf-16-le") in path.read_bytes():
            return  # a password-protected workbook; the import job reports FILE_ENCRYPTED
        raise _unsupported("This is an old .xls workbook. Save it as .xlsx first.")
    if not head.startswith(ZIP_MAGIC):
        raise _unsupported("The file's content is not an Excel workbook.")
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            names = {e.filename for e in entries}
            if len(entries) > MAX_ZIP_ENTRIES or sum(e.file_size for e in entries) > MAX_UNCOMPRESSED:
                raise AppError("FILE_TOO_LARGE", "The workbook expands to more data than can be imported safely.")
            if "xl/workbook.xml" not in names:
                raise _unsupported("The file's content is not an Excel workbook.")
            if any(n.lower().endswith("vbaproject.bin") for n in names):
                raise _unsupported("Workbooks with macros are not supported. Save it as a plain .xlsx first.")
    except AppError:
        raise
    except Exception as exc:  # zipfile raises many types on crafted archives
        raise AppError("CORRUPT_FILE", "The workbook is damaged and could not be opened.") from exc


def move_into_place(upload: StoredUpload, dataset_id: int) -> Path:
    folder = get_config().dataset_dir(dataset_id)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"original.{upload.file_type.lower()}"
    shutil.move(upload.path, target)
    return target
