#!/usr/bin/env python3
"""Small helper CLI for AI Delivery Spec delivery packages."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from cli_support import QUERY_TRUTH_HELP, validation_environment, dependency_message, output_conflicts, shell_command

try:
    import yaml
    from jsonschema import Draft202012Validator, FormatChecker
except ModuleNotFoundError as exc:  # pragma: no cover - clean-machine path
    missing = getattr(exc, "name", "PyYAML/jsonschema")
    message = dependency_message(getattr(exc, "name", "PyYAML/jsonschema"), "en-US" in sys.argv)
    print(message, file=sys.stderr)
    raise SystemExit(4) from exc


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


ROOT = Path(__file__).resolve().parents[1]
MAINTAINER_DIR = ROOT / "maintainer"


DELIVERY_DIRS = (
    "truth",
    "projections",
    "prototype",
    "acceptance",
    "changes",
    "agents",
    "evidence",
)

REQUIREMENT_DIRS = (
    "reviews",
    "changes",
    "acceptance",
    "exports",
    "slices",
    "crosscut",
    "integration",
)


def current_version() -> str:
    text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    match = re.search(r"AI Delivery Spec\s+(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)", text)
    return match.group(1) if match else "unknown"


def validate_runtime_manifest(root: Path, expected_skill_version: str | None = None) -> list[str]:
    """Verify shipped sources; tolerate bytecode produced for declared modules."""
    manifest_path = root / "runtime-manifest.json"
    if not manifest_path.is_file():
        return ["runtime-manifest.json is missing"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return [f"runtime manifest cannot be verified: {exc}"]
    if not isinstance(manifest, dict):
        return ["runtime manifest root must be an object"]

    failures: list[str] = []
    required = {"schema_version", "skill_version", "source_commit", "source_worktree_dirty", "files"}
    missing_fields = sorted(required - set(manifest))
    if missing_fields:
        failures.append("runtime manifest missing required fields: " + ", ".join(missing_fields))
    extra_fields = sorted(set(manifest) - required)
    if extra_fields:
        failures.append("runtime manifest has unsupported fields: " + ", ".join(extra_fields))
    if manifest.get("schema_version") != "5.3.0":
        failures.append("runtime manifest schema_version must be 5.3.0")
    version = manifest.get("skill_version")
    expected_version = expected_skill_version or current_version()
    if not isinstance(version, str) or version != expected_version:
        failures.append(f"runtime manifest skill_version must match {expected_version}")
    source_commit = manifest.get("source_commit")
    dirty = manifest.get("source_worktree_dirty")
    if not isinstance(source_commit, str) or re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64}|uncommitted)(?:-dirty)?", source_commit) is None:
        failures.append("runtime manifest source_commit must be a full Git SHA or uncommitted, with an optional -dirty suffix")
    if not isinstance(dirty, bool):
        failures.append("runtime manifest source_worktree_dirty must be boolean")
    elif isinstance(source_commit, str) and bool(source_commit.endswith("-dirty")) != dirty:
        failures.append("runtime manifest source_commit and source_worktree_dirty disagree")

    declared: dict[str, dict] = {}
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        failures.append("runtime manifest files must be a non-empty array")
        files = []
    for index, item in enumerate(files):
        if not isinstance(item, dict):
            failures.append(f"runtime manifest files[{index}] must be an object")
            continue
        item_fields = {"path", "size", "sha256"}
        if set(item) != item_fields:
            failures.append(f"runtime manifest files[{index}] must contain exactly path, size and sha256")
            continue
        relative = item.get("path")
        normalized = PurePosixPath(relative) if isinstance(relative, str) else None
        if (
            not relative or normalized is None or normalized.is_absolute()
            or normalized.as_posix() != relative or ".." in normalized.parts
            or "\\" in relative or relative == "runtime-manifest.json"
        ):
            failures.append(f"runtime manifest files[{index}] has unsafe path: {relative!r}")
            continue
        if relative in declared:
            failures.append(f"runtime manifest has duplicate path: {relative}")
            continue
        size, digest = item.get("size"), item.get("sha256")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            failures.append(f"runtime manifest has invalid size: {relative}")
            continue
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            failures.append(f"runtime manifest has invalid sha256: {relative}")
            continue
        declared[relative] = item

    actual: dict[str, Path] = {}
    try:
        for path in root.rglob("*"):
            if path.is_symlink():
                failures.append(f"runtime contains unsupported symlink: {path.relative_to(root).as_posix()}")
            elif path.is_file() and path != manifest_path:
                actual[path.relative_to(root).as_posix()] = path
    except OSError as exc:
        failures.append(f"runtime files cannot be inventoried: {exc}")
    # Normal imports create caches after installation. Only exempt the standard
    # cache of a module in this manifest; arbitrary extra scripts still fail.
    for relative in list(actual):
        cached = PurePosixPath(relative)
        match = re.fullmatch(r"(.+)\.(?:cpython-\d+|pypy\d+)(?:\.opt-\d+)?\.pyc", cached.name)
        if cached.parent.name == "__pycache__" and match:
            source = (cached.parent.parent / (match.group(1) + ".py")).as_posix()
            if source in declared and relative not in declared:
                del actual[relative]
    missing_paths = sorted(set(declared) - set(actual))
    extra_paths = sorted(set(actual) - set(declared))
    if missing_paths:
        preview = ", ".join(missing_paths[:5])
        suffix = f" (+{len(missing_paths) - 5} more)" if len(missing_paths) > 5 else ""
        failures.append(f"runtime manifest declares {len(missing_paths)} missing file(s): {preview}{suffix}")
    if extra_paths:
        preview = ", ".join(extra_paths[:5])
        suffix = f" (+{len(extra_paths) - 5} more)" if len(extra_paths) > 5 else ""
        failures.append(f"runtime manifest does not cover {len(extra_paths)} actual file(s): {preview}{suffix}")
    for relative in sorted(set(actual) & set(declared)):
        try:
            data = actual[relative].read_bytes()
        except OSError as exc:
            failures.append(f"manifest file cannot be read: {relative}: {exc}")
            continue
        item = declared[relative]
        if len(data) != item["size"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
            failures.append(f"manifest file drift: {relative}")
    return failures


def merge_markdown_template(base: str, overlay: str) -> str:
    """Replace exact H2 sections from a small local overlay; keep all other official sections."""
    directive = re.match(r"\s*<!--\s*extends:\s*unified-requirement-prd-template(?:\.md)?\s*-->\s*", overlay, re.I)
    if not directive:
        return overlay
    overlay = overlay[directive.end():]

    def sections(text: str) -> list[tuple[str, int, int]]:
        matches = list(re.finditer(r"(?m)^##\s+(.+?)\s*$", text))
        return [
            (match.group(1).strip(), match.start(), matches[index + 1].start() if index + 1 < len(matches) else len(text))
            for index, match in enumerate(matches)
        ]

    # A local overlay may still use headings from an earlier 5.6.0 worksheet.
    legacy = {
        "目标、范围和主链": "需求概述",
        "术语与通用约定": "通用规则",
        "跨模块交接与验收边界": "跨模块验收",
        "附表：精确合同（确有需要时）": "数据交换说明",
    }
    result = base
    for title, start, end in sections(overlay):
        replacement = overlay[start:end].rstrip() + "\n\n"
        target = next((item for item in sections(result) if item[0].casefold() == title.casefold()), None)
        if not target and title in legacy:
            target = next((item for item in sections(result) if item[0] == legacy[title]), None)
        if target:
            result = result[:target[1]] + replacement + result[target[2]:]
        else:
            result = result.rstrip() + "\n\n" + replacement
    return result.rstrip() + "\n"


def project_human(args: argparse.Namespace) -> int:
    """Create a human-distribution Markdown projection without machine frontmatter."""
    try:
        if args.input.resolve() == args.output.resolve() or (
            args.input.exists() and args.output.exists() and args.input.samefile(args.output)
        ):
            print("BLOCKED: 分发副本与权威源是同一文件；请选择另一个输出路径，源文件未修改。" if args.language == "zh-CN" else
                  "BLOCKED: distribution copy and canonical source are the same file; choose a separate output path. Source unchanged.")
            return 2
        raw = args.input.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        print(f"BLOCKED: 无法读取权威 Markdown：{exc}" if args.language == "zh-CN" else f"BLOCKED: cannot read canonical Markdown: {exc}")
        return 2
    lines = raw.lstrip("\ufeff").splitlines(keepends=True)
    if lines and lines[0].strip() == "---":
        closing = next((index for index, line in enumerate(lines[1:], 1) if line.strip() in {"---", "..."}), None)
        if closing is None:
            print("BLOCKED: YAML frontmatter 未闭合，不能安全生成分发副本" if args.language == "zh-CN" else "BLOCKED: YAML front matter is not closed; no safe distribution projection can be produced")
            return 2
        body = "".join(lines[closing + 1:])
    else:
        body = "".join(lines)
    body = re.sub(r"<!--\s*ADS:[\s\S]*?-->", "", body, flags=re.I)
    body = re.sub(r"\n{3,}", "\n\n", body).lstrip()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(body, encoding="utf-8", newline="\n")
    if args.language == "zh-CN":
        print(f"PASS: 已生成不含机器 frontmatter 的人类分发 Markdown：{args.output}")
    else:
        print(f"PASS: wrote human-distribution Markdown without machine front matter: {args.output}")
    return 0


def _docx_paragraphs(path: Path) -> list[str]:
    paragraphs: list[str] = []
    with zipfile.ZipFile(path) as archive:
        members = [
            name for name in archive.namelist()
            if name == "word/document.xml" or re.fullmatch(r"word/(?:header|footer)\d+\.xml", name)
        ]
        if "word/document.xml" not in members:
            raise ValueError("word/document.xml is missing")
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        for member in members:
            root = ET.fromstring(archive.read(member))
            for paragraph in root.iter(f"{namespace}p"):
                text = "".join(node.text or "" for node in paragraph.iter(f"{namespace}t"))
                if text.strip():
                    paragraphs.append(text.strip())
    return paragraphs


SECRET_ASSIGNMENT_RE = re.compile(
    r'''(?ix)["']?(password|passwd|pwd|api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret[_-]?key)["']?\s*[:=]\s*["']?([^\s"';,]{8,})'''
)
BEARER_SECRET_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}")
PRIVATE_KEY_RE = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
KNOWN_TOKEN_RE = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{20,})\b")


def _looks_like_secret_reference(value: str) -> bool:
    normalized = value.strip("[](){}<>'\" ").casefold()
    if not normalized:
        return True
    safe_markers = ("redacted", "masked", "placeholder", "example", "dummy", "changeme", "secret-", "vault://", "env://", "${")
    return any(marker in normalized for marker in safe_markers) or set(normalized) <= {"*", "x", "-", "_"}


def _secret_issues(paragraphs: list[str]) -> list[str]:
    """Return location-only findings; never echo a suspected secret value."""
    findings: list[str] = []
    for index, paragraph in enumerate(paragraphs, 1):
        if PRIVATE_KEY_RE.search(paragraph):
            findings.append(f"paragraph {index}: probable private key material")
        if BEARER_SECRET_RE.search(paragraph):
            findings.append(f"paragraph {index}: probable bearer credential")
        if KNOWN_TOKEN_RE.search(paragraph):
            findings.append(f"paragraph {index}: probable provider token")
        for match in SECRET_ASSIGNMENT_RE.finditer(paragraph):
            if not _looks_like_secret_reference(match.group(2)):
                findings.append(f"paragraph {index}: probable plaintext credential in {match.group(1)}")
    return findings


def check_distribution(args: argparse.Namespace) -> int:
    """Block metadata, raw Markdown, or probable plaintext secrets in a distribution copy."""
    try:
        if args.document.suffix.casefold() == ".docx":
            paragraphs = _docx_paragraphs(args.document)
        elif args.document.suffix.casefold() in {".md", ".markdown", ".txt", ".html", ".htm", ".yaml", ".yml", ".json"}:
            paragraphs = [line.strip() for line in args.document.read_text(encoding="utf-8").splitlines() if line.strip()]
        else:
            raise ValueError("supported formats: .docx, .md, .markdown, .txt, .html, .yaml, .yml, .json")
    except (OSError, UnicodeError, ValueError, zipfile.BadZipFile, ET.ParseError) as exc:
        message = f"分发副本不可读取：{exc}" if args.language == "zh-CN" else f"Distribution copy is not readable: {exc}"
        payload = {"status": "BLOCKED", "document": str(args.document), "issues": [message]}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.format == "json" else f"BLOCKED: {message}")
        return 2

    issues: list[str] = []
    head = paragraphs[:40]
    machine_key = re.compile(
        r"^(?:document_language|language_source|delivery_level|schema_version|artifact|open_p0_unknown_ids|governance|unknowns|decisions)\s*:",
        re.I,
    )
    for index, paragraph in enumerate(head, 1):
        if paragraph == "---" or machine_key.search(paragraph):
            issues.append(f"paragraph {index}: machine frontmatter leaked")
    markdown_patterns = () if args.document.suffix.casefold() in {".md", ".markdown"} else (
        (re.compile(r"^#{1,6}\s+"), "raw Markdown heading"),
        (re.compile(r"```|~~~"), "raw Markdown fence"),
        (re.compile(r"\*\*[^*]+\*\*|`[^`]+`"), "raw Markdown emphasis/code"),
        (re.compile(r"^\|.*\|$"), "raw Markdown table row"),
    )
    for index, paragraph in enumerate(paragraphs, 1):
        for pattern, label in markdown_patterns:
            if pattern.search(paragraph):
                issues.append(f"paragraph {index}: {label}")
                break
    issues.extend(_secret_issues(paragraphs))
    issue_limit = max(0, args.max_issues)
    displayed_issues = issues if issue_limit == 0 else issues[:issue_limit]
    payload = {
        "status": "BLOCKED" if issues else "PASS",
        "document": str(args.document),
        "paragraphs_checked": len(paragraphs),
        "issue_count": len(issues),
        "issues_truncated": len(displayed_issues) < len(issues),
        "issues": displayed_issues,
        "not_proven": ["layout/rendering", "page breaks", "fonts", "visual fidelity", "absence of encoded/image/contextual secrets"],
    }
    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif issues:
        print("BLOCKED: 分发副本仍含机器元数据、未转换 Markdown 或疑似明文凭据" if args.language == "zh-CN" else "BLOCKED: distribution copy still contains machine metadata, raw Markdown, or a probable plaintext credential")
        for issue in displayed_issues:
            print(f"- {issue}")
    else:
        print("PASS: 分发副本未发现机器 frontmatter、原始 Markdown 或常见明文凭据；仍需渲染与人工隐私复核" if args.language == "zh-CN" else "PASS: no machine front matter, raw Markdown, or common plaintext credential pattern found; rendered layout and human privacy review remain required")
    return 2 if issues else 0


def init_custom(args: argparse.Namespace) -> int:
    """Create a private-by-default, declarative local extension workspace."""
    from team_preferences import PreferenceError, outside_install
    target = args.output.resolve()
    try:
        outside_install(target, ROOT.resolve())
    except PreferenceError as exc:
        print(f"BLOCKED: {exc}；请用 --output 指定团队或项目外置目录 / choose an external team or project directory with --output")
        return 2
    for rel in (
        "domains", "templates", "validators", "learning/candidates/project-local",
        "learning/candidates/review", "learning/usage",
    ):
        (target / rel).mkdir(parents=True, exist_ok=True)
    sharing = getattr(args, "sharing", "local")
    ignore_rules = (
        "*\n!.gitignore\n" if sharing == "local"
        else "learning/evidence/\nlearning/candidates/project-local/\n*.secret.*\n.env\n"
    )
    privacy = "local_only" if sharing == "local" else "private_repository"
    files = {
        target / ".gitignore": ignore_rules,
        target / "config.yaml": (
            f"schema_version: 5.3.0\nprivacy: {privacy}\n"
            "conflict_policy: binding_conflicts_require_DEC-CONFLICT\n"
            "domains:\n  - domain_id: my-team\n    knowledge_file: domains/my-team.md\n"
            "    maturity: local\n    owner: 待指定\n"
            "learning:\n  enabled: false\n  default_reuse_scope: project_only\n"
            "  promotion: manual_review_only\n  public_auto_promotion: false\n"
        ),
        target / "domains" / "my-team.md": "# my-team 私有领域包\n\n## 适用范围\n\n待补充。\n\n## 绑定规则\n\n待补充；与官方规则冲突时登记 DEC-CONFLICT-*。\n",
        target / "templates" / "my-team.md": "<!-- extends: unified-requirement-prd-template.md -->\n\n## 项目私有补充\n\n待补充团队特有的评审或审计要求。\n",
        target / "validators" / "my-team.yaml": (
            "rules:\n  - id: CUST-EXAMPLE-001\n    artifact: prd\n    assertion: must_match\n"
            "    domains: [my-team]\n    severity: GAP\n    pattern: '项目私有补充'\n"
            "    message: PRD 缺少团队私有补充章节\n"
        ),
        target / "learning" / "candidates" / "project-local" / "CAND-EXAMPLE.yaml": (
            "schema_version: 5.3.0\ncandidate_id: CAND-MY-TEAM-001\ndomain: my-team\n"
            "statement: 待确认的团队业务不变量，不得包含客户敏感原文\n"
            "candidate_type: invariant\nstatus: proposed\nreuse_scope: project_only\n"
            "submitted_by: 待指定\ndecision_owner: 待指定\nreuse_approver: null\n"
            "source_refs: [SRC-MY-TEAM-001]\nevidence_refs: [EVD-MY-TEAM-001]\n"
            "applicability: [当前项目]\nexclusions: []\njurisdiction: null\n"
            "regulatory_version: null\nsensitive_data: false\n"
            f'created_at: "{datetime.now(timezone.utc).isoformat()}"\nexpires_at: null\n'
        ),
    }
    for path, content in files.items():
        if not path.exists() or args.force:
            path.write_text(content, encoding="utf-8", newline="\n")
    if sharing == "local":
        print(f"PASS: 已创建本地私有扩展目录 {target}；默认被 custom/.gitignore 阻止提交")
    else:
        print(f"PASS: 已创建团队私域扩展目录 {target}；只应提交到受控私有仓库，敏感证据仍被忽略")
    return 0


def bind_team(args: argparse.Namespace) -> int:
    from team_preferences import PreferenceError, bind_preferences
    try:
        result = bind_preferences(args, ROOT)
    except (PreferenceError, OSError) as exc:
        print(f"BLOCKED: {exc}")
        return 2
    print(json.dumps({"status": "bound", **result}, ensure_ascii=False, indent=2))
    return 0


def show_team(args: argparse.Namespace) -> int:
    from team_preferences import PreferenceError, resolve_preferences
    try:
        result = resolve_preferences(args.project, ROOT, explicit_profile=args.profile)
    except (PreferenceError, OSError) as exc:
        print(f"BLOCKED: {exc}")
        return 2
    print(json.dumps({"status": "resolved", **result}, ensure_ascii=False, indent=2))
    return 0


def init_prd(args: argparse.Namespace) -> int:
    """Copy a selected template only; this does not author or approve a PRD."""
    from team_preferences import PreferenceError, outside_install, resolve_preferences
    try:
        result = resolve_preferences(args.project, ROOT, explicit_profile=args.profile,
                                     template_override=args.template_file)
        source = Path(result["template"]) if result["template"] else ROOT / "references/templates/unified-requirement-prd-template.md"
        output = args.output.resolve() if args.output else args.project.resolve() / ("PRD" + source.suffix.lower())
        outside_install(output, ROOT.resolve())
        protected = {source.resolve(), *(Path(p) for p in result["profiles"] + result["referenced_resources"])}
        same_original = output in protected or (
            output.exists() and any(p.exists() and output.samefile(p) for p in protected)
        )
        if same_original:
            raise PreferenceError("不能覆盖团队原件或绑定 / output must not overwrite authoritative team assets or bindings")
        if output.suffix.lower() != source.suffix.lower():
            raise PreferenceError("输出扩展名须与模板一致；不自动转换格式 / output extension must match template; no implicit conversion")
        if output.exists() and not args.force:
            print(json.dumps({"status": "preserved", "output": str(output), "reason": "已有文件保持原样 / existing file unchanged", **result}, ensure_ascii=False, indent=2))
            return 0
        content = source.read_bytes()
        if source.suffix.lower() == ".docx":
            with zipfile.ZipFile(source) as archive:
                if "word/document.xml" not in archive.namelist():
                    raise PreferenceError("不是有效 DOCX 模板 / invalid DOCX template")
        elif result["template"]:
            overlay = content.decode("utf-8-sig")
            if re.match(r"\s*<!--\s*extends:", overlay, re.I):
                official = (ROOT / "references/templates/unified-requirement-prd-template.md").read_text(encoding="utf-8")
                content = merge_markdown_template(official, overlay).encode("utf-8")
        else:
            text = content.decode("utf-8-sig")
            text = re.sub(r"\A---\s*\n.*?\n---\s*\n", "", text, count=1, flags=re.S)
            text = re.sub(r"<!--\s*ADS:[\s\S]*?-->", "", text, flags=re.I)
            content = text.lstrip().encode("utf-8")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(content)
    except (PreferenceError, OSError, UnicodeError, zipfile.BadZipFile) as exc:
        print(f"BLOCKED: {exc}")
        return 2
    print(json.dumps({"status": "template_only", "output": str(output), "template_source": str(source),
                      "next": "按需求填写并验证；DOCX 原样复制不代表排版已验收 / author and verify the requirement; a copied DOCX is not rendered QA",
                      **result}, ensure_ascii=False, indent=2))
    return 0


def init_delivery(args: argparse.Namespace) -> int:
    target = args.output.resolve()
    target.mkdir(parents=True, exist_ok=True)
    for rel in DELIVERY_DIRS:
        (target / rel).mkdir(parents=True, exist_ok=True)

    config = target / "spec.config.yaml"
    if not config.exists():
        shutil.copyfile(ROOT / "examples/spec.config.example.yaml", config)

    progressive = args.truth_layout == "progressive"
    manifest = target / "manifest.json"
    if not manifest.exists() or args.force:
        payload = {
            "schema_version": "5.3.0",
            "generated_by": f"ai-delivery-spec v{current_version()}",
            "source_of_truth": "truth/index.yaml" if progressive else "truth/product-truth.yaml",
            "artifacts": [
                {
                    "path": "spec.config.yaml",
                    "kind": "project_config",
                    "authority": "project_override",
                    "status": "active",
                }
            ],
            "claims": {
                "schema_validated": False,
                "behaviorally_evaluated": False,
                "expert_reviewed": False,
                "production_validated": False,
            },
        }
        manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if progressive:
        (target / "truth" / "fragments").mkdir(parents=True, exist_ok=True)
        (target / "truth" / "compiled").mkdir(parents=True, exist_ok=True)
        template_pairs = (
            ("product-truth-index-template.yaml", target / "truth" / "index.yaml"),
            ("product-truth-core-fragment-template.yaml", target / "truth" / "fragments" / "00-core.yaml"),
            ("product-truth-module-fragment-template.yaml", target / "truth" / "fragments" / "MOD-EXAMPLE.yaml"),
        )
        for template, destination in template_pairs:
            if not destination.exists() or args.force:
                shutil.copyfile(ROOT / "references" / "templates" / template, destination)
    else:
        truth = target / "truth" / "product-truth.yaml"
        if not truth.exists() or args.force:
            shutil.copyfile(ROOT / "references" / "templates" / "product-truth-template.yaml", truth)

    print(f"initialized delivery package: {target}")
    return 0


def init_requirements(args: argparse.Namespace) -> int:
    """Create the focused requirement-management workspace used by v5.1+."""
    target = args.output.resolve()
    target.mkdir(parents=True, exist_ok=True)
    for rel in REQUIREMENT_DIRS:
        (target / rel).mkdir(parents=True, exist_ok=True)
    templates = (
        ("requirement-intake-template.yaml", target / "intake.yaml"),
        ("requirement-register-template.yaml", target / "register.yaml"),
        ("review-record-template.yaml", target / "reviews" / "REVIEW-CORE-001.yaml"),
        ("change-request-template.yaml", target / "changes" / "CHG-CORE-001.yaml"),
        ("acceptance-run-template.yaml", target / "acceptance" / "ARUN-CORE-001.yaml"),
        ("agent-handoff-manifest-template.yaml", target / "handoff-manifest.yaml"),
    )
    for template, destination in templates:
        if not destination.exists() or args.force:
            shutil.copyfile(ROOT / "references" / "templates" / template, destination)
    prd_destination = target / "PRD.md"
    if not prd_destination.exists() or args.force:
        official = (ROOT / "references" / "templates" / "unified-requirement-prd-template.md").read_text(encoding="utf-8")
        rendered = official
        template_name = getattr(args, "template", None)
        if template_name:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", template_name):
                print("BLOCKED: template 只能包含字母、数字、下划线和连字符")
                return 2
            custom_root = getattr(args, "custom_root", Path("custom")).resolve()
            custom_template = custom_root / "templates" / f"{template_name}.md"
            if not custom_template.is_file():
                print(f"BLOCKED: 本地模板不存在：{custom_template}")
                return 2
            rendered = merge_markdown_template(official, custom_template.read_text(encoding="utf-8"))
        prd_destination.write_text(rendered, encoding="utf-8", newline="\n")
    if args.with_product_truth:
        truth_dir = target / "truth"
        (truth_dir / "fragments").mkdir(parents=True, exist_ok=True)
        (truth_dir / "compiled").mkdir(parents=True, exist_ok=True)
        for template, destination in (
            ("product-truth-index-template.yaml", truth_dir / "index.yaml"),
            ("product-truth-core-fragment-template.yaml", truth_dir / "fragments" / "00-core.yaml"),
            ("product-truth-module-fragment-template.yaml", truth_dir / "fragments" / "MOD-EXAMPLE.yaml"),
        ):
            if not destination.exists() or args.force:
                shutil.copyfile(ROOT / "references" / "templates" / template, destination)
    manifest = {
        "schema_version": "5.3.0",
        "generated_by": f"ai-delivery-spec v{current_version()}",
        "human_baseline": "PRD.md",
        "requirement_register": "register.yaml",
        "independent_product_truth": bool(args.with_product_truth),
        "structured_authority": "truth/index.yaml" if args.with_product_truth else None,
        "authority_rule": "one PRD is the review baseline; optional structured truth must preserve the same stable IDs and cannot become a second PRD",
        "boundary": "requirements_intake_to_acceptance",
        "template": getattr(args, "template", None) or "official:unified-requirement-prd-template",
        "governance": {
            "canonical_authoring_surface": "unified_prd",
            "projection_policy": "update_in_same_change",
        },
    }
    manifest_path = target / "manifest.json"
    if not manifest_path.exists() or args.force:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"initialized requirement workspace: {target}")
    return 0


def run_check(args: argparse.Namespace) -> int:
    if not MAINTAINER_DIR.is_dir():
        if args.profile == "release":
            print(
                "BLOCKED: release assurance is maintainer-only and is not shipped in the runtime package; "
                "run it from a source checkout"
            )
            return 2
        failures = validate_runtime_manifest(ROOT)
        for schema_path in sorted((ROOT / "schemas").glob("*.schema.json")):
            try:
                Draft202012Validator.check_schema(json.loads(schema_path.read_text(encoding="utf-8")))
            except Exception as exc:  # bounded local schema audit; keep the exact filename
                failures.append(f"invalid schema {schema_path.name}: {exc}")
        config_result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "validators" / "validate_spec_config.py"), str(ROOT / "examples" / "spec.config.example.yaml")],
            cwd=ROOT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=validation_environment(),
            capture_output=True,
        )
        if config_result.returncode:
            failures.append("spec config self-check failed: " + ((config_result.stdout or "") + (config_result.stderr or "")).strip())
        if args.product_truth:
            truth_result = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "validators" / "validate_product_truth.py"), str(args.product_truth)],
                cwd=Path.cwd(), text=True, encoding="utf-8", errors="replace",
                env=validation_environment(), capture_output=True,
            )
            if truth_result.returncode:
                failures.append("product truth validation failed: " + ((truth_result.stdout or "") + (truth_result.stderr or "")).strip())
        if failures:
            print(f"BLOCKED: runtime fast check found {len(failures)} issue(s)")
            for failure in failures:
                print("- " + failure)
            return 2
        print("PASS: runtime manifest, JSON Schemas and spec config are internally consistent")
        print("NOT_PROVEN: maintainer release suite; project artifacts; browser behavior; business correctness")
        return 0
    fast_commands: list[list[str]] = [
        [sys.executable, "maintainer/tools/validators/validate_v5_architecture.py"],
        [sys.executable, "scripts/validators/validate_spec_config.py", "examples/spec.config.example.yaml"],
        [sys.executable, "maintainer/tools/validators/validate_domain_coverage.py"],
        [sys.executable, "maintainer/tools/validators/validate_release_claims.py"],
        [sys.executable, "maintainer/checks/check_v540_readme_commands.py"],
    ]
    release_only_commands: list[list[str]] = [
        [sys.executable, "-m", "pytest", "maintainer/tests", "-q", "-p", "no:cacheprovider"],
        [sys.executable, "maintainer/tools/validators/validate_domain_sources.py"],
        [sys.executable, "maintainer/tools/validators/validate_domain_contracts.py"],
        [sys.executable, "scripts/validators/validate_requirement_patterns.py", "references/patterns/common-requirement-patterns.yaml"],
        [sys.executable, "maintainer/checks/check_human_review_contracts.py"],
        [sys.executable, "maintainer/checks/check_execution_state.py"],
        [sys.executable, "scripts/validators/validate_project_domain_capsule.py", "maintainer/examples/generic-energy-capsule-v5/project-domain-capsule.yaml"],
        [sys.executable, "scripts/validators/validate_capsule_composition.py", "--capsule", "maintainer/examples/generic-energy-capsule-v5/project-domain-capsule.yaml"],
        [sys.executable, "scripts/validators/validate_change_package.py", "maintainer/examples/traffic-regulatory-change-v5/change-package.yaml"],
        [sys.executable, "scripts/validators/validate_product_truth.py", "maintainer/examples/publishing-learning-v5/delivery/truth/product-truth.yaml"],
        [sys.executable, "scripts/validators/validate_projection_consistency.py", "--truth", "maintainer/examples/publishing-learning-v5/delivery/truth/product-truth.yaml", "--projection", "maintainer/examples/publishing-learning-v5/delivery/projections/unified-prd.md"],
        [sys.executable, "scripts/validators/validate_release_package.py"],
        [sys.executable, "scripts/validators/validate_validator_wiring.py"],
    ]
    commands = fast_commands if args.profile == "fast" else fast_commands + release_only_commands
    if args.product_truth:
        commands.append(
            [sys.executable, "scripts/validators/validate_product_truth.py", str(args.product_truth)]
        )

    failed = 0
    for cmd in commands:
        print("+ " + " ".join(cmd))
        result = subprocess.run(cmd, cwd=ROOT, text=True, env=validation_environment())
        if result.returncode != 0:
            failed = result.returncode
            if not args.keep_going:
                return failed
    return failed

def run_script(script: str, values: list[str]) -> int:
    # Resolve project-facing arguments from the caller's workspace, not from
    # the installed Skill directory. Bundled resources are located via __file__.
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *values],
        cwd=Path.cwd(), text=True, env=validation_environment(),
    ).returncode


def plan_context(args: argparse.Namespace) -> int:
    values = ["--truth", str(args.truth), "--config", str(args.config)]
    for seed in args.seed_id:
        values.extend(["--seed-id", seed])
    if args.output:
        values.extend(["--output", str(args.output)])
    return run_script("plan_context.py", values)


def query_truth(args: argparse.Namespace) -> int:
    values = ["--truth", str(args.truth), "--output", str(args.output)]
    for item_id in args.ids:
        values.extend(["--id", item_id])
    if args.include_reverse:
        values.append("--include-reverse")
    if args.execution_state:
        values.extend(["--execution-state", str(args.execution_state)])
    return run_script("query_product_truth.py", values)


def triage_requirement(args: argparse.Namespace) -> int:
    values = [str(args.input), "--format", args.format, "--language", args.language]
    if args.output:
        values.extend(["--output", str(args.output)])
    return run_script("triage_requirement.py", values)


def analyze_change(args: argparse.Namespace) -> int:
    values = ["--truth", str(args.truth), "--change", str(args.change), "--max-depth", str(args.max_depth)]
    if args.output:
        values.extend(["--output", str(args.output)])
    return run_script("analyze_change_impact.py", values)


def build_trace(args: argparse.Namespace) -> int:
    return run_script("build_traceability_ledger.py", ["--truth", str(args.truth), "--output", str(args.output), "--baseline-version", args.baseline_version])


def check_examples(args: argparse.Namespace) -> int:
    return run_script("validators/validate_projection_consistency.py",
                      ["--examples", str(args.input), "--format", args.format])


def status_report(args: argparse.Namespace) -> int:
    evals_dir = MAINTAINER_DIR / "evals"
    if not evals_dir.is_dir():
        print("BLOCKED: maintainer evaluation assets are not shipped in the runtime package")
        print(f"runtime skill version: {current_version()}")
        return 2
    coverage = yaml.safe_load((ROOT / "references/domain-coverage.yaml").read_text(encoding="utf-8"))
    fixtures = yaml.safe_load((ROOT / "maintainer/evals/domain-fixtures.yaml").read_text(encoding="utf-8"))
    catalog = yaml.safe_load((ROOT / "maintainer/evals/eval-catalog.yaml").read_text(encoding="utf-8"))
    maturity: dict[str, int] = {}
    practice: dict[str, int] = {}
    for domain in coverage.get("domains", []):
        maturity[domain["maturity"]] = maturity.get(domain["maturity"], 0) + 1
        practice[domain["practice_status"]] = practice.get(domain["practice_status"], 0) + 1
    eval_status: dict[str, int] = {}
    for scenario in catalog.get("scenarios", []):
        eval_status[scenario["status"]] = eval_status.get(scenario["status"], 0) + 1
    report = {
        "schema_version": "5.3.0",
        "skill_version": current_version(),
        "runtime": "pure_v5",
        "domain_packs": {
            "count": len(coverage.get("domains", [])),
            "maturity": maturity,
            "practice_status": practice,
            "production_claims_allowed": sum(
                domain.get("production_claim") == "allowed" for domain in coverage.get("domains", [])
            ),
        },
        "evaluation_assets": {
            "domain_fixtures": len(fixtures.get("fixtures", [])),
            "contract_fixtures_passed": sum(
                fixture.get("status") == "passed" for fixture in fixtures.get("fixtures", [])
            ),
            "catalog_status": eval_status,
        },
        "trace_release_proxy": {
            "status": "historical_5.4.9_reference",
            "public_reference": "https://skillhub.cn/tutorials#trace-evaluation",
            "boundary": "historical 5.4.9 local evidence checklist; not a SkillHub score or a current-version validation result",
            "dimensions": {
                "trust": "passed", "reliability": "passed", "adaptability": "passed",
                "convention": "passed", "effectiveness": "partial",
            },
            "effectiveness_limit": "three private real-project calibration shapes and deterministic regressions exposed and repaired contract gaps, but fresh blind Skill-on/Skill-off repetitions, controlled token/time accounting and versioned human ratings remain incomplete",
            "private_calibration": {
                "sample_shapes": ["same-baseline review A/B", "brownfield review retrofit", "multi-surface prototype acceptance"],
                "publication": "anonymized aggregate only; raw files and customer/project names excluded",
            },
        },
        "known_limitations": [
            "five domain methods have owner-attested production practice; all built-in packs pass deterministic contract checks but fresh-agent/expert maturity remains separate",
            "5.5 checks validate declarations and bounded text candidates; behavioral comparison, human reception and long-term benefit require separate evidence",
            "domain expert, customer, production, legal, safety, and financial correctness are not proven",
            "deterministic fixtures and private brownfield calibration expose method gaps but do not prove implementation or customer acceptance",
        ],
    }
    if args.format == "yaml":
        rendered = yaml.safe_dump(report, allow_unicode=True, sort_keys=False)
    else:
        rendered = (
            "# AI Delivery Spec Status\n\n"
            f"- Version: `{report['skill_version']}` (`pure_v5`)\n"
            f"- Domain packs: {report['domain_packs']['count']}; maturity: `{maturity}`\n"
            f"- Delivery practice: `{practice}`\n"
            f"- Production claims allowed by built-in packs: {report['domain_packs']['production_claims_allowed']}\n"
            f"- Domain fixtures: {report['evaluation_assets']['domain_fixtures']}\n\n"
            "## Known limitations\n\n"
            + "".join(f"- {item}\n" for item in report["known_limitations"])
        )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"PASS: wrote status report to {args.output}")
    else:
        print(rendered, end="")
    return 0


def compile_discovery(args: argparse.Namespace) -> int:
    return run_script(
        "compile_clarification_transcript.py",
        [
            "--contract", str(args.contract), "--transcript", str(args.transcript),
            "--decision", args.decision, "--output", str(args.output),
        ],
    )


def compile_truth(args: argparse.Namespace) -> int:
    values = ["--index", str(args.index)]
    if args.output:
        values.extend(["--output", str(args.output)])
    if args.allow_incomplete:
        values.append("--allow-incomplete")
    return run_script("compile_product_truth.py", values)


def select_primary(path: Path) -> str | None:
    """Survey one declared primary. Never promote a supporting document by its title."""
    from stage_contract import load_artifact
    suffix = path.suffix.casefold()
    if suffix in {".html", ".htm"}:
        # HTML reports can contain quoted markup. Auto selection requires actual UI markers.
        from html.parser import HTMLParser
        class Markers(HTMLParser):
            page = action = False
            def handle_starttag(self, tag, attrs):
                seen = {key for key, value in attrs if value}
                self.page |= bool(seen & {"data-view", "data-page", "data-testid", "data-ads-view"})
                self.action |= "data-action" in seen
        parser = Markers()
        if not path.is_file():
            raise FileNotFoundError(path)
        with path.open(encoding="utf-8-sig") as stream:
            parser.feed(stream.read(65536))
        return "prototype" if parser.page and parser.action else None
    if suffix not in {".md", ".markdown", ".yaml", ".yml", ".json"}:
        return None
    artifact = load_artifact(path)
    meta = artifact.metadata
    if meta.get("artifact_role") == "supporting":
        return None
    kind = str(meta.get("artifact", "")).strip().casefold()
    if suffix not in {".md", ".markdown"}:
        return "requirement" if kind in {"requirement_intake", "requirement_register"} else None
    if kind in {"problem_brief", "solution_sketch", "requirement_brief"}:
        return artifact.stage
    if kind in {"prd", "requirement_card", "unified_prd", "unified_requirement_prd"}:
        return "prd"
    if not kind and meta.get("artifact_mode") in ("card", "prd"):
        return "prd"
    return None


def not_checked(args, status, message, code, **details):
    result = dict(status=status, profile=args.profile, exit_code=code,
                  assessment={"kind": status.lower(), "label": message},
                  coverage="Incomplete", findings=[], **details)
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=True, indent=2))
    else:
        print(f"{status}: {message}")
        for row in details.get("partial_findings", ()):
            print(row["severity"], row["code"], row["artifact"], row["ref"])
    return code


def timed_gate(args, values):
    """Isolate expensive prototype checks. A timeout can never publish a final verdict."""
    import tempfile
    seconds = args.timeout
    cmd = [sys.executable, str(ROOT / "scripts" / "quality_gate.py"), *values]
    env = dict(validation_environment(), ADS_GATE_PROGRESS="1")
    process = None
    with tempfile.TemporaryFile() as log:
        try:
            process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=log, env=env, timeout=seconds)
        except subprocess.TimeoutExpired:
            pass  # run() has already terminated and reaped the worker
        log.seek(0)
        partial = []
        last = None
        for line in log:
            if line.startswith(b"ADS:"):
                if process is not None:
                    continue
                try:
                    event = json.loads(line[4:])
                except ValueError:  # interrupted final write
                    continue
                if "code" in event:
                    partial.append(event)
                else:
                    last = event
            else:
                sys.stderr.write(line.decode("utf-8", "replace"))
    if process is not None:
        sys.stdout.write(process.stdout.decode("utf-8").replace("\r\n", "\n"))
        return process.returncode
    inputs = [str(p) for p in (args.prototype or [])]
    en = args.language == "en-US"
    message = (f"Gate timed out after {seconds:g}s. No final verdict. Retry each entry separately or increase --timeout."
               if en else f"检查超过 {seconds:g} 秒，未形成结论。分入口重试或调高 --timeout，保留下列阶段性发现。")
    if last:
        message += " " + last["phase"] + " " + last["artifact"]
    return not_checked(args, "INCOMPLETE", message, 5, timeout_seconds=seconds, last_observed=last,
                       prototype_inputs=inputs, partial_findings=partial,
                       retry_command=shell_command([sys.executable, Path(__file__).resolve(), *sys.argv[1:]]))


def seconds_budget(value):
    import math
    parsed = float(value)
    if not math.isfinite(parsed) or not 0 < parsed <= 86400:
        raise argparse.ArgumentTypeError("0 < seconds <= 86400")
    return parsed


def quality_gate(args: argparse.Namespace) -> int:
    if getattr(args, "static_report", None) is not None and args.profile != "prototype":
        return not_checked(args, "INPUT_ERROR", "--static-report 仅用于单份静态 HTML，请指定 --profile prototype", 2)
    if args.compare_result and args.profile not in {"prd", "prototype", "handoff", "full"}:
        return not_checked(args, "INPUT_ERROR", "--compare-result needs prd, prototype, handoff or full", 2)
    if args.profile == "auto":
        en = args.language == "en-US"
        if len(args.artifact) != 1 or any((args.prototype, args.prd, args.requirement, args.manifest,
                args.inventory, args.acceptance_run, args.review_record, args.prototype_baseline,
                args.require_review_workspace, args.review_runtime_evidence, args.scope_ref, args.domain,
                args.custom_root, args.level != "auto", args.stage != "baseline")):
            return not_checked(args, "INPUT_ERROR", "Auto needs one --artifact without sidecars. For a specific task choose its profile." if en
                               else "自动分流仅接收一个 --artifact。联查、指定范围或验收材料请显式选择 --profile。", 2)
        path = args.artifact[0]
        try:
            detected = select_primary(path)
        except (OSError, UnicodeError, ValueError, yaml.YAMLError, RecursionError) as exc:
            return not_checked(args, "INPUT_ERROR", f"{path}: {exc}", 2)
        if not detected:
            return not_checked(args, "NEEDS_CLASSIFICATION", f"{path}: " + (
                "No unique primary. Identify its use before selecting a profile. Supporting material stays ungraded." if en else
                "未明确主产物类型。按用途选择检查入口，旁证或说明不评分。"), 5, artifact=str(path))
        args.profile = detected
        if detected in ("prd", "prototype", "requirement"):
            setattr(args, detected, [path] if detected == "prototype" else path)
            args.artifact = []
    if args.timeout is not None and args.profile != "prototype":
        return not_checked(args, "INPUT_ERROR", "--timeout applies to --profile prototype only" if args.language == "en-US"
                           else "--timeout 仅用于原型检查，请移除参数。", 2)
    if args.profile in {"frame", "explore", "clarify"}:
        values = [
            "gate", "--profile", args.profile, "--format", args.format,
            "--diagnostics", args.diagnostics, "--max-findings", str(args.max_findings),
            "--language", args.language,
        ]
        for artifact in args.artifact:
            values.extend(["--artifact", str(artifact)])
        return run_script("stage_contract.py", values)
    if (
        args.profile == "requirement"
        and args.requirement
        and args.requirement.suffix.casefold() in {".md", ".markdown"}
    ):
        language = args.language
        if language == "auto" and args.requirement.is_file():
            sample = args.requirement.read_text(encoding="utf-8", errors="ignore")[:4000]
            match = re.search(r"^document_language:\s*([^\s#]+)", sample, re.M)
            language = "en-US" if match and match.group(1).casefold().startswith("en") else "zh-CN"
        if language == "en-US":
            print(
                "BLOCKED: --profile requirement validates YAML requirement registers only. "
                "For a Markdown requirement card or PRD, use: "
                f"python scripts/ai_delivery_spec_cli.py gate --profile prd --prd \"{args.requirement}\" --language en-US"
            )
        else:
            print(
                "BLOCKED: --profile requirement 只校验 YAML 需求登记册；"
                "Markdown 需求卡或 PRD 请改用："
                f"python scripts/ai_delivery_spec_cli.py gate --profile prd --prd \"{args.requirement}\" --language zh-CN"
            )
        return 2
    values = [
        "--profile", args.profile, "--level", args.level, "--stage", args.stage,
        "--format", args.format, "--diagnostics", args.diagnostics,
        "--max-findings", str(args.max_findings), "--language", args.language,
    ]
    if getattr(args, "static_report", None) is not None:
        values.extend(["--static-report", args.static_report])
    if args.compare_result:
        values.extend(["--compare-result", *(str(p) for p in args.compare_result)])
    for scope_ref in args.scope_ref:
        values.extend(["--scope-ref", scope_ref])
    if args.require_review_workspace:
        values.append("--require-review-workspace")
    for domain in args.domain:
        values.extend(["--domain", domain])
    if args.custom_root:
        values.extend(["--custom-root", str(args.custom_root)])
    option_names = {
        "requirement": "--requirement",
        "prd": "--prd",
        "prototype": "--prototype",
        "prototype_baseline": "--prototype-baseline",
        "review_runtime_evidence": "--review-runtime-evidence",
        "inventory": "--inventory",
        "manifest": "--manifest",
        "acceptance_run": "--acceptance-run",
        "review_record": "--review-record",
    }
    for name, option in option_names.items():
        value = getattr(args, name)
        if isinstance(value, list):
            for item in value:
                values.extend([option, str(item)])
        elif value:
            values.extend([option, str(value)])
    if args.profile == "requirement":
        for artifact in args.artifact:
            values.extend(["--register", str(artifact)])
    if args.profile == "prototype":
        args.timeout = args.timeout or 90
        return timed_gate(args, values)
    return run_script("quality_gate.py", values)


def route_stage(args: argparse.Namespace) -> int:
    values = ["route", "--target", args.target, "--format", args.format]
    for artifact in args.artifact:
        values.extend(["--artifact", str(artifact)])
    return run_script("stage_contract.py", values)


def query_domain(args: argparse.Namespace) -> int:
    values = ["--format", args.format, "--limit", str(args.limit),
              "--language", args.language, "--source-detail", args.source_detail]
    if getattr(args, "list", False):
        values.append("--list")
    if args.domain:
        values.extend(["--domain", args.domain])
    if args.search is not None:
        values.extend(["--search", args.search])
    if args.custom_root:
        values.extend(["--custom-root", str(args.custom_root)])
    for section in args.section:
        values.extend(["--section", section])
    return run_script("query_domain.py", values)


def validate_candidate(args: argparse.Namespace) -> int:
    try:
        document = yaml.safe_load(args.input.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        print(f"BLOCKED: 候选知识无法读取：{exc}")
        return 2
    schema = json.loads((ROOT / "schemas/domain-candidate.schema.json").read_text(encoding="utf-8"))
    errors = sorted(
        Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(document),
        key=lambda error: tuple(str(part) for part in error.path),
    )
    failures = [f"{'.'.join(map(str, error.path)) or '<root>'}: {error.message}" for error in errors]
    if isinstance(document, dict):
        scope = document.get("reuse_scope")
        if document.get("sensitive_data") is True and scope != "project_only":
            failures.append("敏感数据候选只能使用 reuse_scope=project_only")
        if scope in {"organization", "public_candidate"}:
            approver = document.get("reuse_approver")
            if not approver:
                failures.append("组织/公共候选必须声明 reuse_approver")
            if approver in {document.get("submitted_by"), document.get("decision_owner")}:
                failures.append("reuse_approver 必须与 submitted_by/decision_owner 职责分离")
        if document.get("status") in {"confirmed", "corroborated"} and not document.get("reuse_approver"):
            failures.append("corroborated/confirmed 候选缺少独立 reuse_approver")
    if failures:
        for failure in failures:
            print(f"BLOCK: CANDIDATE-INVALID: {failure}")
        return 2
    print(f"PASS: 候选知识结构有效，范围={document.get('reuse_scope')}，未执行自动晋升")
    return 0


def load_yaml_object(path: Path, label: str) -> tuple[dict | None, list[str]]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        return None, [f"{label}无法读取：{exc}"]
    if not isinstance(value, dict):
        return None, [f"{label}必须是 YAML/JSON 对象"]
    return value, []


def schema_failures(document: dict, schema_name: str) -> list[str]:
    schema = json.loads((ROOT / "schemas" / schema_name).read_text(encoding="utf-8"))
    return [
        f"{'.'.join(map(str, error.path)) or '<root>'}: {error.message}"
        for error in sorted(
            Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(document),
            key=lambda error: tuple(str(part) for part in error.path),
        )
    ]


def record_candidate_usage(args: argparse.Namespace) -> int:
    if output_conflicts(args.output, args.candidate):
        print("BLOCKED: 使用记录不能覆盖候选知识原件，请另选输出文件。")
        return 2
    candidate, failures = load_yaml_object(args.candidate, "候选知识")
    if candidate is not None:
        failures.extend(schema_failures(candidate, "domain-candidate.schema.json"))
    if failures:
        for failure in failures:
            print(f"BLOCK: CANDIDATE-USAGE-INVALID: {failure}")
        return 2
    payload = {
        "schema_version": "5.3.0",
        "usage_id": args.usage_id,
        "candidate_ref": candidate["candidate_id"],
        "project_ref": args.project,
        "outcome": args.outcome,
        "evidence_refs": args.evidence,
        "notes": args.notes or "",
        "recorded_by": args.recorded_by,
        "recorded_at": args.recorded_at or datetime.now(timezone.utc).isoformat(),
    }
    failures = schema_failures(payload, "domain-usage-log.schema.json")
    if failures:
        for failure in failures:
            print(f"BLOCK: CANDIDATE-USAGE-INVALID: {failure}")
        return 2
    if args.output.exists() and not args.force:
        print(f"BLOCKED: 使用记录已存在：{args.output}；如需明确覆盖请使用 --force")
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")
    print(f"PASS: 已记录 {payload['usage_id']}；候选仍未自动晋升")
    return 0


def assess_candidate(args: argparse.Namespace) -> int:
    candidate, failures = load_yaml_object(args.candidate, "候选知识")
    if candidate is not None:
        failures.extend(schema_failures(candidate, "domain-candidate.schema.json"))
    usage_paths: list[Path] = []
    for value in args.usage:
        if value.is_dir():
            usage_paths.extend(sorted(value.glob("*.yaml")))
        else:
            usage_paths.append(value)
    usages: list[dict] = []
    if args.output and output_conflicts(args.output, args.candidate, *usage_paths):
        print("BLOCKED: 评估报告不能覆盖候选知识或使用记录，请另选输出文件。")
        return 2
    for path in usage_paths:
        usage, read_failures = load_yaml_object(path, f"使用记录 {path}")
        failures.extend(read_failures)
        if usage is None:
            continue
        failures.extend(f"{path}: {item}" for item in schema_failures(usage, "domain-usage-log.schema.json"))
        if candidate is not None and usage.get("candidate_ref") != candidate.get("candidate_id"):
            failures.append(f"{path}: candidate_ref 与候选知识不一致")
        usages.append(usage)
    if not usage_paths:
        failures.append("至少提供一份 --usage 文件或目录")
    if failures:
        for failure in failures:
            print(f"BLOCK: CANDIDATE-ASSESSMENT-INVALID: {failure}")
        return 2

    outcomes = {name: 0 for name in ("adopted", "modified", "rejected", "invalidated", "not_observed")}
    for usage in usages:
        outcomes[usage["outcome"]] += 1
    projects = sorted({usage["project_ref"] for usage in usages})
    supportive = outcomes["adopted"] + outcomes["modified"]
    negative = outcomes["rejected"] + outcomes["invalidated"]
    expired = False
    if candidate.get("expires_at"):
        expires_at = datetime.fromisoformat(str(candidate["expires_at"]).replace("Z", "+00:00"))
        expired = expires_at <= datetime.now(timezone.utc)

    if expired or outcomes["invalidated"]:
        recommendation = "deprecate_or_revise"
        rationale = "候选已过期或存在失效证据，必须先修订来源、适用边界和回归用例"
    elif negative:
        recommendation = "keep_project_only"
        rationale = "存在拒绝复用证据，必须先完成负迁移分析"
    elif candidate["reuse_scope"] == "project_only" and len(projects) >= 2 and supportive >= 2:
        recommendation = "eligible_for_organization_review"
        rationale = "至少两个独立项目形成支持性使用记录，可提交组织级人工评审"
    elif (
        candidate["reuse_scope"] == "organization"
        and candidate.get("status") in {"corroborated", "confirmed"}
        and len(projects) >= 3
        and outcomes["adopted"] >= 2
        and candidate.get("reuse_approver")
        and not candidate.get("sensitive_data")
    ):
        recommendation = "eligible_for_public_review"
        rationale = "已具备跨项目采用和独立审批证据，可提交公共候选评审"
    else:
        recommendation = "collect_more_evidence"
        rationale = "独立项目数量、采用结果或审批证据尚不足"

    result = {
        "schema_version": "5.3.0",
        "candidate_id": candidate["candidate_id"],
        "current_scope": candidate["reuse_scope"],
        "projects": projects,
        "outcomes": outcomes,
        "expired": expired,
        "recommendation": recommendation,
        "rationale": rationale,
        "auto_promoted": False,
        "next_action": "由独立责任人评审；脱敏后移入 candidates/review，修改状态与范围并执行受影响领域回归",
    }
    if args.format == "json":
        rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    elif args.format == "yaml":
        rendered = yaml.safe_dump(result, allow_unicode=True, sort_keys=False)
    else:
        rendered = (
            f"# 候选知识复用评估\n\n- 候选：`{result['candidate_id']}`\n"
            f"- 当前范围：`{result['current_scope']}`\n- 独立项目：`{len(projects)}`\n"
            f"- 结果：`{recommendation}`\n- 依据：{rationale}\n"
            "- 自动晋升：否；必须由独立责任人评审并执行回归。\n"
        )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"PASS: 已写入候选知识评估 {args.output}")
    else:
        print(rendered, end="")
    return 0


def explain_finding(args: argparse.Namespace) -> int:
    from quality_gate import (
        english_guidance_for,
        english_repair_example_for,
        finding_code_match,
        guidance_for,
        repair_example_for,
    )

    code = args.code.strip().upper()
    match = finding_code_match(code)
    if match == "unknown":
        cause_zh = "未知 finding code：当前版本不认识该代码，也未命中任何已知代码家族。"
        fix_zh = "检查拼写和 Skill/CLI 版本；先重跑原门禁并复制其真实 code，不要依据通用文案猜测修复。"
        example_zh = "运行 gate --format json，从 findings[].code 复制完整代码后再次执行 explain-finding。"
        cause_en = "This finding code is unknown to the current Skill/CLI version."
        fix_en = "Check spelling and version, rerun the original gate, and copy its real code instead of guessing from generic guidance."
        example_en = "Run gate --format json, copy the complete findings[].code, then call explain-finding again."
    else:
        cause_zh, fix_zh = guidance_for(code)
        example_zh = repair_example_for(code)
        cause_en, fix_en = english_guidance_for(code)
        example_en = english_repair_example_for(code)
    english = args.language == "en-US"
    payload = {
        "code": code,
        "recognized": match != "unknown",
        "match": match,
        "output_language": "en-US" if english else "zh-CN",
        "cause": cause_en if english else cause_zh,
        "how_to_fix": fix_en if english else fix_zh,
        "repair_example": example_en if english else example_zh,
        "cause_zh": cause_zh, "fix_zh": fix_zh, "repair_example_zh": example_zh,
        "cause_en": cause_en, "fix_en": fix_en, "repair_example_en": example_en,
    }
    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        labels = ("Cause", "Fix", "Example") if english else ("原因", "修复", "示例")
        print(
            f"{code}\n{labels[0]}: {payload['cause']}\n"
            f"{labels[1]}: {payload['how_to_fix']}\n{labels[2]}: {payload['repair_example']}"
        )
    return 2 if match == "unknown" else 0


def resume_execution(args: argparse.Namespace) -> int:
    state = args.state
    if state is None:
        candidates = []
        for pattern in (
            "delivery/evidence/execution-state.yaml",
            "requirements/evidence/execution-state.yaml",
            "*/evidence/execution-state.yaml",
            ".ai-delivery-spec/checkpoints/*.yaml",
        ):
            candidates.extend(path for path in Path.cwd().glob(pattern) if path.is_file())
        if not candidates:
            print("BLOCKED: 未自动发现执行快照；请用 --state 指定 execution-state.yaml")
            return 2
        state = max(set(candidates), key=lambda path: path.stat().st_mtime)
        print(f"INFO: 自动选择最近快照 {state}")
    if not state.is_file():
        print(f"BLOCKED: 执行快照不存在或不是文件：{state}")
        return 2
    return run_script("manage_execution_state.py", ["resume", "--state", str(state)])


def main() -> int:
    help_language = next((sys.argv[index + 1] for index, value in enumerate(sys.argv[:-1]) if value == "--language"), "zh-CN")
    english_help = help_language == "en-US"
    gate_help = lambda en, zh: en if english_help else zh
    parser = argparse.ArgumentParser(prog="ai_delivery_spec_cli.py")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init-delivery", help="Create a resumable delivery/ package layout")
    init.add_argument("--output", type=Path, default=Path("delivery"))
    init.add_argument("--force", action="store_true", help="Overwrite manifest.json skeleton if it exists")
    init.add_argument(
        "--truth-layout", choices=["progressive", "monolith"], default="progressive",
        help="Use small checkpointable fragments by default; monolith is for bounded projects only",
    )
    init.set_defaults(func=init_delivery)

    req_init = sub.add_parser("init-requirements", help="Create a focused intake-to-acceptance requirement workspace")
    req_init.add_argument("--output", type=Path, default=Path("requirements"))
    req_init.add_argument("--force", action="store_true")
    req_init.add_argument("--with-product-truth", action="store_true", help="Add progressive Product Truth only for scale/audit needs")
    req_init.add_argument("--template", help="项目本地模板名（custom/templates/<name>.md）")
    req_init.add_argument("--custom-root", type=Path, default=Path("custom"))
    req_init.set_defaults(func=init_requirements)

    custom = sub.add_parser("init-custom", help="创建默认不提交的本地领域包、模板和声明式校验规则")
    custom.add_argument("--output", type=Path, default=Path("custom"))
    custom.add_argument(
        "--sharing", choices=["local", "team"], default="local",
        help="local=仅本机且整目录默认忽略；team=可进入受控私有仓库，但继续忽略敏感证据",
    )
    custom.add_argument("--force", action="store_true")
    custom.set_defaults(func=init_custom)

    bind = sub.add_parser("bind-team", help=gate_help("Bind existing team templates and design assets outside the skill", "绑定现有团队模板与设计资料，独立于 skill 保存"))
    bind.add_argument("--project", type=Path, default=Path("."))
    bind.add_argument("--team", type=Path, help=gate_help("Team directory or .ads-profile.json to inherit", "继承的团队目录或 .ads-profile.json"))
    bind.add_argument("--template-file", type=Path)
    bind.add_argument("--design-file", type=Path, action="append")
    bind.add_argument("--interaction-file", type=Path, action="append")
    for field in ("team", "template", "design", "interaction"):
        bind.add_argument("--clear-" + field, action="store_true")
    bind.add_argument("--language", choices=["zh-CN", "en-US"], default="zh-CN")
    bind.set_defaults(func=bind_team)

    show = sub.add_parser("show-team", help=gate_help("Resolve active team assets and their authoritative source paths", "读取当前团队资料绑定及其原始文件位置"))
    show.add_argument("--project", type=Path, default=Path("."))
    show.add_argument("--profile", type=Path)
    show.add_argument("--language", choices=["zh-CN", "en-US"], default="zh-CN")
    show.set_defaults(func=show_team)

    prd = sub.add_parser("init-prd", help=gate_help("Create only one PRD template copy using project/team defaults", "沿用项目／团队默认模板，只创建一份 PRD 骨架"))
    prd.add_argument("--project", type=Path, default=Path("."))
    prd.add_argument("--profile", type=Path)
    prd.add_argument("--template-file", type=Path)
    prd.add_argument("--output", type=Path)
    prd.add_argument("--force", action="store_true", help=gate_help("Explicitly replace an existing output, never the source template", "显式替换已有输出，不得覆盖原模板"))
    prd.add_argument("--language", choices=["zh-CN", "en-US"], default="zh-CN")
    prd.set_defaults(func=init_prd)

    human = sub.add_parser("project-human", help=gate_help("Project canonical Markdown into a human-distribution Markdown copy", "将权威 Markdown 投影为不含机器 frontmatter 的人类分发副本"))
    human.add_argument("--input", type=Path, required=True)
    human.add_argument("--output", type=Path, required=True)
    human.add_argument("--language", choices=["zh-CN", "en-US"], default="zh-CN")
    human.set_defaults(func=project_human)

    distribution = sub.add_parser("check-distribution", help=gate_help("Check a DOCX/text distribution copy for metadata, raw-Markdown, or probable credential leakage", "检查 DOCX/文本分发副本是否泄漏机器元数据、原始 Markdown 或疑似凭据"))
    distribution.add_argument("--document", type=Path, required=True)
    distribution.add_argument("--format", choices=["concise", "json"], default="concise")
    distribution.add_argument("--language", choices=["zh-CN", "en-US"], default="zh-CN")
    distribution.add_argument("--max-issues", type=int, default=20, help="0 keeps every issue; default caps context output at 20")
    distribution.set_defaults(func=check_distribution)

    examples = sub.add_parser("check-examples", help="Validate declared local JSON Schema examples and negative rejection reasons; not business acceptance")
    examples.add_argument("--input", type=Path, required=True)
    examples.add_argument("--format", choices=["text", "json"], default="text")
    examples.set_defaults(func=check_examples)

    check = sub.add_parser("check", help="Run fast release-risk checks by default; use --profile release for the full assurance suite")
    check.add_argument("--profile", choices=["fast", "release"], default="fast")
    check.add_argument("--product-truth", type=Path)
    check.add_argument("--keep-going", action="store_true")
    check.set_defaults(func=run_check)

    gate = sub.add_parser("gate", help=gate_help("Check supplied artifacts and evidence declarations", "检查指定产物及证据声明的结构"))
    gate.add_argument("--timeout", type=seconds_budget, help="Prototype worker time budget in seconds (default 90). 原型检查预算秒数，超时单列未完成。")
    gate.add_argument("--compare-result", nargs=2, type=Path, metavar=("EXPECTED", "OBSERVED"),
                      help=gate_help("Compare one independent reference with an observation (CSV or JSON).",
                                     "比对同一笔的独立预期与实读文件（CSV 或 JSON），不代执行。"))
    gate.add_argument("--profile", choices=["auto", "frame", "explore", "clarify", "requirement", "prd", "prototype", "handoff", "full", "stage0", "agent_handoff"], required=True)
    gate.add_argument("--artifact", type=Path, action="append", default=[], help=gate_help("Main frame/explore/clarify artifact; for profile=requirement repeat it for requirement-register sidecars", "auto 根据可识别的声明或 HTML 特征分流单件，未能分类时按用途指定入口。也用于 frame/explore/clarify 主产物；profile=requirement 时可重复提供需求登记册侧车"))
    gate.add_argument("--requirement", type=Path, help=gate_help("Requirement intake or register YAML. For Product Truth use check --product-truth FILE", "需求输入或登记册 YAML。校验 Product Truth 请用 check --product-truth 文件"))
    gate.add_argument("--prd", type=Path)
    gate.add_argument("--prototype", type=Path, action="append", help="Repeat for admin/H5/multi-surface prototypes")
    gate.add_argument("--prototype-baseline", type=Path, help=gate_help("Existing HTML baseline; inherited issues become GAP while new regressions still block", "存量 HTML 基线；相同旧问题降为 GAP，本次新增回归仍阻断"))
    gate.add_argument("--review-runtime-evidence", type=Path, help="当前原型的浏览器评审观察 JSON")
    gate.add_argument("--require-review-workspace", action="store_true", help=gate_help("The requested deliverable includes a review workspace; a plain prototype cannot satisfy it", "本次明确交付评审态；缺少评审合同不能以普通原型检查通过代替"))
    gate.add_argument("--inventory", type=Path, help="Stage 0 brownfield inventory YAML")
    gate.add_argument("--manifest", type=Path, help="Agent handoff manifest YAML")
    gate.add_argument("--acceptance-run", type=Path, action="append", help=gate_help("Executed ARUN-*; repeat to close L3/L4 browser evidence", "已执行的 ARUN-*；L3/L4 原型据此闭合浏览器证据"))
    gate.add_argument("--review-record", type=Path, help=gate_help("Optional review record YAML; validates sign-off closure", "可选评审记录 YAML；用于校验签署闭环"))
    gate.add_argument("--static-report", metavar="SOURCE", help="单份静态阅读稿的用途依据（如原需求章节），不用于交互原型或正式联查")
    gate.add_argument("--level", choices=["auto", "L0", "L1", "L2", "L3", "L4"], default="auto", help=gate_help("Legacy delivery level. PRD text checks may return the same result across levels", "兼容旧交付等级，同一 PRD 的文本检查可能返回相同结果"))
    gate.add_argument("--stage", choices=["frame", "explore", "inventory", "clarify", "specify", "review", "baseline", "prototype", "implementation", "acceptance", "closed"], default="baseline")
    gate.add_argument("--scope-ref", action="append", default=[])
    gate.add_argument("--domain", action="append", default=[], help=gate_help("Active domain ID for scoped custom rules; repeat as needed", "当前工件适用的领域 ID；用于隔离私有规则，可重复"))
    gate.add_argument("--format", choices=["concise", "json"], default="concise")
    gate.add_argument("--language", choices=["auto", "zh-CN", "en-US"], default="auto", help="Human-readable diagnostics; auto follows artifact language")
    gate.add_argument("--diagnostics", choices=["first", "roots", "summary", "full"], default="roots")
    gate.add_argument("--max-findings", type=int, default=20)
    gate.add_argument("--custom-root", type=Path, help=gate_help("Project-local private extension directory; auto-discovers ./custom when omitted", "本地私有扩展目录；省略时门禁自动发现当前目录 custom/"))
    gate.set_defaults(func=quality_gate)

    route = sub.add_parser("route-stage", help="检查显式目标阶段、已有产物和断点；不使用关键词推断意图")
    route.add_argument("--target", choices=["frame", "explore", "intake", "clarify", "specify", "review", "baseline", "change", "acceptance"], required=True)
    route.add_argument("--artifact", type=Path, action="append", default=[])
    route.add_argument("--format", choices=["concise", "json"], default="concise")
    route.set_defaults(func=route_stage)

    explain = sub.add_parser("explain-finding", help="Explain one gate code and show a bounded repair direction")
    explain.add_argument("code")
    explain.add_argument("--format", choices=["concise", "json"], default="concise")
    explain.add_argument("--language", choices=["zh-CN", "en-US"], default="zh-CN")
    explain.set_defaults(func=explain_finding)

    resume = sub.add_parser("resume", help="Verify and resume from the last valid large-project checkpoint")
    resume.add_argument("--state", type=Path, help="省略时自动选择约定目录中最近的快照")
    resume.set_defaults(func=resume_execution)

    context = sub.add_parser("plan-context", help="Create an adaptive context and assurance plan")
    context.add_argument("--truth", type=Path, required=True)
    context.add_argument("--config", type=Path, default=ROOT / "examples/spec.config.example.yaml")
    context.add_argument("--seed-id", action="append", default=[])
    context.add_argument("--output", type=Path)
    context.set_defaults(func=plan_context)

    query = sub.add_parser("query-truth", help="Extract a Product Truth working slice by stable ID",
                           description=QUERY_TRUTH_HELP)
    query.add_argument("--truth", type=Path, required=True)
    query.add_argument("--id", dest="ids", action="append", required=True)
    query.add_argument("--include-reverse", action="store_true")
    query.add_argument("--execution-state", type=Path)
    query.add_argument("--output", type=Path, required=True)
    query.set_defaults(func=query_truth)

    domain = sub.add_parser("query-domain", help="Search Chinese/English domain terms or load a scoped source/section")
    domain.add_argument("--list", action="store_true", help="查看领域中文简介、别名与文件入口")
    domain.add_argument("--domain")
    domain.add_argument("--search")
    domain.add_argument("--limit", type=int, default=12)
    domain.add_argument("--format", choices=["yaml", "markdown"], default="yaml")
    domain.add_argument("--language", choices=["auto", "zh-CN", "en-US"], default="auto")
    domain.add_argument("--source-detail", choices=["compact", "full"], default="compact")
    domain.add_argument("--section", action="append", default=[])
    domain.add_argument("--custom-root", type=Path, default=Path("custom"))
    domain.set_defaults(func=query_domain)

    candidate = sub.add_parser("candidate", help="Validate a project-local knowledge candidate; never auto-promote")
    candidate_sub = candidate.add_subparsers(dest="candidate_command", required=True)
    candidate_validate = candidate_sub.add_parser("validate", help="校验本地候选知识结构与晋级证据；不会自动晋级")
    candidate_validate.add_argument("--input", type=Path, required=True)
    candidate_validate.set_defaults(func=validate_candidate)

    candidate_record = candidate_sub.add_parser("record-usage", help="记录一次候选知识的项目使用结果")
    candidate_record.add_argument("--candidate", type=Path, required=True)
    candidate_record.add_argument("--usage-id", required=True)
    candidate_record.add_argument("--project", required=True)
    candidate_record.add_argument(
        "--outcome", choices=["adopted", "modified", "rejected", "invalidated", "not_observed"], required=True,
    )
    candidate_record.add_argument("--evidence", action="append", required=True)
    candidate_record.add_argument("--recorded-by", required=True)
    candidate_record.add_argument("--recorded-at")
    candidate_record.add_argument("--notes")
    candidate_record.add_argument("--output", type=Path, required=True)
    candidate_record.add_argument("--force", action="store_true")
    candidate_record.set_defaults(func=record_candidate_usage)

    candidate_assess = candidate_sub.add_parser("assess", help="基于跨项目使用证据给出人工晋级建议")
    candidate_assess.add_argument("--candidate", type=Path, required=True)
    candidate_assess.add_argument("--usage", type=Path, action="append", required=True)
    candidate_assess.add_argument("--format", choices=["markdown", "yaml", "json"], default="markdown")
    candidate_assess.add_argument("--output", type=Path)
    candidate_assess.set_defaults(func=assess_candidate)

    triage = sub.add_parser("triage", help="Recommend intake disposition and artifact mode; surface declared and content risk candidates")
    triage.add_argument("--input", type=Path, required=True)
    triage.add_argument("--format", choices=["markdown", "yaml", "json"], default="markdown", help="Default Markdown. Use --format json for automation. 默认 Markdown，批量采集请指定 --format json。")
    triage.add_argument("--output", type=Path)
    triage.add_argument("--language", choices=["auto", "zh-CN", "en-US"], default="auto",
                        help="Output language; auto follows valid task input")
    triage.set_defaults(func=triage_requirement)

    impact = sub.add_parser("impact", help="Analyze bidirectional change impact from seed IDs")
    impact.add_argument("--truth", type=Path, required=True)
    impact.add_argument("--change", type=Path, required=True)
    impact.add_argument("--output", type=Path)
    impact.add_argument("--max-depth", type=int, default=4)
    impact.set_defaults(func=analyze_change)

    trace = sub.add_parser("trace", help="Build a bidirectional traceability ledger")
    trace.add_argument("--truth", type=Path, required=True)
    trace.add_argument("--output", type=Path, required=True)
    trace.add_argument("--baseline-version", default="unversioned")
    trace.set_defaults(func=build_trace)

    status = sub.add_parser("status", help="Maintainer: show evidence-backed domain and evaluation status")
    status.add_argument("--format", choices=["markdown", "yaml"], default="markdown")
    status.add_argument("--output", type=Path)
    status.set_defaults(func=status_report)

    compile_cmd = sub.add_parser("compile-discovery", help="Compile structured clarification turns into Discovery Contract")
    compile_cmd.add_argument("--contract", type=Path, required=True)
    compile_cmd.add_argument("--transcript", type=Path, required=True)
    compile_cmd.add_argument(
        "--decision",
        choices=["READY_FOR_LIGHT_SPEC", "READY_FOR_UNIFIED_PRD", "READY_FOR_PRODUCT_TRUTH", "READY_FOR_CHANGE_PACKAGE", "REVIEW_COMPLETE_WITH_GAPS", "BLOCKED_BY_P0_UNKNOWN"],
        required=True,
    )
    compile_cmd.add_argument("--output", type=Path, required=True)
    compile_cmd.set_defaults(func=compile_discovery)

    truth_cmd = sub.add_parser("compile-truth", help="Compile and validate progressive Product Truth fragments")
    truth_cmd.add_argument("--index", type=Path, required=True)
    truth_cmd.add_argument("--output", type=Path)
    truth_cmd.add_argument("--allow-incomplete", action="store_true")
    truth_cmd.set_defaults(func=compile_truth)

    version = sub.add_parser("version", help="Print AI Delivery Spec version")
    version.set_defaults(func=lambda _args: print(current_version()) or 0)

    reconciliation = sub.add_parser("reconcile", help="从原件取回上下文，按业务输入核对现有样本和实测")
    if sys.argv[1:2] == ["reconcile"]:
        from continuity import configure
        configure(reconciliation)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
