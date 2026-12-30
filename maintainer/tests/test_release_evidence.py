"""Offline release evidence inventory, using synthetic call and review records."""

import hashlib
import json
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_release_evidence import main


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(root, name, value):
    (root / name).write_text(value, encoding="utf-8")
    return digest(root / name)


@pytest.fixture
def batch(tmp_path, monkeypatch, request):
    mode = getattr(request, "param", "legacy")
    root = tmp_path
    candidate = root / "rc.zip"
    skill = "candidate instructions"
    with ZipFile(candidate, "w") as archive:
        archive.writestr("SKILL.md", skill)
    tasks = "Same business information.\n1. An extension request.\n2. A message delivery."
    frozen = {
        "source_files": {"SKILL.md": hashlib.sha256(skill.encode()).hexdigest()},
        "task": save(root, "tasks.md", tasks),
        "rubric": save(root, "rubric.md", "frozen expectations"),
        "prompts": {"with.txt": save(root, "with.txt", skill + "\n" + tasks),
                    "without.txt": save(root, "without.txt", tasks)},
    }
    index = {"candidate_sha256": digest(candidate), "authors": [], "reviews": [], "sha256": {}}
    argv = ["check", "--candidate", str(candidate), "--evidence-dir", str(root)]
    models = ["gpt-6.2-sol", "gpt-6.2-astra", "deepseek-flash"]
    arms = ["with", "without"]
    if mode != "legacy":
        models = ["gpt-6.3-astra", "gpt-6.2-sol", "deepseek-v4-flash"]
        profiles = {m: dict(model=m, requested=m, host="local", settings={"reasoning": "high", "tools": []})
                    for m in models}
        profiles[models[0]]["requested"] = "gpt-6.2-astra"
        plan = frozen["plan"] = dict(purpose=mode, arms=arms)
        frozen["candidate_sha256"] = index["candidate_sha256"]
        if mode == "study":
            baseline = root / "original.zip"
            original = "earlier instructions"
            with ZipFile(baseline, "w") as archive:
                archive.writestr("SKILL.md", original)
            frozen["baseline_sha256"] = digest(baseline)
            frozen["baseline_source_files"] = {"SKILL.md": hashlib.sha256(original.encode()).hexdigest()}
            frozen["prompts"]["baseline.txt"] = save(root, "baseline.txt", original + "\n" + tasks)
            plan["reviewer"] = profiles[models[1]]
            models = models[:1]
            arms.append("baseline")
            argv.extend(["--study", "--baseline", str(baseline)])
        plan["models"] = [profiles[m] for m in models]

    def add_receipt(row, run_id, inputs, outputs):
        if mode != "legacy":
            receipt = dict(profiles[row["model"]], run_id=run_id, input_sha256=inputs, output_sha256=outputs)
            row["receipt"] = run_id + ".json"
            index["sha256"][row["receipt"]] = save(root, row["receipt"], json.dumps(receipt))

    for group, model in enumerate(models):
        cards = []
        for offset, arm in enumerate(arms):
            card = str(10 * (group + 1) + offset)
            cards.append(card)
            name = f"card-{card}.md"
            index["sha256"][name] = save(root, name, f"1. Answer {card}.\n2. More detail {card}.")
            author = dict(card=card, arm=arm, model=model)
            add_receipt(author, f"author-{card}", frozen["prompts"][arm + ".txt"], index["sha256"][name])
            index["authors"].append(author)
        reviewer = plan["reviewer"]["model"] if mode == "study" else models[(group + 1) % len(models)]
        review = dict(model=reviewer, cards=cards)
        inputs = {"tasks.md": frozen["task"], "rubric.md": frozen["rubric"]}
        for card in cards:
            name = f"card-{card}.md"
            inputs[name] = index["sha256"][name]
        outputs = {}
        for stage in ("cold", "judgment"):
            name = f"{stage}-{group}.md"
            index["sha256"][name] = save(root, name, f"{stage} comments on {' and '.join(cards)}")
            review[stage] = name
            outputs[name] = index["sha256"][name]
        add_receipt(review, f"review-{group}", inputs, outputs)
        index["reviews"].append(review)

    def run(*options, as_release=False):
        index["frozen_inputs_sha256"] = save(root, "frozen-inputs.json", json.dumps(frozen))
        if "--inputs-only" not in options:
            save(root, "release-evidence.json", json.dumps(index))
        monkeypatch.setattr(sys, "argv", (argv[:5] if as_release else argv) + list(options))
        return main()

    return root, frozen, index, run


def test_complete_inventory(batch, capsys):
    assert batch[3]() == 0
    assert "Evidence inventory complete: 2 scenarios, 6 answers, 6 cross-model reviews" in capsys.readouterr().out


