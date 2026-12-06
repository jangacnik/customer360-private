"""Fail if src/ contains business IDs or names from the data pack (hidden variant)."""

import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Final, cast

import yaml

DATA_FOLDER: Final[Path] = Path("data")
SCANNED_FOLDERS: Final[tuple[Path, ...]] = (Path("src"),)
BUSINESS_ID_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z]+[0-9]*(-[A-Za-z0-9]+)+(#\d+)?$"
)
NAME_FIELDS: Final[frozenset[str]] = frozenset(
    {"name", "beneficiary_name", "product_family", "variant"}
)
MINIMUM_LITERAL_LENGTH: Final[int] = 4


def walk_values(node: object, key: str = "") -> Iterator[tuple[str, str]]:
    match node:
        case dict():
            for child_key, child in cast("dict[object, object]", node).items():
                yield from walk_values(child, str(child_key))
        case list():
            for child in cast("list[object]", node):
                yield from walk_values(child, key)
        case str():
            yield key, node
        case _:
            return


def is_forbidden_literal(key: str, value: str) -> bool:
    if len(value) < MINIMUM_LITERAL_LENGTH:
        return False
    return key in NAME_FIELDS or BUSINESS_ID_PATTERN.match(value) is not None


def forbidden_literals() -> frozenset[str]:
    json_documents = tuple(
        json.loads(path.read_text(encoding="utf-8")) for path in DATA_FOLDER.glob("*.json")
    )
    yaml_documents = tuple(
        yaml.safe_load(path.read_text(encoding="utf-8")) for path in DATA_FOLDER.glob("*.yaml")
    )
    return frozenset(
        value
        for document in (*json_documents, *yaml_documents)
        for key, value in walk_values(document)
        if is_forbidden_literal(key, value)
    )


def findings(literals: frozenset[str]) -> tuple[str, ...]:
    return tuple(
        f"{path}:{line_number}: data-pack literal '{literal}'"
        for folder in SCANNED_FOLDERS
        for path in sorted(folder.rglob("*.py"))
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        for literal in sorted(literals)
        if literal in line
    )


def main() -> int:
    found = findings(forbidden_literals())
    if found:
        print("Hard-coded data-pack values found. Fix the general mechanism:\n" + "\n".join(found))
        return 1
    print("No data-pack literals in src/.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
