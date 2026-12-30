#!/usr/bin/env python3
"""Extract a Product Truth working slice and report its reference closure."""

from __future__ import annotations

import argparse
import hashlib
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

import sys
from cli_support import QUERY_TRUTH_HELP, dependency_message, output_conflicts, run_cli

# Match the public CLI for redirected output without changing streams on import.
if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

try:
    import yaml
except ModuleNotFoundError as exc:
    print(dependency_message(str(exc.name)), file=sys.stderr)
    raise SystemExit(4) from exc

from manage_execution_state import ROOT, checked_output, load, verify_state_value
from truth_references import Reference, iter_records, iter_reference_errors, iter_references, stable_record_id


COLLECTIONS = (
    "sources", "assertions", "unknowns", "decisions", "conflicts", "roles",
    "requirements", "features", "modules", "entities", "fields", "flows", "views", "actions", "states",
    "rules", "events", "integrations", "acceptance", "evidence", "projections",
)


CONTEXT = ("product", "delivery_context")
OMIT = object()


def project(value: Any, path: str, selected: set[str | None], omitted: set[str], include_text: bool) -> Any:
    """Copy selected records in their original shape, pruning withheld fields and containers."""
    if path in omitted:
        return OMIT
    if isinstance(value, dict):
        record_id = stable_record_id(value)
        if record_id is not None:
            if record_id not in selected:
                return OMIT
            include_text = True
        result = {}
        for key, child in value.items():
            copied = project(child, f"{path}.{key}", selected, omitted, include_text)
            if copied is not OMIT:
                result[key] = copied
        return result if include_text or result else OMIT
    if isinstance(value, list):
        result = []
        for index, child in enumerate(value):
            copied = project(child, f"{path}[{index}]", selected, omitted, include_text)
            if copied is not OMIT:
                result.append(copied)
        return result if include_text or result else OMIT
    return value if include_text else OMIT


def verify_payload(payload, selected, root_id, gaps) -> bool:
    """Check the actual exported bodies, independent of the traversal plan."""
    emitted = {record.id for record in iter_records(payload)}
    if emitted != selected - {None} or any(iter_reference_errors(payload)):
        raise ValueError("slice projection failed record or reference-shape verification")
    targets = emitted | ({root_id} if root_id is not None else set())
    dangling = {
        (ref.owner or root_id, ref.field, ref.target)
        for ref in iter_references(payload) if not ref.external and ref.target not in targets
    }
    missing = {
        (gap["from_id"], gap["source"], gap["to_id"])
        for gap in gaps if gap["reason"] == "missing_source"
    }
    if dangling != missing:
        raise ValueError("slice projection failed internal reference verification")
    return not dangling


