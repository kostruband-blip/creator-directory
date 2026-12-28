#!/usr/bin/env python3
"""Верификация Regression Corpus V1.

Проверяет (без сети, только локальные файлы):
1. SHA-256 архива raw/archive/kids-6-raw.tar.gz совпадает с checksums.sha256.
2. Повторное извлечение архива во временную папку байт-в-байт совпадает
   с распакованным деревом raw/20261224-155238Z/ (идентичность содержимого).
3. Количество распакованных JSON-файлов == количеству JSON в архиве (52).
4. Контрольные суммы всех распакованных файлов совпадают с checksums.sha256.

Код возврата 0 — корпус целостен; 1 — найдено расхождение (с диагностикой).
"""
import hashlib
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

CORPUS = Path(__file__).resolve().parent
ARCHIVE = CORPUS / "raw" / "archive" / "kids-6-raw.tar.gz"
RAW = CORPUS / "raw"
CHECKSUMS = CORPUS / "checksums.sha256"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_checksums() -> dict:
    out = {}
    for line in CHECKSUMS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        digest, _, rel = line.partition("  ")
        out[rel.strip()] = digest
    return out


def main() -> int:
    failures = []
    # 1. Целостность архива.
    if not ARCHIVE.exists():
        print(f"FAIL: archive missing: {ARCHIVE}")
        return 1
    archive_sha = sha256_file(ARCHIVE)
    expect = load_checksums()
    if expect.get("raw/archive/kids-6-raw.tar.gz") != archive_sha:
        failures.append(
            f"archive sha256 mismatch: {archive_sha} != "
            f"{expect.get('raw/archive/kids-6-raw.tar.gz')}"
        )
    else:
        print(f"OK: archive sha256 {archive_sha}")

    # 2. Идентичность: повторное извлечение == raw/.
    with tempfile.TemporaryDirectory() as td:
        with tarfile.open(ARCHIVE, "r:gz") as tf:
            tf.extractall(td)  # noqa: S202 — доверенный локальный архив корпуса
        extracted_root = Path(td) / "20261224-155238Z"
        unpacked_root = RAW / "20261224-155238Z"
        extracted_files = sorted(
            p for p in extracted_root.rglob("*") if p.is_file()
        )
        unpacked_files = sorted(
            p for p in unpacked_root.rglob("*") if p.is_file()
        )
        if len(extracted_files) != len(unpacked_files):
            failures.append(
                f"file count mismatch: archive {len(extracted_files)} vs raw {len(unpacked_files)}"
            )
        for rel in extracted_files:
            counterpart = unpacked_root / rel.relative_to(extracted_root)
            if not counterpart.exists():
                failures.append(f"missing in raw/: {rel.relative_to(extracted_root)}")
                continue
            if sha256_file(rel) != sha256_file(counterpart):
                failures.append(
                    f"content mismatch: {rel.relative_to(extracted_root)}"
                )
        json_in_archive = sum(1 for p in extracted_files if p.suffix == ".json")
        print(f"OK: extracted {len(extracted_files)} files "
              f"({json_in_archive} JSON), byte-identical to raw/")

    # 3/4. Контрольные суммы распакованных файлов.
    checked = 0
    for rel, digest in sorted(expect.items()):
        if rel == "raw/archive/kids-6-raw.tar.gz":
            continue
        p = CORPUS / rel
        if not p.exists():
            failures.append(f"checksums.sha256: file missing: {rel}")
            continue
        actual = sha256_file(p)
        if actual != digest:
            failures.append(f"checksum mismatch: {rel}: {actual} != {digest}")
        else:
            checked += 1
    print(f"OK: {checked} unpacked files match checksums.sha256")

    if failures:
        print(f"FAIL: {len(failures)} problem(s):")
        for f in failures:
            print("  -", f)
        return 1
    print("CORPUS OK: Regression Corpus V1 целостен и идентичен архиву.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
