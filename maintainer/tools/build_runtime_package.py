#!/usr/bin/env python3
"""Build an allowlisted runtime zip; maintainer assets never enter the package."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import shutil
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml


ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "maintainer" / "runtime-package.yaml"
sys.path.insert(0, str(ROOT / "scripts"))
from cli_support import validation_environment


def matched(relative: str, patterns: list[str]) -> bool:
    normalized = relative.replace("\\", "/")
    return any(fnmatch.fnmatch(normalized, pattern) for pattern in patterns)


def select_files(config: dict) -> list[Path]:
    include = list(config["include"])
    exclude = list(config.get("exclude", []))
    selected = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or ".git" in path.parts:
            continue
        relative = path.relative_to(ROOT).as_posix()
        if matched(relative, include) and not matched(relative, exclude):
            selected.append(path)
    return sorted(selected, key=lambda item: item.relative_to(ROOT).as_posix())


def file_record(path: Path, root: Path) -> dict[str, object]:
    data = path.read_bytes()
    return {
        "path": path.relative_to(root).as_posix(),
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def source_revision() -> tuple[str, bool]:
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, capture_output=True, env=validation_environment(),
        )
        if revision.returncode or not revision.stdout.strip():
            return "uncommitted-dirty", True
        commit = revision.stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, text=True, capture_output=True, env=validation_environment(),
        )
    except OSError:
        return "uncommitted-dirty", True
    dirty = status.returncode != 0 or bool(status.stdout.strip())
    return (f"{commit}-dirty" if dirty else commit), dirty


def release_source_failures(source_commit: str, source_worktree_dirty: bool) -> list[str]:
    """Reject release artifacts that cannot be traced to one clean Git commit."""
    failures: list[str] = []
    if source_worktree_dirty:
        failures.append(
            "release package requires a clean Git worktree; commit the intended files and rebuild"
        )
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", source_commit):
        failures.append("release package source_commit must be one full clean Git SHA")
    return failures


def runtime_link_failures(root: Path) -> list[str]:
    """Check local Markdown destinations in the staged package, not the source tree.

    Maintenance-only evidence can exist in the checkout while being unavailable to
    installed users. Code examples and external URLs are not distribution links.
    This checks file presence; it does not claim to verify remote URLs or headings.
    """
    failures: list[str] = []
    root = root.resolve()
    for source in sorted(root.rglob("*.md")):
        raw = source.read_text(encoding="utf-8")
        raw = re.sub(r"(?ms)^\s*(`{3,}|~{3,})[^\n]*\n.*?^\s*\1\s*$", "", raw)
        raw = re.sub(r"`[^`\n]+`", "", raw)
        links = re.findall(r"!?\[[^\]\n]*\]\(\s*(<[^>]+>|[^\s)]+)(?:\s+[^)]*)?\)", raw)
        links += re.findall(r"(?m)^\s{0,3}\[[^\]]+\]:\s*(<[^>]+>|\S+)", raw)
        for link in links:
            destination = link[1:-1] if link.startswith("<") else link
            parsed = urlsplit(destination)
            if parsed.scheme or parsed.netloc or not parsed.path:
                continue
            target = (source.parent / unquote(parsed.path)).resolve()
            if not target.is_relative_to(root) or not target.exists():
                failures.append(f"{source.relative_to(root).as_posix()}: runtime link target missing from package: {destination}")
    return failures


def self_check(root: Path) -> list[str]:
    failures: list[str] = []
    commands = (
        [sys.executable, "scripts/ai_delivery_spec_cli.py", "version"],
        [sys.executable, "scripts/validators/validate_spec_config.py", "examples/spec.config.example.yaml"],
        [sys.executable, "scripts/ai_delivery_spec_cli.py", "gate", "--profile", "prd", "--prd", "examples/minimal-v5/requirement-card.md", "--level", "auto"],
    )
    clean_env = {**validation_environment(), "PYTHONDONTWRITEBYTECODE": "1"}
    for command in commands:
        result = subprocess.run(command, cwd=root, text=True, encoding="utf-8", capture_output=True, env=clean_env)
        if result.returncode:
            failures.append(" ".join(command[1:]) + ": " + result.stdout + result.stderr)
    prototype = root / "package-self-check.html"
    prototype.write_text(
        """<!doctype html><main data-testid=\"page-VIEW-CHECK\" data-state=\"ready\"><button data-action=\"ACT-CHECK\">check</button></main><script>const actionHandlers={'ACT-CHECK':()=>document.querySelector('main').setAttribute('data-state','done')};document.addEventListener('click',e=>{const action=e.target.closest('[data-action]')?.dataset.action;if(action)actionHandlers[action]?.();});</script>""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "scripts/quality_gate.py", "--profile", "prototype", "--prototype", prototype.name, "--level", "L2", "--format", "json"],
        cwd=root, text=True, encoding="utf-8", capture_output=True,
        env=clean_env,
    )
    prototype.unlink(missing_ok=True)
    try:
        report = json.loads(result.stdout)
    except ValueError:
        report = None
    if (result.returncode != 0 or not isinstance(report, dict)
            or report.get("profile") != "prototype" or report.get("status") != "PASS"):
        failures.append("runtime gate smoke test: " + result.stdout + result.stderr)
    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, help="target zip; omitted for check-only")
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument("--auto-review", action="store_true",
                        help="compatibility option; discovery is enabled in the standard build")
    layout.add_argument("--legacy-name", action="store_true",
                        help="compatibility option; ai-delivery-spec is the standard name again")
    layout.add_argument("--handoff-name", action="store_true",
                        help="keep the complex-prd-handoff identifier from local preview builds")
    layout.add_argument("--codex-project", action="store_true",
                        help="wrap the unchanged runtime in a new Codex project with a scoped AGENTS.md")
    parser.add_argument("--check", action="store_true", help="validate selection and extracted runtime")
    parser.add_argument(
        "--release", action="store_true",
        help="enforce clean-source release provenance and run extracted-package checks",
    )
    args = parser.parse_args()
    if args.release or args.codex_project or args.legacy_name or args.auto_review or args.handoff_name:
        args.check = True
    route = ROOT / "maintainer/examples/codex-project-routing.md"
    if args.codex_project or args.handoff_name:
        if args.codex_project and not route.is_file():
            parser.error("missing or invalid Codex project route")
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        name = yaml.safe_load(skill.split("---", 2)[1])["name"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64:
            parser.error("invalid skill name")
    if args.codex_project:
        if (route.is_symlink() or not route.resolve().is_relative_to(ROOT.resolve())
                or f".agents/skills/{name}/SKILL.md" not in route.read_text(encoding="utf-8")):
            parser.error("missing or invalid Codex project route")
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    files = select_files(config)
    failures: list[str] = []
    if len(files) > int(config["max_files"]):
        failures.append(f"runtime package has {len(files)} files; budget is {config['max_files']}")
    forbidden = [path for path in files if "maintainer" in path.relative_to(ROOT).parts]
    if forbidden:
        failures.append("maintainer files leaked into runtime package")
    unsafe = [path for path in files if path.is_symlink() or not path.resolve().is_relative_to(ROOT.resolve())]
    if unsafe:
        failures.append("runtime selection contains symlinks or sources outside the package root")
    if failures:
        for failure in failures:
            print("FAIL: " + failure)
        return 1
    skill_heading = next(
        (line for line in (ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines() if line.startswith("# AI Delivery Spec ")),
        "",
    )
    version = skill_heading.removeprefix("# AI Delivery Spec ").split(" ", 1)[0]
    if not version:
        failures.append("SKILL.md does not declare a release version in its H1 heading")
    source_commit, source_worktree_dirty = source_revision()
    if args.release:
        failures.extend(release_source_failures(source_commit, source_worktree_dirty))
    manifest = {
        "schema_version": "5.3.0", "skill_version": version,
        "source_commit": source_commit,
        "source_worktree_dirty": source_worktree_dirty,
        "files": [],
    }
    temp = (ROOT / "build" / f"runtime-package-{os.getpid()}").resolve()
    if temp.parent != (ROOT / "build").resolve():
        raise ValueError("runtime package staging path escaped build directory")
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True, exist_ok=True)
    try:
        for source in files:
            target = temp / source.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            data = source.read_bytes()
            # Change the invoked name without changing install paths, filenames or URLs.
            relative = source.relative_to(ROOT).as_posix()
            if args.handoff_name:
                if relative == "SKILL.md":
                    data = data.replace(b"name: " + name.encode(), b"name: complex-prd-handoff", 1)
                elif relative in {"README.md", "agents/openai.yaml"}:
                    data = data.replace(b"$" + name.encode(), b"$complex-prd-handoff")
            target.write_bytes(data)
            manifest["files"].append(file_record(target, temp))
        (temp / "runtime-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # Always check shipped links, even when callers skip executable smoke tests.
        failures.extend(runtime_link_failures(temp))
        if args.check:
            failures.extend(self_check(temp))
        if args.output and not failures:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(args.output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                members = [source.relative_to(ROOT).as_posix() for source in files]
                prefix = "ai-delivery-spec-project/" if args.codex_project else ""
                folder = prefix + f".agents/skills/{name}/" if prefix else ""
                entries = [(folder + name, temp / name) for name in [*members, "runtime-manifest.json"]]
                if prefix:
                    entries.append((prefix + "AGENTS.md", route))
                for name, path in entries:
                    # Host filesystem timestamps and permissions are not release inputs.
                    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    info.create_system = 3
                    info.external_attr = 0o100644 << 16
                    archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
        try:
            temp.parent.rmdir()
        except OSError:
            pass
    if failures:
        for failure in failures:
            print("FAIL: " + failure)
        return 1
    print(f"PASS: runtime allowlist contains {len(files)} source files (budget {config['max_files']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
