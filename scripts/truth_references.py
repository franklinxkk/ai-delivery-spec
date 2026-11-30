"""Read Product Truth references with their owning record and source location."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple


# These records live in separate review/change artifacts or a secret registry.
EXTERNAL_ID_PATTERNS = {
    "review_refs": re.compile(r"REVIEW-[A-Z0-9]+(?:-[A-Z0-9]+)*"),
    "change_refs": re.compile(r"CHG-[A-Z0-9]+(?:-[A-Z0-9]+)*"),
    "secret_refs": re.compile(r"SECRET-[A-Z0-9-]+"),
}


class Reference(NamedTuple):
    owner: str | None
    field: str
    target: str
    path: str

    @property
    def external(self) -> bool:
        return self.field in EXTERNAL_ID_PATTERNS

    @property
    def valid_locator(self) -> bool:
        return bool(EXTERNAL_ID_PATTERNS[self.field].fullmatch(self.target))

    def record(self) -> dict[str, str | None]:
        target = self.target
        if self.field == "secret_refs" and not self.valid_locator:
            target = "<invalid secret locator>"
        return {"from_id": self.owner, "source": self.field, "to_id": target, "path": self.path}


class ReferenceErrorLocation(NamedTuple):
    owner: str | None
    field: str
    path: str

    def record(self) -> dict[str, str | None]:
        return {"from_id": self.owner, "source": self.field, "to_id": "<invalid reference>", "path": self.path}


def reference_kind(key: Any) -> str | None:
    if isinstance(key, str):
        if key.endswith("_ref") or key == "supersedes":
            return "single"
        if key.endswith("_refs") or key == "editable_by":
            return "list"
    return None


def stable_record_id(value: Any) -> str | None:
    identifier = value.get("id") if isinstance(value, dict) else None
    return identifier if isinstance(identifier, str) and identifier.strip() else None


class Record(NamedTuple):
    id: str
    parent: str | None
    path: str


def iter_records(value: Any, parent: str | None = None, path: str = "") -> Iterator[Record]:
    """Locate stable records. A declared reference holds targets, never record bodies."""
    if isinstance(value, dict):
        identifier = stable_record_id(value)
        if identifier is not None:
            yield Record(identifier, parent, path)
            parent = identifier
        for key, child in value.items():
            if isinstance(key, str) and reference_kind(key) is None:
                location = f"{path}.{key}" if path else key
                yield from iter_records(child, parent, location)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_records(child, parent, f"{path}[{index}]")


def iter_truth_ids(document: dict[str, Any]) -> Iterator[str]:
    """Include the document anchor; preserve duplicates for semantic validation."""
    for record in iter_records(document):
        yield record.id
    root = document.get("truth_id")
    if isinstance(root, str) and root.strip():
        yield root


def _reference_entries(value: Any, owner: str | None, path: str) -> Iterator[Reference | ReferenceErrorLocation]:
    if isinstance(value, list):
        for index, item in enumerate(value):
            yield from _reference_entries(item, owner, f"{path}[{index}]")
    elif isinstance(value, dict):
        owner = stable_record_id(value) or owner
        for key, child in value.items():
            if not isinstance(key, str):
                continue
            location = f"{path}.{key}" if path else key
            kind = reference_kind(key)
            if kind is None:
                yield from _reference_entries(child, owner, location)
            elif kind == "single" and isinstance(child, str) and child.strip():
                yield Reference(owner, key, child, location)
            elif kind == "list" and isinstance(child, list):
                for index, target in enumerate(child):
                    item_path = f"{location}[{index}]"
                    if isinstance(target, str) and target.strip():
                        yield Reference(owner, key, target, item_path)
                    else:
                        yield ReferenceErrorLocation(owner, key, item_path)
            else:
                yield ReferenceErrorLocation(owner, key, location)


def iter_references(value: Any, owner: str | None = None, path: str = "", *,
                    on_error: Callable[[ReferenceErrorLocation], None] | None = None) -> Iterator[Reference]:
    for entry in _reference_entries(value, owner, path):
        if isinstance(entry, Reference):
            yield entry
        elif on_error is not None:
            on_error(entry)


def iter_reference_errors(value: Any, owner: str | None = None, path: str = "") -> Iterator[ReferenceErrorLocation]:
    for entry in _reference_entries(value, owner, path):
        if isinstance(entry, ReferenceErrorLocation):
            yield entry
