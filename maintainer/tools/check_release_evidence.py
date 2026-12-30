#!/usr/bin/env python3
"""Verify the frozen inputs and inventory of a numbered text comparison."""

import argparse
import hashlib
import io
import json
import re
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile


LEGACY_MODELS = ("gpt-6.2-sol", "gpt-6.2-astra", "deepseek-flash")
RELEASE_ARMS = ("with", "without")
STUDY_ARMS = (*RELEASE_ARMS, "baseline")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verified(path, expected):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == expected, f"SHA-256 mismatch: {path.name}")
    return data


def as_text(data, name):
    value = data.decode("utf-8-sig").replace("\r\n", "\n").strip()
    require(value, f"empty evidence: {name}")
    return value


def sections(content, name, distinct_tasks=False):
    # Numbered paragraphs are shared across the task bundle and first answers.
    parts = re.split(r"(?m)^([1-9][0-9]*)\.[ \t]+", content)
    numbers, bodies = parts[1::2], [body.strip() for body in parts[2::2]]
    require(len(numbers) >= 2 and len(numbers) == len(set(numbers))
            and all(bodies) and (not distinct_tasks or len(set(bodies)) == len(bodies)),
            f"need distinct, nonempty numbered scenarios: {name}")
    return set(numbers)


def model_name(model):
    return model.casefold().split("/")[-1].strip()


def release_family(model):
    # Revisions may change. Only count recognizable actual models in this format.
    name = model_name(model)
    match = re.fullmatch(r"gpt-\d+(?:\.\d+)*-(sol|astra)(?:-\d[\d-]*)?", name)
    if match:
        return match.group(1)
    if re.fullmatch(r"deepseek-(?:v\d+(?:\.\d+)*-)?flash(?:-\d[\d-]*)?", name):
        return "deepseek-flash"
    raise ValueError(f"unrecognized release model: {model}. Check the actual ID or review privately")


def matrix(frozen, study):
    if "plan" not in frozen:
        require(not study, "a study needs a frozen plan")
        return LEGACY_MODELS, RELEASE_ARMS, {}

    plan = frozen["plan"]
    purpose = "study" if study else "release"
    require(isinstance(plan, dict) and plan.get("purpose") == purpose,
            f"expected a frozen {purpose} plan. Use --study only for research")
    arms = plan["arms"]
    expected = STUDY_ARMS if study else RELEASE_ARMS
    require(isinstance(arms, list) and sorted(arms) == sorted(expected),
            f"{purpose} needs exactly these arms: {', '.join(expected)}")
    authors = plan["models"]
    require(isinstance(authors, list) and len(authors) == (1 if study else 3),
            f"expected {'one study author' if study else 'three release models'} in frozen plan")
    profiles = {}
    for row in authors + ([plan["reviewer"]] if study else []):
        for key in ("requested", "model", "host"):
            require(isinstance(row.get(key), str) and row[key].strip() == row[key] and row[key],
                    f"invalid frozen {key} for {row.get('model')}")
        model = row["model"]
        require(isinstance(row.get("settings"), dict) and row["settings"],
                f"freeze host settings and tool access for {model}")
        require(model_name(model) and model_name(model) not in {model_name(m) for m in profiles},
                f"duplicate model or self-review in plan: {model}")
        profiles[model] = row
    if not study:
        require({release_family(m) for m in profiles} == {"sol", "astra", "deepseek-flash"},
                "freeze one Sol, one Astra and one DeepSeek Flash actual model for release")
    return [row["model"] for row in authors], arms, profiles


