"""Access grants must survive replacing a Product Truth checkpoint."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
PUBLISHING = ROOT / "maintainer/examples/publishing-learning-v5/delivery/truth/product-truth.yaml"
sys.path.insert(0, str(SCRIPTS))
from manage_execution_state import object_hash


def run(script, *args):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *map(str, args)],
                          capture_output=True, encoding="utf-8", errors="replace")


def manage(*args):
    result = run("manage_execution_state.py", *args)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("grant_mode", [
    "initial_default", "legacy_full", "legacy_allowlist", "legacy_deny", "explicit_full_allowlist",
])
def test_scope_across_two_checkpoints_and_public_query(tmp_path, grant_mode):
    truth = yaml.safe_load(PUBLISHING.read_bytes())
    truth_path = tmp_path / "working-truth.yaml"
    truth_path.write_bytes(PUBLISHING.read_bytes())
    original_path = tmp_path / "revision-1.json"
    manage("create", "--truth", truth_path, "--config", ROOT / "examples/spec.config.example.yaml",
           "--output", original_path)
    original = json.loads(original_path.read_bytes())
    scope = original["access_scope"]
    removed = truth["integrations"].pop()
    old_id = removed["id"]
    new_id = "INT-NEW-CHECKPOINT"
    allowed_seed = truth["sources"][0]["id"]
    full_ids = set(scope["allowed_ids"])
    assert {allowed_seed, old_id} <= full_ids
    assert new_id not in full_ids
    if grant_mode.startswith("legacy_"):
        scope.pop("retain_allowed_ids", None)
    if grant_mode == "legacy_allowlist":
        scope["allowed_ids"].remove(old_id)
    if grant_mode == "legacy_deny":
        # Legacy states could list the same ID as both allowed and denied.
        scope["denied_ids"] = [old_id]
    if grant_mode == "explicit_full_allowlist":
        scope["retain_allowed_ids"] = True
    original["state_hash"] = object_hash(original, "state_hash")
    original_path.write_text(json.dumps(original), encoding="utf-8")

    truth_path.write_text(yaml.safe_dump(truth), encoding="utf-8")
    smaller_path = tmp_path / "revision-2.json"
    manage("checkpoint", "--state", original_path, "--truth", truth_path, "--output", smaller_path)
    smaller = json.loads(smaller_path.read_bytes())
    assert smaller["previous_state_hash"] == original["state_hash"]
    restricted = grant_mode in {"legacy_allowlist", "legacy_deny", "explicit_full_allowlist"}
    assert smaller["access_scope"].get("retain_allowed_ids", False) is restricted
    assert set(smaller["access_scope"]["allowed_ids"]) == full_ids - {old_id}

    truth["integrations"].extend([removed, {**removed, "id": new_id}])
    truth_path.write_text(yaml.safe_dump(truth), encoding="utf-8")
    latest_path = tmp_path / "revision-3.json"
    manage("checkpoint", "--state", smaller_path, "--truth", truth_path, "--output", latest_path)
    latest = json.loads(latest_path.read_bytes())
    latest_scope = latest["access_scope"]
    assert latest["previous_state_hash"] == smaller["state_hash"]
    assert latest_scope.get("retain_allowed_ids", False) is restricted
    expected = full_ids - {old_id} if restricted else full_ids | {new_id}
    assert set(latest_scope["allowed_ids"]) == expected
    assert set(latest_scope["denied_ids"]) == ({old_id} if grant_mode == "legacy_deny" else set())

    for seed in (allowed_seed, new_id):
        output = tmp_path / f"slice-{seed}.yaml"
        query = run("ai_delivery_spec_cli.py", "query-truth", "--truth", truth_path, "--id", seed,
                    "--execution-state", latest_path, "--output", output)
        if seed in expected:
            assert query.returncode == 0, query.stdout + query.stderr
            document = yaml.safe_load(output.read_bytes())
            assert document["execution_state_hash"] == latest["state_hash"]
            assert any(row["id"] == seed for rows in document["items"].values() for row in rows)
        else:
            assert query.returncode != 0 and not output.exists()
