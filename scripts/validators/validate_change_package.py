#!/usr/bin/env python3
"""Validate a v5 Change Package and its release/evidence semantics."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from change_package_contract import ChangeContractError, iter_impact_objects, load_yaml_mapping, meaningful
from stage_contract import markdown_frontmatter


ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "schemas" / "change-package.schema.json"


def artifact_version(record: Path, artifact: str) -> str | None:
    """Compare only a named local Markdown artifact's own explicit baseline."""
    relative = Path(artifact)
    if (relative.anchor or ".." in relative.parts or ":" in artifact
            or relative.suffix.lower() not in {".md", ".markdown"}):
        return None
    try:
        folder = record.resolve().parent
        path = (folder / relative).resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            return None
        # Only read a bounded header. Long PRDs should not require full parsing.
        with path.open("r", encoding="utf-8-sig") as stream:
            header = stream.read(8192)
        version = markdown_frontmatter(header).get("baseline_version")
    except (OSError, ValueError, RuntimeError):
        return None
    return str(version).strip() if type(version) in (str, float, int) and meaningful(str(version)) else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("document", type=Path)
    args = parser.parse_args()
    try:
        document = load_yaml_mapping(args.document, label="change package")
    except ChangeContractError as exc:
        print(f"FAIL: {exc}")
        return 1
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    failures = []
    for error in Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(document):
        field = ".".join(map(str, error.path)) or "<root>"
        detail = error.message
        if field.startswith("verification.evidence_refs"):
            detail = "passed verification needs evidence_refs with actual receipts; keep not_run until executed"
        elif field == "impacts.data_migration.decision_ref":
            detail = "no-migration decision needs its source; keep unknown until confirmed"
        failures.append(f"schema {field}: {detail}")
    if failures:
        for item in failures:
            print(f"FAIL: {item}")
        return 1

    status = document.get("status")
    result = document.get("verification", {}).get("result")
    decided = set(schema["$defs"]["decided"]["enum"])
    if status in {"verified", "baselined", "released"} and result != "passed":
        failures.append(f"{status} change requires passed verification, got {result}")
    approvals = document.get("approvals", [])
    if status in decided and not approvals:
        failures.append(f"{status} change requires approval records")
    invalid_approvals = [item.get("role") for item in approvals if item.get("decision") not in {"approved", "approved_with_conditions"}]
    if status in decided and invalid_approvals:
        failures.append("change has non-approved decisions: " + ", ".join(invalid_approvals))
    if status in decided and not document.get("diff"):
        failures.append(f"{status} change requires a before/after diff")
    if status in decided - {"approved"}:
        synchronization = document.get("synchronization", [])
        if not synchronization:
            failures.append(f"{status} change requires versioned consumer synchronization records")
        pending = [item.get("consumer") for item in synchronization if item.get("status") not in {"sent", "acknowledged"}]
        if pending:
            failures.append("change has unsynchronized consumers: " + ", ".join(pending))
        versions = {}
        for index, item in enumerate(synchronization):
            if item["status"] not in {"sent", "acknowledged"}:
                continue
            artifact = item["artifact"]
            if artifact not in versions:
                versions[artifact] = artifact_version(args.document, artifact)
            current = versions[artifact]
            if not all(meaningful(item[field]) for field in ("consumer", "artifact", "version")):
                failures.append(f"synchronization[{index}] needs an actual consumer, artifact and version")
            elif current is None:
                print(f"INFO: synchronization[{index}] {artifact} 未取得工件自己的版本，请按该工件原件核对。")
            elif current != item["version"].strip():
                failures.append(f"synchronization[{index}].version {item['version']} 与 {artifact} "
                                f"自身的 baseline_version {current} 不同，请核对本次实际同步的版本。")
    if status == "baselined" and document.get("baseline_version") == document.get("target_version"):
        failures.append("baselined change must advance target_version from baseline_version")
    migration = document.get("impacts", {}).get("data_migration", {})
    required = migration.get("required")
    if required is True and status in decided and not all(meaningful(migration.get(key)) for key in ("strategy", "rollback")):
        failures.append("data migration requires real strategy and rollback; not_applicable is not a migration plan")
    if required in (None, "unknown") and status in decided:
        failures.append("migration is unknown: retain the draft or record its decision/scope before advancing the dependent change")
    if required is False and status in decided and not meaningful(migration.get("decision_ref")):
        failures.append("no-migration decision needs its existing source/decision reference; a legacy false alone is not approval")
    if result == "passed":
        for index, ref in enumerate(document["verification"]["evidence_refs"]):
            if not meaningful(ref):
                failures.append(f"passed verification needs substantive verification.evidence_refs[{index}]; "
                                "引用实际回执，尚未执行请保留 not_run。")
    for index, approval in enumerate(approvals):
        if status in decided and not all(meaningful(approval[key]) for key in ("actor", "role")):
            failures.append(f"approvals[{index}] needs an actual decision maker and role")
        if approval.get("decision") == "approved_with_conditions" and not meaningful(approval.get("conditions")):
            failures.append("conditional approval needs its actual conditions")

    try:
        removed = [
            item["ref"]
            for _group, _index, item in iter_impact_objects(document)
            if item.get("change_type") == "remove"
        ]
    except ChangeContractError as exc:  # defensive for direct/legacy callers
        failures.append(str(exc))
        removed = []
    replacements = document.get("compatibility", {}).get("replacement_map", {})
    missing_replacement = [item for item in removed if item not in replacements]
    if missing_replacement:
        failures.append("removed IDs lack replacement map: " + ", ".join(missing_replacement))

    if failures:
        for item in failures:
            print(f"FAIL: {item}")
        return 1
    print(f"PASS: Change Package {document.get('change_id')} has consistent declarations status={status}/{result}; execution and authorization authenticity are not certified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