def check(candidate, root, *, study=False, baseline=None, inputs_only=False, frozen_sha256=None):
    root = root.resolve()

    def private(name):
        # Only filenames are accepted in the flat private evidence directory.
        require(isinstance(name, str) and re.fullmatch(r"[\w-]+[.][\w-]+", name),
                "invalid private filename")
        path = root / name
        require(path.resolve().parent == root and path.is_file(), f"missing local evidence: {name}")
        return path

    raw = private("frozen-inputs.json").read_bytes()
    fingerprint = hashlib.sha256(raw).hexdigest()
    if frozen_sha256 is not None:
        require(frozen_sha256 == fingerprint, "frozen-inputs.json changed since preflight")
    frozen = json.loads(raw)
    models, arms, profiles = matrix(frozen, study)
    require(study == (baseline is not None), "use --study and --baseline <original ZIP> together")
    if inputs_only:
        require(profiles, "input preflight needs a frozen plan")
    else:
        require(not profiles or frozen_sha256,
                "supply --frozen-sha256 from the independently retained input preflight")
        index = json.loads(private("release-evidence.json").read_bytes())
        require(fingerprint == index["frozen_inputs_sha256"], "index refers to different frozen inputs")
        if profiles:
            require(index["candidate_sha256"] == frozen["candidate_sha256"],
                    "index refers to a different candidate ZIP")

    def read(name, digest):
        return as_text(verified(private(name), digest), name)

    task = read("tasks.md", frozen["task"])
    rubric = read("rubric.md", frozen["rubric"])
    scenarios = sections(task, "tasks.md", distinct_tasks=True)
    prompts = {arm: read(arm + ".txt", frozen["prompts"][arm + ".txt"]) for arm in arms}
    for arm, prompt in prompts.items():
        require(task in prompt and rubric not in prompt, f"task missing or rubric exposed: {arm}")

    def check_sources(path, digest, sources, arm):
        label = "candidate" if arm == "with" else "baseline"
        require(isinstance(sources, dict) and "SKILL.md" in sources, f"missing frozen {label} SKILL.md")
        texts = []
        with ZipFile(io.BytesIO(verified(path, digest))) as archive:
            for name, expected in sources.items():
                require(archive.namelist().count(name) == 1, f"missing or ambiguous ZIP source: {name}")
                data = archive.read(name)
                require(hashlib.sha256(data).hexdigest() == expected, f"{label} source changed: {name}")
                source = as_text(data, name)
                require(source in prompts[arm] and source not in prompts["without"],
                        f"prompt/source mismatch: {arm} / {name}")
                texts.append(source)
        if profiles:
            common = prompts[arm]
            for source in sorted(set(texts), key=len, reverse=True):
                common = common.replace(source, "", 1)
            require(common.split() == prompts["without"].split(),
                    f"unexpected prompt differences beyond frozen sources: {arm}")

    check_sources(candidate, (frozen if profiles else index)["candidate_sha256"], frozen["source_files"], "with")
    if study:
        require(frozen["baseline_sha256"] != frozen["candidate_sha256"],
                "baseline and candidate refer to the same ZIP")
        check_sources(baseline, frozen["baseline_sha256"], frozen["baseline_source_files"], "baseline")
        require(prompts["baseline"] != prompts["with"], "identical baseline and candidate prompts")
    for model, profile in profiles.items():
        if model != profile["requested"]:
            print(f"Requested {profile['requested']} -> actual {model}. Report separately.")
    expected = {(model, arm) for model in models for arm in arms}
    if inputs_only:
        print(f"Inputs only: {len(scenarios)} scenarios, {len(expected)} planned answers. "
              f"Save independently: --frozen-sha256 {fingerprint}")
        return

    # Textual agreement is possible. Ambiguous copies need independent run records.
    inputs = {" ".join(value.split()) for value in (task, rubric, *prompts.values())}
    answer_runs = {}
    run_ids = set()

    def check_run(row, label, inputs_hash, outputs_hash):
        if not row.get("receipt"):
            require(not profiles, f"missing original run receipt: {label}. Preserve partial evidence privately")
            return None
        receipt_name = row["receipt"]
        receipt = json.loads(read(receipt_name, index["sha256"][receipt_name]))
        run_id = receipt["run_id"]
        require(isinstance(run_id, str) and run_id.strip() and run_id.strip() not in run_ids,
                f"missing or repeated run ID: {label}")
        run_ids.add(run_id.strip())
        model = row["model"]
        require(receipt.get("model") == model,
                f"receipt mismatch: {label} expected actual model {model}, got {receipt.get('model')}")
        if profiles:
            for key in ("requested", "host", "settings"):
                require(json.dumps(receipt.get(key), sort_keys=True) ==
                        json.dumps(profiles[model][key], sort_keys=True),
                        f"receipt mismatch: {label} / {model} / {key} differs from plan")
        require(receipt.get("input_sha256") == inputs_hash and receipt.get("output_sha256") == outputs_hash,
                f"receipt mismatch: {label} / {receipt_name} input or output hash")
        return run_id

    authors = {}
    completed = set()
    for row in index["authors"]:
        card, model, arm = row["card"], row["model"], row["arm"]
        require(isinstance(card, str) and re.fullmatch(r"[\w-]+", card) and card not in authors,
                "invalid or duplicate card ID")
        require((model, arm) in expected, f"unregistered model/arm: {model} / {arm} on card {card}")
        require((model, arm) not in completed, f"duplicate model/arm: {model} / {arm} on card {card}")
        name = f"card-{card}.md"
        answer = read(name, index["sha256"][name])
        require(sections(answer, f"card-{card}") == scenarios, f"scenario mismatch: card-{card}")
        normalized = " ".join(answer.split())
        require(normalized not in inputs, f"input supplied as answer: {card}")
        run_id = check_run(row, f"card-{card}", frozen["prompts"][arm + ".txt"], index["sha256"][name])
        answer_runs.setdefault(normalized, []).append(run_id)
        authors[card] = model
        completed.add((model, arm))
    require(completed == expected, f"missing model/arm: {sorted(expected - completed)}")
    for records in answer_runs.values():
        require(len(records) == 1 or all(records), "matching answers: independent run receipts needed")

    seen = set(answer_runs) | inputs

    def review_record(name):
        value = read(name, index["sha256"][name])
        normalized = " ".join(value.split())
        require(normalized not in seen, f"reused evidence: {name}")
        seen.add(normalized)
        return value

    reviewed = set()
    for row in index["reviews"]:
        reviewer, cards = row["model"], row["cards"]
        require(reviewer in (profiles or models), f"unregistered reviewer: {reviewer}")
        require(isinstance(cards, list) and cards, f"missing review cards: {reviewer}")
        cold, judgment = review_record(row["cold"]), review_record(row["judgment"])
        reviewed_files = {"tasks.md": frozen["task"], "rubric.md": frozen["rubric"]}
        for card in cards:
            require(card in authors and card not in reviewed, f"unknown or repeated review: {card}")
            require(reviewer != authors[card], f"self-review: {card} needs a different actual model")
            label = rf"(?<![A-Za-z0-9_]){re.escape(card)}(?![A-Za-z0-9_])"
            require(re.search(label, cold) and re.search(label, judgment),
                    f"review missing card ID: {card}")
            name = f"card-{card}.md"
            reviewed_files[name] = index["sha256"][name]
            reviewed.add(card)
        if profiles:
            outputs = {row[key]: index["sha256"][row[key]] for key in ("cold", "judgment")}
            check_run(row, f"review {cards}", reviewed_files, outputs)
    require(reviewed == set(authors), f"missing cross-model review: {sorted(set(authors) - reviewed)}")
    scope = "Study only (not for release)" if study else ("Release plan" if profiles else "Legacy inventory")
    print(f"{scope}. Evidence inventory complete: {len(scenarios)} scenarios, {len(completed)} answers, "
          f"{len(reviewed)} cross-model reviews. Model execution, blind conditions and semantic quality "
          "require separate verification.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "See maintainer/release-evaluation.md for frozen-inputs.json, release-evidence.json, "
        "original run records and private review of other formats. Legacy inventories omit plan."))
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    parser.add_argument("--inputs-only", action="store_true", help="check inputs before any answers exist")
    parser.add_argument("--frozen-sha256", help="digest retained independently at input preflight")
    parser.add_argument("--study", action="store_true", help="one author model, three arms, research only")
    parser.add_argument("--baseline", type=Path, help="original Skill ZIP for --study")
    args = parser.parse_args()
    try:
        check(args.candidate, args.evidence_dir, study=args.study, baseline=args.baseline,
              inputs_only=args.inputs_only, frozen_sha256=args.frozen_sha256)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, BadZipFile) as error:
        print(f"Incomplete evidence: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