@pytest.mark.parametrize("batch", ["release", "study"], indirect=True)
def test_preflight_and_review_scope(batch, capsys):
    root, frozen, index, run = batch
    study = frozen["plan"]["purpose"] == "study"
    count = 3 if study else 6
    assert run("--inputs-only") == 0
    assert not (root / "release-evidence.json").exists()
    output = capsys.readouterr().out
    fingerprint = digest(root / "frozen-inputs.json")
    assert f"{count} planned answers" in output and f"--frozen-sha256 {fingerprint}" in output
    assert "gpt-6.2-astra -> actual gpt-6.3-astra" in output
    assert run("--frozen-sha256", fingerprint) == 0
    summary = capsys.readouterr().out
    assert f"{count} answers, {count} cross-model reviews" in summary
    assert ("Study only (not for release)" if study else "Release plan") in summary
    if study:
        assert run("--frozen-sha256", fingerprint, as_release=True) == 1
        assert "expected a frozen release plan" in capsys.readouterr().err
    assert run() == 1
    assert "--frozen-sha256" in capsys.readouterr().err
    frozen["plan"]["models"][0]["host"] = "redefined after observation"
    assert run("--frozen-sha256", fingerprint) == 1
    assert "changed since preflight" in capsys.readouterr().err


@pytest.mark.parametrize("batch", ["release"], indirect=True)
@pytest.mark.parametrize(("defect", "reason"), [
    ("one model", "three release models"),
    ("same family", "one Sol"),
    ("duplicate", "duplicate model"),
    ("missing settings", "settings"),
    ("missing host", "host"),
    ("repeated arm", "exactly these arms"),
    ("extra hint", "unexpected prompt differences"),
])
def test_plan_controls_release_denominator(batch, defect, reason, capsys):
    root, frozen, index, run = batch
    models = frozen["plan"]["models"]
    if defect == "one model":
        del models[1:]
    elif defect == "same family":
        models[1]["model"] = "gpt-6.2-astra"
    elif defect == "duplicate":
        models[1]["model"] = models[0]["model"]
    elif defect == "missing settings":
        models[0]["settings"] = {}
    elif defect == "missing host":
        del models[0]["host"]
    elif defect == "repeated arm":
        frozen["plan"]["arms"].append("with")
    elif defect == "extra hint":
        prompt = (root / "with.txt").read_text(encoding="utf-8") + "\nCheck a particular flaw!"
        frozen["prompts"]["with.txt"] = save(root, "with.txt", prompt)
    assert run("--inputs-only") == 1
    assert reason in capsys.readouterr().err


@pytest.mark.parametrize("batch", ["study"], indirect=True)
@pytest.mark.parametrize(("defect", "reason"), [
    ("self", "self-review"),
    ("same model with prefix", "self-review"),
    ("same ZIP", "same ZIP"),
    ("stale original", "baseline source changed"),
    ("missing arm", "missing model/arm: [('gpt-6.3-astra', 'baseline')]"),
    ("duplicate arm", "duplicate model/arm"),
    ("wrong author", "unregistered model/arm"),
    ("self-review", "self-review"),
    ("wrong reviewer", "unregistered reviewer"),
    ("no receiver", "missing cross-model review"),
    ("no receipt", "missing original run receipt"),
])
def test_study_still_needs_three_arms_and_independent_receipt(batch, defect, reason, capsys):
    root, frozen, index, run = batch
    author = index["authors"][0]["model"]
    if defect == "self":
        frozen["plan"]["reviewer"]["model"] = author
    elif defect == "same model with prefix":
        frozen["plan"]["reviewer"]["model"] = "provider/" + author.upper()
    elif defect == "same ZIP":
        frozen["baseline_sha256"] = frozen["candidate_sha256"]
    elif defect == "stale original":
        frozen["baseline_source_files"]["SKILL.md"] = "0" * 64
    elif defect == "missing arm":
        index["authors"].pop()
    elif defect == "duplicate arm":
        index["authors"][-1]["arm"] = "with"
    elif defect == "wrong author":
        index["authors"][0]["model"] = index["reviews"][0]["model"]
    elif defect == "self-review":
        index["reviews"][0]["model"] = author
    elif defect == "wrong reviewer":
        index["reviews"][0]["model"] = "unknown"
    elif defect == "no receiver":
        index["reviews"].clear()
    elif defect == "no receipt":
        del index["reviews"][0]["receipt"]
    fingerprint = hashlib.sha256(json.dumps(frozen).encode()).hexdigest()
    assert run("--frozen-sha256", fingerprint) == 1
    assert reason in capsys.readouterr().err


