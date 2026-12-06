"""Verify that every file in data/ matches the SHA-256 manifest of the data pack."""

import hashlib
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Final

DATA_FOLDER: Final[Path] = Path("data")
MANIFEST_PATH: Final[Path] = Path("scripts/data_manifest.sha256")


def expected_hashes(manifest_text: str) -> Mapping[str, str]:
    lines = (line.split(maxsplit=1) for line in manifest_text.splitlines() if line.strip())
    return {name.lstrip("*"): digest for digest, name in lines}


def actual_hash(file_path: Path) -> str:
    return hashlib.sha256(file_path.read_bytes()).hexdigest()


def mismatch_messages(expected: Mapping[str, str]) -> tuple[str, ...]:
    missing = tuple(f"missing: {name}" for name in expected if not (DATA_FOLDER / name).is_file())
    changed = tuple(
        f"changed: {name}"
        for name, digest in expected.items()
        if (DATA_FOLDER / name).is_file() and actual_hash(DATA_FOLDER / name) != digest
    )
    unexpected = tuple(
        f"unexpected file: {path.name}"
        for path in DATA_FOLDER.iterdir()
        if path.is_file() and path.name not in expected
    )
    return missing + changed + unexpected


def main() -> int:
    messages = mismatch_messages(expected_hashes(MANIFEST_PATH.read_text(encoding="utf-8")))
    if messages:
        print("Data pack check failed. data/ is read-only:\n" + "\n".join(messages))
        return 1
    print("Data pack check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