def make_slice(
    truth: dict[str, Any], seeds: list[str], include_reverse: bool, allowed_ids: set[str] | None = None
) -> dict[str, Any]:
    root_id = truth.get("truth_id")
    if root_id is not None and not isinstance(root_id, str):
        raise ValueError("truth_id must be a string")
    # Unnumbered projection manifests are file metadata. Only the two context
    # sections and numbered collection records were ever part of a working slice.
    sections = [(key, truth.get(key, {}), True) for key in CONTEXT]
    rows = {}
    for collection in COLLECTIONS:
        for index, item in enumerate(truth.get(collection, [])):
            record_id = stable_record_id(item)
            if record_id is not None:
                path = f"{collection}[{index}]"
                sections.append((path, item, False))
                rows[record_id] = (collection, path, item)

    parents: dict[str, str | None] = {}
    paths: dict[str, str] = {}
    children: dict[str | None, list[str]] = defaultdict(list)
    visible = set()
    forward: dict[str | None, list[Reference]] = defaultdict(list)
    reverse: dict[str, set[str]] = defaultdict(set)
    errors = defaultdict(list)
    for path, section, context in sections:
        for record_id, parent, location in iter_records(section, path=path):
            if record_id in parents or record_id == root_id:
                raise ValueError("duplicate stable ID in Product Truth")
            parents[record_id] = parent
            paths[record_id] = location
            if context or parent is not None:
                children[parent].append(record_id)
            if (parent is None or parent in visible) and (allowed_ids is None or record_id in allowed_ids):
                visible.add(record_id)
        malformed = []
        for ref in iter_references(section, path=path, on_error=malformed.append):
            forward[ref.owner].append(ref)
            if include_reverse and ref.owner in visible and not ref.external:
                reverse[ref.target].add(ref.owner)
        for error in malformed:
            errors[error.owner].append(error)

    if allowed_ids is not None and any(seed not in allowed_ids for seed in seeds):
        raise ValueError("seed IDs are outside execution access scope")
    missing = sorted(set(seeds) - parents.keys())
    if missing:
        raise ValueError("unknown seed IDs: " + ", ".join(missing))
    if not set(seeds) <= visible:
        raise ValueError("seed IDs are outside execution access scope")

    # None owns the anonymous global context, never all top-level items.
    include_context = allowed_ids is None or root_id in allowed_ids
    pending: deque[str | None] = deque(seeds)
    if include_context:
        pending.append(None)
    selected: set[str | None] = set()
    omitted: set[str] = set()
    gaps = []
    external = []
    while pending:
        owner = pending.popleft()
        if owner in selected:
            continue
        selected.add(owner)
        if owner is not None:
            parent = parents[owner]
            if parent is not None:
                pending.append(parent)
            pending.extend(reverse.get(owner, ()))
        for child in children[owner]:
            if child in visible:
                pending.append(child)
            else:
                gaps.append({"reason": "outside_scope", "from_id": owner or root_id,
                             "source": "containment", "path": paths[child]})
        for error in errors[owner]:
            omitted.add(error.path)
            gaps.append({"reason": "malformed_reference", "from_id": owner or root_id,
                         "source": error.field, "path": error.path})
        for ref in forward[owner]:
            record = ref.record()
            record["from_id"] = owner or root_id
            if ref.external:
                if ref.valid_locator:
                    external.append(record)
                    continue
                reason = "invalid_external_locator"
            elif ref.target == root_id:
                continue  # Only a baseline anchor, never a traversal hub.
            elif allowed_ids is not None and ref.target not in allowed_ids:
                reason = "outside_scope"
            elif ref.target not in parents:
                reason = "missing_source"
            elif ref.target not in visible:
                reason = "outside_scope"
            else:
                pending.append(ref.target)
                continue
            if reason in ("outside_scope", "invalid_external_locator"):
                del record["to_id"]
            if reason != "missing_source":
                omitted.add(ref.path)
            gaps.append({"reason": reason, **record})

    grouped: dict[str, list[dict[str, Any]]] = {key: [] for key in COLLECTIONS}
    for record_id in sorted(rows.keys() & selected):
        collection, path, item = rows[record_id]
        grouped[collection].append(project(item, path, selected, omitted, True))
    context = {}
    for key in CONTEXT:
        copied = project(truth.get(key, {}), key, selected, omitted, include_context)
        context[key] = {} if copied is OMIT else copied

    payload = {**context, "items": {key: value for key, value in grouped.items() if value}}
    resolved = verify_payload(payload, selected, root_id, gaps)
    if allowed_ids is not None:
        # A source array offset can disclose preceding rows outside this scope.
        # Use the visible record's ID and its own field path instead.
        for diagnostic in gaps + external:
            owner_path = paths.get(diagnostic["from_id"])
            if owner_path:
                diagnostic["path"] = diagnostic["path"].removeprefix(owner_path + ".")

    def location(record):
        return record["path"], record["from_id"] or ""

    return {
        "schema_version": "5.1.0",
        "slice_type": "product_truth_working_slice",
        "source_truth_id": truth.get("truth_id", "UNKNOWN"),
        "seed_ids": seeds,
        "include_reverse": include_reverse,
        **payload,
        "closure": {
            "status": "partial" if gaps else "complete",
            "emitted_internal_refs_resolved": resolved,
            "scope": "execution_access_scope" if allowed_ids is not None else "source",
            "gaps": sorted(gaps, key=location),
            "unverified_external_refs": sorted(external, key=location),
        },
        "claim_boundary": "A working slice is not an independent source of truth and must retain source Product Truth IDs.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=QUERY_TRUTH_HELP)
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--id", dest="ids", action="append", required=True)
    parser.add_argument("--include-reverse", action="store_true")
    parser.add_argument("--execution-state", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    source_bytes = args.truth.read_bytes()
    truth = yaml.safe_load(source_bytes.decode("utf-8"))
    if not isinstance(truth, dict):
        raise ValueError(f"{args.truth}: expected a YAML object")
    if output_conflicts(args.output, args.truth, args.execution_state):
        print("BLOCKED: choose a slice output separate from the truth and execution state")
        return 2
    allowed_ids: set[str] | None = None
    state_hash: str | None = None
    if args.execution_state:
        state = load(args.execution_state.resolve())
        if not isinstance(state, dict):
            print("FAIL: execution state must be an object")
            return 1
        failures = verify_state_value(state)
        if failures:
            # Schema messages may contain the checkpoint's full access lists.
            print("FAIL: execution state verification failed; inspect it with manage_execution_state.py verify --state")
            return 1
        checked_output(args.output, ROOT / "schemas/execution-state.schema.json", state=state)
        truth_anchor = next((item for item in state["anchors"] if item["kind"] == "product_truth"), None)
        if not truth_anchor or hashlib.sha256(source_bytes).hexdigest() != truth_anchor["sha256"]:
            print("FAIL: requested Product Truth content is not the execution state's anchored checkpoint")
            return 1
        allowed_ids = set(state["access_scope"]["allowed_ids"]) - set(state["access_scope"]["denied_ids"])
        state_hash = state["state_hash"]
    try:
        document = make_slice(truth, args.ids, args.include_reverse, allowed_ids)
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1
    if state_hash:
        document["execution_state_hash"] = state_hash
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    count = sum(len(items) for items in document["items"].values())
    if document["closure"]["status"] == "partial":
        print(f"PARTIAL: wrote working slice with {count} items and {len(document['closure']['gaps'])} gaps to {args.output}")
        print("Exit 0 means written only. Check closure.status and closure.gaps.")
    else:
        print(f"PASS: wrote reference-closed working slice with {count} items to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
