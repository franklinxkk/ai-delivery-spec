"""Distinguish a submitted claim from what its versioned evidence can establish."""
import hashlib
import json
from pathlib import Path
import sys

import pytest
import yaml
from jsonschema import Draft202012Validator

from test_evidence_scope_regressions import run_cli, save, write_run

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from change_package_contract import meaningful
from quality_gate import Gate, collect_acceptance_claims
from validate_acceptance_run import readable_receipt
from validators.validate_change_package import artifact_version

CHANGE = "validators/validate_change_package.py"
ACCEPTANCE = "validators/validate_acceptance_run.py"


def verified(folder):
    doc = yaml.safe_load((ROOT / "references/templates/change-request-template.yaml").read_text("utf-8"))
    doc.update(status="verified",
               approvals=[dict(role="owner", actor="Alice", decision="approved", decided_at="2026-11-01T15:00:00Z")],
               diff=[dict(ref="REQ-X", path="title", before="a", after="b", reason="approved")],
               synchronization=[dict(artifact="说明.md", consumer="support", version="4", status="sent")])
    doc["impacts"]["data_migration"].update(required=False, decision_ref="无需迁移已批准，培训时间待确认")
    doc["verification"].update(result="passed", evidence_refs=["验收/第 2 轮.yaml"])
    path = folder / "变更.yaml"
    # The consumer has its own version scheme irrespective of the change target (1.1).
    (folder / "说明.md").write_text("---\nbaseline_version: '4'\n---\n" + "说明" * 20000, "utf-8-sig")
    return doc, path


@pytest.mark.parametrize("key,bad", [
    ("evidence_refs", []), ("evidence_refs", ["   "]), ("evidence_refs", ["EVD-A", "\t"]),
    ("decision_ref", "待确认"), ("decision_ref", ""),
])
def test_unresolved_claims_cannot_become_verified_at_either_entry(tmp_path, key, bad):
    doc, path = verified(tmp_path)
    owner = doc["verification"] if key == "evidence_refs" else doc["impacts"]["data_migration"]
    owner[key] = bad
    schema = json.loads((ROOT / "schemas/change-package.schema.json").read_text("utf-8"))
    assert not Draft202012Validator(schema).is_valid(doc)
    save(path, doc)
    result = run_cli(CHANGE, path)
    assert result.returncode == 1 and key in result.stdout
    doc["status"] = "proposed"
    doc["verification"].update(result="not_run", evidence_refs=[])
    save(path, doc)
    assert run_cli(CHANGE, path).returncode == 0


def test_consumer_version_compares_only_its_own_artifact(tmp_path):
    doc, path = verified(tmp_path)
    save(path, doc)
    result = run_cli(CHANGE, path)
    assert result.returncode == 0 and "INFO" not in result.stdout
    doc["synchronization"][0]["version"] = doc["target_version"]
    save(path, doc)
    result = run_cli(CHANGE, path)
    assert result.returncode == 1 and "说明.md" in result.stdout and "baseline_version 4" in result.stdout
    doc["synchronization"][0]["artifact"] = "other system"
    save(path, doc)
    result = run_cli(CHANGE, path)
    assert result.returncode == 0 and "未取得" in result.stdout
    assert artifact_version(path, str(tmp_path / "说明.md")) is None
    assert artifact_version(path, "../" + tmp_path.name + "/说明.md") is None


def test_placeholder_is_not_a_substring_policy():
    for token in ["待确认。", " 未定 ", "TBD", "tbc", "　", "\u200b", "{actual approval}", "未批准"]:
        assert not meaningful(token)
    for token in ["DEC-TBD-X", "2026-09-05 审批人确认免迁移，培训待确认", "无需回滚，源记录未变"]:
        assert meaningful(token)


def test_local_receipt_subject_hint_survives_matching_hash_and_does_not_quote_private_data(tmp_path):
    path, doc = write_run(tmp_path)
    receipt = tmp_path / "凭据.txt"
    receipt.write_text("登记。卷宗 90012 入库。其他原始数据。", "utf-8")
    doc["evidence_catalog"] = [dict(id="EVD-X", uri=receipt.name,
                                    sha256=hashlib.sha256(receipt.read_bytes()).hexdigest())]
    doc["items"][0].update(actual_result="卷宗 80017 归档", evidence_refs=["EVD-X"])
    save(path, doc)
    result = run_cli(ACCEPTANCE, path)
    assert result.returncode == 0 and "编号不同" in result.stdout and "90012" not in result.stdout
    gate = Gate()
    assert collect_acceptance_claims(gate, [path])
    scope = gate.metrics["acceptance_receipt_scope"][doc["run_id"]][0]
    assert scope["identifier_conflicts"] == {"EVD-X": ["卷宗"]}
    assert "90012" not in str(scope)
    doc["items"][0]["actual_result"] += "，卷宗 90012 不计"
    save(path, doc)
    gate = Gate()
    assert collect_acceptance_claims(gate, [path])
    assert "identifier_conflicts" not in gate.metrics["acceptance_receipt_scope"][doc["run_id"]][0]


def test_empty_receipt_and_opaque_references_are_different(tmp_path):
    path, doc = write_run(tmp_path)
    receipt = tmp_path / "evidence.txt"
    for body in ["", "　 \r\n", "待确认"]:
        receipt.write_text(body, "utf-8-sig")
        assert not readable_receipt(path, receipt)
    receipt.write_text('{"observed":"first item saved"}', "utf-8")
    assert readable_receipt(path, receipt)
    doc["items"][0]["evidence_refs"] = ["https://example.invalid/receipt?token=internal"]
    save(path, doc)
    result = run_cli(ACCEPTANCE, path)
    assert result.returncode == 0 and "internal" not in result.stdout
    doc["items"][0]["evidence_refs"] = ["%00.txt"]
    save(path, doc)
    result = run_cli(ACCEPTANCE, path)
    assert result.returncode == 1 and "ACCEPTANCE-EVIDENCE-INVALID" in result.stdout