@pytest.mark.parametrize("batch", ["release"], indirect=True)
@pytest.mark.parametrize(("rows", "key", "value", "reason"), [
    ("authors", "model", "gpt-6.2-astra", "expected actual model gpt-6.3-astra"),
    ("authors", "host", "other", "host differs"),
    ("authors", "settings", {"reasoning": "low"}, "settings differs"),
    ("reviews", "model", "gpt-6.3-astra", "expected actual model gpt-6.2-sol"),
    ("reviews", "run_id", "author-10", "repeated run ID"),
    ("reviews", "input_sha256", {}, "input or output hash"),
    ("reviews", "output_sha256", {}, "input or output hash"),
])
def test_receipts_match_frozen_conditions_and_reviewed_files(batch, rows, key, value, reason, capsys):
    root, frozen, index, run = batch
    assert run("--inputs-only") == 0
    name = index[rows][0]["receipt"]
    receipt = json.loads((root / name).read_bytes())
    receipt[key] = value
    index["sha256"][name] = save(root, name, json.dumps(receipt))
    assert run("--frozen-sha256", digest(root / "frozen-inputs.json")) == 1
    assert reason in capsys.readouterr().err


@pytest.mark.parametrize(("case", "message"), [
    ("independent", ""),
    ("shared run", "repeated run ID"),
    ("wrong output", "receipt mismatch"),
    ("wrong input", "receipt mismatch"),
    ("one receipt", "independent run receipts needed"),
])
def test_identical_answers_with_run_records(batch, case, message, capsys):
    root, frozen, index, run = batch
    for author in index["authors"][:2]:
        card = author["card"]
        output = f"card-{card}.md"
        # The same business answer may also apply to two different scenarios.
        index["sha256"][output] = save(root, output, "1. Confirm separately.\n2. Confirm separately.")
        if card == "11" and case == "one receipt":
            continue
        receipt = {
            "run_id": "shared" if case == "shared run" else f"invocation-{card}",
            "model": author["model"],
            "input_sha256": frozen["prompts"][author["arm"] + ".txt"],
            "output_sha256": index["sha256"][output],
        }
        if case == "wrong output":
            receipt["output_sha256"] = "0" * 64
        if case == "wrong input":
            receipt["input_sha256"] = "0" * 64
        filename = f"receipt-{card}.json"
        index["sha256"][filename] = save(root, filename, json.dumps(receipt))
        author["receipt"] = filename
    assert run() == (1 if message else 0)
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(("defect", "reason"), [
    ("missing arm", "missing model/arm"),
    ("duplicate arm", "duplicate model/arm"),
    ("borrowed answer", "independent run receipts needed"),
    ("stale zip", "SHA-256 mismatch: rc.zip"),
    ("stale source", "candidate source changed"),
    ("different task", "task missing"),
    ("one scenario", "numbered scenarios: tasks.md"),
    ("incomplete answer", "scenario mismatch"),
    ("missing answer", "missing local evidence"),
    ("edited answer", "SHA-256 mismatch"),
    ("same model", "self-review"),
    ("missing review", "missing cross-model review"),
    ("omitted ID", "review missing card ID"),
    ("reused judgment", "reused evidence"),
    ("outside path", "invalid private filename"),
])
def test_incomplete_inventory(batch, defect, reason, capsys):
    root, frozen, index, run = batch
    first = index["reviews"][0]
    if defect == "missing arm":
        index["authors"].pop()
    elif defect == "duplicate arm":
        index["authors"][0]["arm"] = "without"
    elif defect == "borrowed answer":
        copied = (root / "card-11.md").read_text(encoding="utf-8").replace(" ", "  ")
        index["sha256"]["card-10.md"] = save(root, "card-10.md", copied)
    elif defect == "stale zip":
        index["candidate_sha256"] = "0" * 64
    elif defect == "stale source":
        frozen["source_files"]["SKILL.md"] = "0" * 64
    elif defect == "different task":
        frozen["prompts"]["without.txt"] = save(root, "without.txt", "1. Other case.\n2. Another.")
    elif defect == "one scenario":
        frozen["task"] = save(root, "tasks.md", "1. An extension request.")
    elif defect == "incomplete answer":
        index["sha256"]["card-10.md"] = save(root, "card-10.md", "1. First answer.\n3. Other scenario.")
    elif defect == "missing answer":
        (root / "card-10.md").unlink()
    elif defect == "edited answer":
        save(root, "card-10.md", "Edited.")
    elif defect == "same model":
        first["model"] = index["authors"][0]["model"]
    elif defect == "missing review":
        index["reviews"].pop()
    elif defect == "omitted ID":
        index["sha256"][first["cold"]] = save(root, first["cold"], "10 only; 211 is a different ID")
    elif defect == "reused judgment":
        first["judgment"] = first["cold"]
    elif defect == "outside path":
        first["cold"] = "../cold-0.md"
        index["sha256"][first["cold"]] = "0" * 64
    assert run() == 1
    assert reason in capsys.readouterr().err
