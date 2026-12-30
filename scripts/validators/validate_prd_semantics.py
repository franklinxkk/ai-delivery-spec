#!/usr/bin/env python3
"""PRD 语义一致性静态检查（5.4.x）：悬空引用、ID 前缀碰撞、状态机态数不符、
守卫状态集合互斥（D4 弱信号 WARN）、枚举基数/取值覆盖（D5 弱信号 WARN）、
正文决策冲突（D6）和跨权威表稳定 ID 重复定义（D7）。

纯静态、零 LLM。接线方式：``gate --profile prd`` 由 quality_gate.Gate._check_semantics
调用 ``run_semantic_checks``；也可独立执行：

    python scripts/validators/validate_prd_semantics.py <prd.md>

独立执行退出码：存在 BLOCK 级发现为 1，否则为 0。

D2 误报控制约定（宁严勿宽）：
- 定义位：YAML frontmatter 登记、Markdown 标题、表格首列、列表项开头 ID、
  ``id:`` 机器行、``ID（…）`` 注解定义、``「标签」（ID…）`` 控件定义、
  ``动作：/事件：`` 枚举定义、含“事件”列的状态机表事件列。
- 需求与验收的范围外说明、导航、结构化引用不算定义。结构化关联按所属对象读取。
- 示例行（格式/示例/例如/如 …）只贡献定义、不贡献引用；仅在示例行出现的 ID
  （如 COR-ENTERPRISE_DATA-001 格式举例）整体豁免。
- 通配家族（ACT-DIFF-*）、模板占位（COR-{大项 code…}）不参与判定；
  行内代码（反引号）字面量视为跨文件外部引用（如 intake/stage0 的 SRC-*），豁免。
- 斜杠合并引用（RULE-SUBMIT-001/002、REG-DIFF-HEADER/TOOLBAR）按前缀展开。
- 悬空引用中只有导航式引用（见/详见/参见/遵循 X）是 BLOCK；其余降为 INFO；
  孤儿定义一律 INFO，不影响 PASS。
"""

from __future__ import annotations

import argparse
import os
import re
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ID_FAMILIES = (
    "FLOW", "STEP", "EDGE", "DFD", "RULE", "ACT", "STM", "STATE", "REQ", "MOD",
    "AC", "TEST", "UNK", "ASM", "DEC", "FLD", "METRIC", "EVT", "API", "INT",
    "ROLE", "VIEW", "DRAWER", "MODAL", "POPOVER", "REG", "SRC", "EVD", "ARUN", "CHG", "REV", "REL", "ENT", "COR",
)
_FAMILY = "|".join(ID_FAMILIES)
# Keep section-qualified acceptance labels intact in prose and table references.
_AC_SECTION = r"AC-[0-9]+(?:\.[0-9]+)+(?:-[A-Z0-9]+(?:[_-][A-Z0-9]+)*)?"
ID_RE = re.compile(rf"(?<![A-Za-z0-9-])(?:{_AC_SECTION}|(?:{_FAMILY})-[A-Z0-9](?:[A-Z0-9_-]*[A-Z0-9])?)")
STM_RE = re.compile(r"(?<![A-Za-z0-9-])STM-[A-Z0-9](?:[A-Z0-9_-]*[A-Z0-9])?")
FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.S)
TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*$")

# 示例行只贡献定义、不贡献引用；仅出现于示例行的 ID 整体豁免（格式举例）。
EXAMPLE_MARKERS = ("格式", "示例", "例如", "如：", "如 ", "举例", "e.g.")
# 导航式引用：读者被显式指向定义，未定义即断链 → BLOCK。
NAV_RE = re.compile(
    r"(?:详见|参见|参阅|遵循|(?<![意可听看闻遇])见|\b(?i:see(?:\s+also)?|refer\s+to)\b)"
    r"[\s:：]*(?:[A-Z0-9][A-Z0-9_-]*\s*[/、]\s*)*$"
)
NEGATION_MARKERS = ("禁止", "不得", "不允许", "不准", "避免", "勿", "防止", "会碰撞", "防碰撞")
DEF_ENUM_MARKERS = ("动作：", "动作:", "事件：", "事件:", "区域明细：", "区域：")
CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

TRUNC_TEMPLATE_RE = re.compile(
    r"([A-Z]{2,8})-\{[^{}]{0,80}?(?:前\s*([0-9]+|[一二三四五六七八九十])\s*(?:位|个字符|个字)|截取|截断)[^{}]{0,60}?\}"
)
ENUM_RE = re.compile(r"枚举[值]?[：:]\s*([a-z][a-z0-9_]*(?:\s*[/、,，]\s*[a-z][a-z0-9_]*){2,})")
STATE_CLAIM_RE = re.compile(r"(?<![0-9])([0-9]+|[一二三四五六七八九十])\s*(态|个状态|种状态)")
STATE_TOKEN_RE = re.compile(r"[a-z][a-z0-9_]*")
SNAKE_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])[a-z][a-z0-9]*_[a-z0-9_]*")

# D4：同一动作的“仅 X/Y 可 Z”许可集与“Z ∉ {…} / X/Y 不可 Z”拒绝集。
_GUARD_ALLOW_RE = re.compile(
    r"仅\s*([a-z][a-z0-9_]*(?:\s*[/、,，]\s*[a-z][a-z0-9_]*)+)"
    r"\s*[一-龥]{0,12}?可\s*([一-龥]{2,4})"
)
_GUARD_DENY_SET_RE = re.compile(
    r"state\s*∉\s*[\{（(]?\s*([a-z][a-z0-9_]*(?:\s*[/、,，]\s*[a-z][a-z0-9_]*)+)"
)
_GUARD_DENY_CN_RE = re.compile(
    r"(?<![a-z0-9_])([a-z][a-z0-9_]*(?:\s*[/、,，]\s*[a-z][a-z0-9_]*)+)\s*不可\s*([一-龥]{2,4})"
)
_GUARD_ID_RE = re.compile(r"(?<![A-Za-z0-9-])(?:RULE|ACT)-[A-Z0-9](?:[A-Z0-9_-]*[A-Z0-9])?")

# D5 变体一：基数表述（N 组/类/大项/宫格）。排除章节号/版本号（5.2 大项、v1.1 类）。
CARDINALITY_CLAIM_RE = re.compile(r"(?<![0-9.])([0-9]+|[一二三四五六七八九十])\s*(组|类|大项|宫格)")
_BULLET_RE = re.compile(r"^\s*(?:[-*+]|[0-9]{1,2}[.、)])\s+\S")
# D5 变体二：枚举定义位（“枚举：”标记行 + FLD 字典行的纯中文斜杠链单元格）。
ENUM_SITE_RE = re.compile(r"枚举[值]?[：:]\s*([A-Za-z0-9_一-龥]+(?:\s*[/、,，]\s*[A-Za-z0-9_一-龥]+)+)")
CJK_TOKEN_RE = re.compile(r"^[一-龥]{1,8}$")
FLD_ROW_RE = re.compile(r"^\s*\|\s*FLD-[A-Z0-9-]+")
FLD_ENUM_ROW_HINT_RE = re.compile(r"周期|状态|cycle|state", re.I)
CJK_CHAIN_RE = re.compile(r"^[一-龥]{1,8}(?:\s*/\s*[一-龥]{1,8})+$")


@dataclass(frozen=True)
class SemFinding:
    severity: str  # BLOCK / WARN / INFO
    code: str
    message: str
    ref: str = ""


def _frontmatter_end(raw: str) -> int:
    match = FRONTMATTER_RE.match(raw)
    return match.end() if match else 0


def _headings(lines: list[str]) -> list[tuple[int, str, int]]:
    """Real Markdown headings outside fences: (level, title, line_index)."""
    headings: list[tuple[int, str, int]] = []
    in_fence = False
    for index, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
        elif not in_fence:
            match = re.match(r"^(#{1,6})[ \t]+(.+)", line.rstrip())
            if match:
                title = match.group(2).strip()
                if title.endswith("#"):
                    prefix = title.rstrip("#")
                    if prefix and prefix[-1].isspace():
                        title = prefix.rstrip()
                headings.append((len(match.group(1)), title, index))
    return headings


def _expand_slash(token: str, line: str, end: int) -> list[tuple[str, int, int]]:
    """Expand ``RULE-SUBMIT-001/002`` numeric chains into extra reference occurrences.

    仅展开纯数字段（001/002 风格）；字母段（HEADER/TOOLBAR）歧义太大，不展开。
    """
    head = token.rsplit("-", 1)[0]
    extras: list[tuple[str, int, int]] = []
    cursor = end
    while True:
        match = re.match(r"\s*/\s*([0-9]+)", line[cursor:])
        if not match:
            break
        segment = match.group(1)
        seg_start = cursor + match.start(1)
        cursor += match.end()
        extras.append((f"{head}-{segment}", seg_start, cursor))
    return extras


@dataclass
class PrdIds:
    defined: dict[str, tuple[int, str]] = field(default_factory=dict)
    referenced: dict[str, list[tuple[int, bool]]] = field(default_factory=dict)
    machine_defined: set[str] = field(default_factory=set)
    # Keep the direction, line and individual declarations. A second declaration
    # must not silently overwrite or broaden the first.
    acceptance_links: dict[str, list[tuple[int, set[str]]]] = field(default_factory=dict)


def _machine_ids(ids: PrdIds, text: str, first_line: int, *, metadata: bool = False) -> None:
    """Read YAML/JSON record boundaries and source lines, including inline arrays."""
    try:
        roots = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
    except (yaml.YAMLError, RecursionError):
        return  # A malformed code sample cannot establish a definition or link.
    pending = list(roots)
    visited = set()
    while pending:
        node = pending.pop()
        if node in visited:
            continue  # YAML aliases, including recursive declarations.
        visited.add(node)
        if isinstance(node, yaml.SequenceNode):
            pending.extend(reversed(node.value))
            continue
        if not isinstance(node, yaml.MappingNode):
            continue
        entries = [(k.value, v) for k, v in node.value if isinstance(k, yaml.ScalarNode)]
        scalars = {k: v.value for k, v in entries if isinstance(v, yaml.ScalarNode)}
        owner = scalars.get("id", "")
        if owner.startswith(("REQ-", "AC-")) and (
                scalars.get("stage") in {"deferred", "rejected", "cancelled", "superseded"} or
                scalars.get("scope_status") in {"out_of_scope", "not_applicable", "deferred"}):
            continue
        for key, value in entries:
            if key in {"out_of_scope", "excluded", "history", "examples"}:
                continue
            registry = metadata and node in roots and key in {
                "requirement_id", "requirement_ids", "acceptance_id", "acceptance_ids",
            }
            is_ref = (key.endswith(("_ref", "_refs")) or key in {"refs", "ref"}
                      or not registry and key in {"requirement_ids", "acceptance_ids"})
            if not is_ref and not registry and key != "id":
                pending.append(value)
                continue
            values = value.value if isinstance(value, yaml.SequenceNode) else [value]
            tokens = [v for v in values if isinstance(v, yaml.ScalarNode) and ID_RE.fullmatch(v.value)]
            for token in tokens:
                line = first_line + token.start_mark.line
                if is_ref:
                    ids.referenced.setdefault(token.value, []).append((line, False))
                elif key == "id" and isinstance(value, yaml.ScalarNode):
                    ids.defined.setdefault(token.value, (line, "registry"))
                    ids.machine_defined.add(token.value)
                elif registry and token.value.startswith("REQ-" if key.startswith("requirement") else "AC-"):
                    ids.defined.setdefault(token.value, (line, "registry"))
            if is_ref and (owner.startswith("AC-") and key in {"requirement_ref", "requirement_refs", "requirement_ids"} or
                           owner.startswith("REQ-") and key in {"acceptance_ref", "acceptance_refs", "acceptance_ids"}):
                targets = {token.value for token in tokens}
                if targets and len(tokens) == len(values):
                    ids.acceptance_links.setdefault(owner, []).append((first_line + value.start_mark.line, targets))


# A negative scope label applies to its own object, not the entire line or
# document. "REQ-A（保存）不涉及 REQ-B（支付）" still defines REQ-A.
_EXCLUDED_SECTION = re.compile(
    r"^(?:\d+[.、]?\s*)?(?:本次|本期|本版)?(?:范围外|不在范围内|不涉及|不做|排除项|不纳入范围|out of scope|exclusions?)[:：]?$", re.I
)
_REF_PREFIX = re.compile(
    r"(?:不涉及|不含|不包括|不包含|不覆盖|不做|[不未]纳入|排除|范围外|引用|参照|"
    r"\b(?:out of scope|exclude[ds]?|excluding|see|refer to))(?:以下|旧版)?(?:需求|验收条件|验收项)?[\s:：、（(]*"
    r"(?:(?:REQ|AC)-[A-Z0-9_-]+(?:[（(][^()（）]*[）)])?\s*[,，、和及/]\s*)*$", re.I
)
_EXCLUDED_OBJECT = re.compile(
    r"^\s*(?:[（(][^()（）]*[）)]|[（(])?\s*[,，:：|]?\s*(?:该需求|该项|本项)?(?:本次|本期|本版)?"
    r"(?:不在(?:本次|本期|本版)?(?:需求|验收)?范围|[不未]纳入(?:本次|本期|本版|本规格|范围)|"
    r"(?:不涉及|不包含|不做|不纳入|范围外)(?=\s*(?:[。；;|）)]|$))|(?:is )?(?:out of scope|excluded)\b)", re.I
)


def _record_end(lines: list[str], start: int) -> int:
    """Bound legacy unfenced 'id:' records to adjacent sibling fields and ID lists."""
    indent = lines[start].index("id:")
    end = start + 1
    refs = False
    while end < len(lines):
        line = lines[end]
        key = re.match(r"^([a-z_]+):", line.lstrip())
        if key and key[1] != "id" and len(line) - len(line.lstrip()) == indent:
            refs = key[1].endswith(("_refs", "_ids"))
        elif not (refs and len(line) - len(line.lstrip()) >= indent
                  and re.match(r"""^-\s+['"]?[A-Z]+-[A-Z0-9_-]+['"]?\s*(?:#.*)?$""", line.lstrip())):
            break
        end += 1
    return end


# A column is the owner of the row, or a pointer to another row. Use the
# same distinction for navigation, duplicate definitions and decision review.
_ID_LABEL = re.compile(
    rf"(?:(?:{_FAMILY})(?:/(?:{_FAMILY}))*|评审|决定|决策|需求|规则|验收|动作|来源|证据)?(?:ID|编号|标识)",
    re.I,
)
_REFERENCE_ROLE = re.compile(r"追溯|映射|索引|引用|参考|指向|trace|mapping|index|references?", re.I)


def _column_name(cell: str) -> str:
    return re.sub(r"[\s*_`]", "", cell).casefold()


_METHOD = {"method", "请求方法", "方法", "httpmethod", "请求方式"}
_PATH = {"path", "路径", "接口路径", "请求路径", "url", "endpoint"}
_ROLES = {"角色", "适用角色", "角色名", "角色编号", "role", "roleid"}
_ACCESS = {"权限", "权限值", "读写", "是否允许", "允许", "授权", "effect", "permission", "access"}
_IDEMPOTENCY = {"幂等", "幂等性", "幂等策略", "idempotency"}
_API_FACTS = _METHOD | _PATH | _ACCESS | _IDEMPOTENCY
_SCOPE = {"适用范围", "范围", "租户", "有效期", "版本", "生效期", "版本号", "scope", "version", "tenant"}


def _api_fields(fields):
    """Read whole labels, including grouped headings. Never split values or scopes."""
    facts = set()
    for label in fields:
        parts = re.split(r"[+＋/／、]", label)
        if _API_FACTS.issuperset(parts):
            facts.update(parts)
    return facts


def _signature(fields):
    return bool(_METHOD.intersection(fields) and _PATH.intersection(fields))


def _definition_keys(item_id, fields, cells):
    """Partition by facts actually defined; never use table number as identity."""
    def group(names):
        aliases = {"适用范围": "scope", "范围": "scope", "租户": "tenant",
                   "版本": "version", "版本号": "version", "有效期": "period", "生效期": "period"}
        return tuple(sorted((aliases.get(k, k) if names is _SCOPE else "", v.strip(" `*"))
                            for k, v in zip(fields, cells) if k in names and v.strip(" `*")))

    if item_id.startswith("API-"):
        facts = _api_fields(k for k, v in zip(fields, cells) if v.strip(" `*"))
        scope, roles = group(_SCOPE), group(_ROLES)
        op = group({"操作", "动作", "action", "operation"})
        access = not _ACCESS.isdisjoint(facts)
        # Older role matrices store allow/deny in the operation cell. Such a
        # verdict is not an operation scope, even when a retry policy is added.
        if roles and not access and any(v.casefold() in {"允许", "拒绝", "禁止", "allow", "deny"} for _, v in op):
            access, op = True, ()
        keys = []
        if _signature(facts):
            keys.append(("endpoint", scope))
        if _IDEMPOTENCY.intersection(facts):
            keys.append(("idempotency", scope, roles, op))
        if access or (roles and not keys):
            keys.append(("access", roles, scope, op if access else ()))
        return keys or [("api", scope)]
    if item_id.startswith("UNK-"):
        # Issue and disposition may be complementary. Open/closed conflicts and
        # missing closure evidence are checked independently by the contract.
        if {"决定", "结论", "答复", "解决方案", "resolution", "answer", "decision"}.intersection(fields):
            return [("resolution",)]
        return [("issue",)]
    return [("definition",)]


def _identity_column(title: str, header: list[str]) -> int | None:
    """Require a single owner column. A lookup/mapping table has no such owner."""
    fields = [_column_name(cell) for cell in header]
    owners = [i for i, name in enumerate(fields) if _ID_LABEL.fullmatch(name)]
    if len(owners) > 1:
        owners = [i for i in owners if not fields[i].startswith(("src", "evd", "来源", "证据"))]
    if len(owners) != 1:
        return None
    # An endpoint signature asserts a method and path even under a mapping title.
    if fields[owners[0]].startswith(("api", "id", "编号")) and _signature(_api_fields(fields)):
        return owners[0]
    main = re.split(r"[（(]", title, 1)[0]
    if (_REFERENCE_ROLE.search(main) or any(_REFERENCE_ROLE.match(cell) for cell in header)) and not any(
            "定义" in x or "definition" in x.casefold() for x in [main, *header]):
        return None
    return owners[0]


def _exclusive_scope(text: str) -> set[str]:
    """Allow a navigation suffix, never consume alternatives or exceptions as owners."""
    text = re.sub(r"[`*]", "", text).strip()
    match = re.fullmatch(
        r"(?:仅|只)适用于\s*(REQ-[A-Z0-9_-]+(?:\s*[、,，和及]\s*REQ-[A-Z0-9_-]+)*)"
        r"(?:\s*的[^|。；，,;]+)?(?:[，,。；;]\s*(?:详见|参见|参阅|见)\s*[^，。；;,]+)?[。.]?", text)
    if not match or re.search(r"REQ-|例外|除外|除非|不含|但|另适用|或", text[match.end(1):]):
        return set()
    return {token[0] for token in ID_RE.finditer(match[1])}


def collect_prd_ids(raw: str) -> PrdIds:
    """Split stable-ID occurrences into definition sites and reference sites.

    Defined IDs and references retain their first line and site kind.
    site kind 为 "registry"（frontmatter/表格首列/事件列/区域列/枚举定义）或 "prose"；
    孤儿定义只对 prose 定义位报告，登记册式定义不报告。
    """
    raw = raw.lstrip("\ufeff")
    lines = raw.splitlines()
    fm_end = _frontmatter_end(raw)
    heading_lines = {index: (level, title) for level, title, index in _headings(lines)}
    excluded_level = None
    ids = PrdIds()
    defined, referenced = ids.defined, ids.referenced
    if metadata := FRONTMATTER_RE.match(raw):
        _machine_ids(ids, metadata[1], raw.count("\n", 0, metadata.start(1)) + 1, metadata=True)
    occurrence_lines: dict[str, list[int]] = {}

    def define(token: str, line_no: int, kind: str) -> None:
        if token not in defined:
            defined[token] = (line_no, kind)

    in_fence = False
    fence_kind = ''
    fence_start = 0
    record_end = 0
    offset = 0
    table_header: list[str] = []
    owner_column = None
    title = ''
    for index, line in enumerate(lines):
        line_no = index + 1
        stripped = line.strip()
        line_start = offset
        offset += len(line) + 1
        if line_start < fm_end:
            # Preserve legacy registries for other families. For REQ/AC only
            # explicit declarations count, never prose, comments or *_refs.
            for match in ID_RE.finditer(line):
                if not match[0].startswith(("REQ-", "AC-")):
                    define(match[0], line_no, "registry")
            continue
        if index in heading_lines:
            level, title = heading_lines[index]
            if excluded_level is not None and level <= excluded_level:
                excluded_level = None
            if excluded_level is None and _EXCLUDED_SECTION.fullmatch(title):
                excluded_level = level
        if stripped.startswith("```") or stripped.startswith("~~~"):
            if in_fence and fence_kind in {"yaml", "yml", "json"} and excluded_level is None:
                _machine_ids(ids, "\n".join(lines[fence_start:index]), fence_start + 1)
            in_fence = not in_fence
            fence_kind = stripped.lstrip('`~').strip().lower() if in_fence else ''
            fence_start = index + 1
            continue
        if in_fence or index < record_end:
            continue
        is_table = stripped.startswith("|")

        # 维护表头上下文：事件列/区域（REG）列中的 ID 视为登记式定义。
        if is_table and index + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[index + 1]):
            table_header = _table_cells(line)
            owner_column = _identity_column(title, table_header)
        elif not is_table:
            table_header = []
            owner_column = None

        # An explicit, exclusive AC scope in the definition column is a
        # declaration. A nearby REQ mention or an example is not a mapping.
        if is_table and excluded_level is None and owner_column is not None:
            cells = [cell.strip(" `*") for cell in _table_cells(line)]
            owner = cells[owner_column] if owner_column < len(cells) else ""
            if owner.startswith("AC-") and ID_RE.fullmatch(owner):
                for col, cell in enumerate(cells):
                    if col == owner_column or col >= len(table_header):
                        continue
                    if any(x in table_header[col] for x in ("范围", "定义", "适用")) or (
                            col == 1 and not re.search("示例|例外|反例|样例", table_header[col])):
                        if targets := _exclusive_scope(cell):
                            ids.acceptance_links.setdefault(owner, []).append((line_no, targets))

        occurrences: list[tuple[str, int, int]] = []
        for match in ID_RE.finditer(line):
            token = match.group(0)
            tail = line[match.end():match.end() + 2]
            if tail.startswith("-*") or (tail.startswith("*") and not line[:match.start()].endswith('*')):
                continue  # 通配家族引用（ACT-DIFF-*），不参与判定
            occurrences.append((token, match.start(), match.end()))
            occurrences.extend(_expand_slash(token, line, match.end()))
        if not occurrences:
            continue
        for token, _s, _e in occurrences:
            occurrence_lines.setdefault(token, []).append(line_no)

        # 定义位判定（按出现位置）；表格列规则与注解规则相互独立。
        def_spans: set[int] = set()
        list_lead = re.match(rf"^\s*[-*+]\s+(?:\*\*|__|`)?\s*((?:{_FAMILY})-[A-Z0-9][A-Z0-9_-]*)", line)
        bare_def = re.match(rf"^\s*(?:\*\*|__|`)?((?:{_FAMILY})-[A-Z0-9][A-Z0-9_-]*)(?:\*\*|__|`)?\s*[：:]\s*\S", line)
        machine_def = re.match(rf"^\s*-?\s*id:\s*['\"]?((?:{_FAMILY})-[A-Z0-9][A-Z0-9_-]*)", line)
        if (machine_def and machine_def[1].startswith(("REQ-", "AC-")) and excluded_level is None
                and re.fullmatch(r"""['"]?\s*(?:#.*)?""", line[machine_def.end():])):
            record_end = _record_end(lines, index)
            if record_end > index + 1:
                _machine_ids(ids, "\n".join(lines[index:record_end]), line_no)
                continue
        # The current PRD template gives a scenario its ID on a labelled line.
        # Anchor the label and capture only its value: "参见 AC-*" and IDs later
        # in the same sentence must remain references, never definitions.
        scenario_def = re.match(
            r"^\s*(?:[-*+]\s+)?(?:\*\*|__)?场景编号(?:\*\*|__)?\s*[：:]\s*"
            rf"(?:\*\*|__|`)?({_AC_SECTION}|AC-[A-Z0-9][A-Z0-9_-]*[A-Z0-9]|AC-[A-Z0-9])(?=$|[^A-Z0-9_-])",
            line,
        )
        enum_ranges = [
            (line.index(marker) + len(marker), len(line))
            for marker in DEF_ENUM_MARKERS if marker in line
        ]
        # 动作：/事件：枚举内的字母斜杠链（ACT-REG-DATA-VIEW/EDIT/SAVE）逐段展开为定义。
        for lo, hi in enum_ranges:
            for chain in re.finditer(
                rf"((?:{_FAMILY})-[A-Z0-9][A-Z0-9_-]*(?:\s*/\s*[A-Z0-9][A-Z0-9_-]*)*)", line[lo:hi]
            ):
                parts = [part.strip() for part in chain.group(1).split("/")]
                head = parts[0].rsplit("-", 1)[0]
                for part in parts[1:]:
                    if not re.match(rf"(?:{_FAMILY})-", part):
                        define(f"{head}-{part.rstrip('-')}", line_no, "registry")
        backtick_spans = [(m.start(), m.end()) for m in re.finditer(r"`[^`]*`", line)]
        has_label_annotation = "」" in line
        for token, start, end in occurrences:
            is_def = False
            kind = "prose"
            prefix = line[max(0, start - 120):start].rstrip("`*_ ")
            if NAV_RE.search(prefix[-30:]):
                continue
            if token.startswith(("REQ-", "AC-")):
                suffix = line[end:].lstrip("`*_ ")
                if (excluded_level is not None or _REF_PREFIX.search(prefix)
                        or _EXCLUDED_OBJECT.match(suffix)):
                    continue
            if index in heading_lines:
                is_def = True
            if is_table:
                column = line[:start].count("|") - line[:start].count("\\|") - 1
                if column == owner_column or (owner_column is None and column == 0 and (
                        not table_header or not _REFERENCE_ROLE.match(table_header[0])
                        and not _ID_LABEL.fullmatch(_column_name(table_header[0])))):
                    is_def, kind = True, "registry"
                header_cell = table_header[column] if 0 <= column < len(table_header) else ""
                if "事件" in header_cell:
                    is_def, kind = True, "registry"
                elif token.startswith("REG-") and (header_cell == "REG" or "区域" in header_cell):
                    is_def, kind = True, "registry"
                elif token.startswith("VIEW-") and ("落点" in header_cell or "目标" in header_cell):
                    is_def, kind = True, "registry"
            if list_lead and list_lead.group(1).rstrip("-") == token and list_lead.start(1) == start:
                is_def = True
            if bare_def and bare_def.start(1) == start and bare_def.group(1).rstrip("-") == token:
                is_def = True
            if machine_def and machine_def.start(1) == start and machine_def.group(1).rstrip("-") == token:
                is_def = True
                ids.machine_defined.add(token)
            if scenario_def and scenario_def.start(1) == start and scenario_def.group(1) == token:
                is_def, kind = True, "registry"
            if end < len(line) and line[end] in "（(":
                is_def = True  # ID（…）注解定义
            # Headings and other definition sites already establish this ID.
            if not is_def and has_label_annotation and re.search(rf"」\s*[（(][^（）()]{{0,60}}{re.escape(token)}\b", line):
                is_def = True  # 「控件标签」（ID…）定义
            if any(lo <= start < hi for lo, hi in enum_ranges):
                is_def, kind = True, "registry"  # 动作：/事件：枚举定义
            if is_def:
                def_spans.add(start)
                define(token, line_no, kind)

        for token, start, end in occurrences:
            if start in def_spans:
                continue
            prefix = line[max(0, start - 30):start].rstrip('`* ')
            is_nav = bool(NAV_RE.search(prefix))
            if any(lo <= start < hi for lo, hi in backtick_spans) and not is_nav:
                continue  # 行内代码字面量：跨文件外部引用（intake/stage0 登记册等），豁免
            referenced.setdefault(token, []).append((line_no, is_nav))

    # 仅在示例行出现且未定义的 ID 整体豁免（格式举例，如 COR-ENTERPRISE_DATA-001）。
    for token, lines_seen in occurrence_lines.items():
        if token in defined or any(nav for _, nav in referenced.get(token, ())):
            continue
        if all(
            any(marker in raw_line for marker in EXAMPLE_MARKERS)
            for raw_line in (lines[ln - 1] for ln in set(lines_seen))
        ):
            referenced.pop(token, None)
    return ids


def collect_defined_ids(raw: str) -> set[str]:
    """Return authoritative PRD definition IDs using the shared semantic parser."""
    return set(collect_prd_ids(raw).defined)


def check_dangling_refs(raw: str) -> list[SemFinding]:
    """D2: 引用集 − 定义集 = 悬空引用；定义集 − 引用集 = 孤儿定义。"""
    ids = collect_prd_ids(raw)
    defined, referenced = ids.defined, ids.referenced
    findings: list[SemFinding] = []
    for token in sorted(set(referenced) - set(defined)):
        sites = referenced[token]
        nav_lines = [line_no for line_no, is_nav in sites if is_nav]
        if nav_lines:
            findings.append(SemFinding(
                "BLOCK", "PRD-DANGLING-REF",
                f"正文以“见/详见”导航式引用 {token}，但全文没有该 ID 的定义位，读者与下游工件将断链",
                f"{token}@line {nav_lines[0]}",
            ))
        else:
            first = sites[0][0]
            findings.append(SemFinding(
                "INFO", "PRD-DANGLING-REF",
                f"本文件未定义非导航式引用 {token}；可沿已有权威来源定位，无需为检查重复建立定义表",
                f"{token}@line {first}",
            ))
    for token in sorted(set(defined) - set(referenced)):
        first_line, kind = defined[token]
        if kind != "prose":
            continue  # 登记册式定义（frontmatter/字典表/事件列/枚举）天然无前向引用，不报告
        findings.append(SemFinding(
            "INFO", "PRD-ORPHAN-DEF",
            f"{token} 在本文件只有定义、无引用；单文件检查不能判断跨产物使用或持续跟踪价值，不要求补引用或删编号",
            f"{token}@line {first_line}",
        ))
    return findings


def check_prefix_collision(raw: str) -> list[SemFinding]:
    """D1: 截断式 ID 生成规则作用到同文档枚举后多对一 → 碰撞。"""
    lines = raw.splitlines()
    fm_end = _frontmatter_end(raw)
    in_fence = False
    offset = 0
    rules: list[tuple[str, int | None, int, str]] = []  # (family, width, line_no, sentence)
    enums: list[list[str]] = []
    for index, line in enumerate(lines):
        line_no = index + 1
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            offset += len(line) + 1
            continue
        line_start = offset
        offset += len(line) + 1
        if in_fence or line_start < fm_end:
            continue
        for match in TRUNC_TEMPLATE_RE.finditer(line):
            sentence = next(
                (seg for seg in re.split(r"[。；;]", line) if match.group(0) in seg),
                line,
            )
            if any(marker in sentence for marker in NEGATION_MARKERS):
                continue  # 禁止性说明（“禁止使用前三位截断”）不是生成规则
            width = None
            if match.group(2):
                width = int(match.group(2)) if match.group(2).isdigit() else CN_NUM.get(match.group(2))
            rules.append((match.group(1), width, line_no, sentence.strip()))
        for enum_match in ENUM_RE.finditer(line):
            tokens = [item.strip() for item in re.split(r"[/、,，]", enum_match.group(1)) if item.strip()]
            if len(tokens) >= 2:
                enums.append(tokens)
    findings: list[SemFinding] = []
    for family, width, line_no, sentence in rules:
        if width is None:
            findings.append(SemFinding(
                "INFO", "PRD-ID-PREFIX-COLLISION",
                f"发现截断式 ID 生成规则（{family}-…），但未给出截断宽度，无法静态判定碰撞",
                f"line {line_no}",
            ))
            continue
        if not enums:
            findings.append(SemFinding(
                "INFO", "PRD-ID-PREFIX-COLLISION",
                f"发现截断式 ID 生成规则（{family}-…，前 {width} 位），但文档内未定位 code 枚举，无法静态判定碰撞",
                f"line {line_no}",
            ))
            continue
        groups: dict[str, list[str]] = {}
        for tokens in enums:
            for token in tokens:
                groups.setdefault(token.upper()[:width], []).append(token)
        collisions = {prefix: sorted(set(members)) for prefix, members in groups.items() if len(set(members)) > 1}
        if collisions:
            rendered = "；".join(f"{prefix}←{'、'.join(members)}" for prefix, members in sorted(collisions.items()))
            findings.append(SemFinding(
                "BLOCK", "PRD-ID-PREFIX-COLLISION",
                f"{family} 关联号按前 {width} 位截断生成会发生多对一碰撞：{rendered}。改用完整 code 或保证截断后唯一",
                f"line {line_no}",
            ))
    return findings


def _stm_block(lines: list[str], stm_id: str) -> list[str] | None:
    headings = _headings(lines)
    for index, (level, title, line_index) in enumerate(headings):
        if stm_id not in title:
            continue
        end = len(lines)
        for next_level, _next_title, next_index in headings[index + 1:]:
            if next_level <= level:
                end = next_index
                break
        return lines[line_index:end]
    return None


def _stm_state_count(block: list[str]) -> set[str]:
    """统计状态机表覆盖的状态：状态列首词 + 全表 snake_case 状态词。"""
    states: set[str] = set()
    table = [line for line in block if line.strip().startswith("|")]
    if len(table) < 3:
        return states
    header_cells = [cell.strip() for cell in table[0].strip().strip("|").split("|")]
    state_columns = [
        col for col, cell in enumerate(header_cells)
        if "状态" in cell
        and not any(marker in cell for marker in ("动作", "触发", "事件", "状态机", "变化", "副作用"))
    ]
    for row in table[2:]:
        cells = [cell.strip().strip("`") for cell in row.strip().strip("|").split("|")]
        for col in state_columns:
            if col < len(cells):
                states.update(STATE_TOKEN_RE.findall(cells[col]))
        for cell in cells:
            states.update(SNAKE_TOKEN_RE.findall(cell))
    return states


def check_state_count(raw: str) -> list[SemFinding]:
    """D3: 文中“N 态”措辞与对应 STM-* 状态机表的状态数必须一致。"""
    lines = raw.splitlines()
    fm_end = _frontmatter_end(raw)
    in_fence = False
    offset = 0
    findings: list[SemFinding] = []
    for index, line in enumerate(lines):
        line_no = index + 1
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            offset += len(line) + 1
            continue
        line_start = offset
        offset += len(line) + 1
        if in_fence or line_start < fm_end:
            continue
        claims = list(STATE_CLAIM_RE.finditer(line))
        if not claims:
            continue
        stm_ids = STM_RE.findall(line)
        if not stm_ids:
            continue  # 未绑定具体 STM 的措辞不判定
        stm_id = stm_ids[0]
        block = _stm_block(lines, stm_id)
        if block is None:
            continue  # 找不到对应状态机章节 → 不报
        states = _stm_state_count(block)
        if not states:
            continue  # 章节内没有可统计的状态机表 → 不报
        for claim in claims:
            claimed = int(claim.group(1)) if claim.group(1).isdigit() else CN_NUM[claim.group(1)]
            if claimed != len(states):
                findings.append(SemFinding(
                    "BLOCK", "PRD-STATE-COUNT-MISMATCH",
                    f"文中称{claim.group(1)}{claim.group(2)}，但 {stm_id} 状态机表覆盖 {len(states)} 个状态"
                    f"（{'、'.join(sorted(states))}）。同步措辞或状态机表",
                    f"{stm_id}@line {line_no}",
                ))
    return findings


def _prose_lines(raw: str) -> list[tuple[int, str]]:
    """(line_no, line) pairs outside fenced code and YAML frontmatter."""
    lines = raw.splitlines()
    fm_end = _frontmatter_end(raw)
    result: list[tuple[int, str]] = []
    in_fence = False
    offset = 0
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            offset += len(line) + 1
            continue
        line_start = offset
        offset += len(line) + 1
        if in_fence or line_start < fm_end:
            continue
        result.append((index + 1, line))
    return result


def _is_example_line(line: str) -> bool:
    return any(marker in line for marker in EXAMPLE_MARKERS)


def _table_cells(line: str) -> list[str]:
    # Remove one pair of delimiters. Empty first/last values keep their columns.
    interior = line.strip().removeprefix("|").removesuffix("|")
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", interior)]


def _markdown_tables(raw: str) -> list[tuple[str, list[str], list[tuple[int, list[str]]]]]:
    """Return bounded Markdown tables outside frontmatter/fences.

    Each item is ``(nearest_heading, header_cells, [(line_no, cells), ...])``.
    The parser intentionally ignores free prose and only reads explicit tables.
    """
    lines = raw.splitlines()
    visible = {line_no for line_no, _line in _prose_lines(raw)}
    headings = _headings(lines)
    tables: list[tuple[str, list[str], list[tuple[int, list[str]]]]] = []
    index = 0
    h = 0
    nearest_heading = ""
    while index + 1 < len(lines):
        line_no = index + 1
        if (
            line_no not in visible
            or not lines[index].lstrip().startswith("|")
            or not TABLE_SEPARATOR_RE.match(lines[index + 1])
        ):
            index += 1
            continue
        header = _table_cells(lines[index])
        while h < len(headings) and headings[h][2] < index:
            nearest_heading = headings[h][1]
            h += 1
        rows: list[tuple[int, list[str]]] = []
        cursor = index + 2
        while cursor < len(lines) and cursor + 1 in visible and lines[cursor].lstrip().startswith("|"):
            if not TABLE_SEPARATOR_RE.match(lines[cursor]):
                rows.append((cursor + 1, _table_cells(lines[cursor])))
            cursor += 1
        tables.append((nearest_heading, header, rows))
        index = cursor
    return tables


def _normalized_topic(value: str) -> str:
    return re.sub(r"[\s`*_：:；;，,。.!！?？/\\（）()\[\]{}]+", "", value).casefold()


def _confirmed_status(value: str) -> bool:
    if re.search(r"未确认|待确认|未批准|待批准|未关闭|未决定|\b(?:unconfirmed|unresolved|notconfirmed|notclosed|pending|proposed|unapproved|notapproved)\b", value, re.I):
        return False
    return bool(re.search(r"已确认|已批准|已关闭|已决定|已决策|\b(?:confirmed|approved|closed|resolved|decided)\b", value, re.I))


@dataclass(frozen=True)
class _Decision:
    ident: str
    line: int
    topic: str
    confirmed: bool
    scope: dict[str, str]
    answer: str
    source: str

    @property
    def ref(self) -> str:
        return f"{self.ident}@line {self.line}"


def _decision_rows(tables) -> list[_Decision]:
    """Resolve fields by their role once. Research evidence and owner are not a ruling."""
    records = []
    dimensions = {
        "scope": ("适用范围", "范围", "scope", "市场", "market", "租户", "tenant"),
        "object": ("业务对象", "对象", "object", "subject"),
        "version": ("适用版本", "版本", "version", "baseline"),
        "period": ("生效时间", "适用时间", "effective", "period"),
    }
    for title, header, rows in tables:
        owner = _identity_column(title, header)
        if owner is None:
            continue
        fields = [_column_name(cell) for cell in header]
        status = next((i for i, name in enumerate(fields) if name.endswith(("状态", "status"))), None)
        if status is None:
            status = next((i for i, name in enumerate(fields) if name in {"结论", "decision", "决议"}), None)
        if status is None:
            continue
        topic = next((i for i, name in enumerate(fields) if re.search(r"问题|冲突|主题|topic|question", name)), None)
        answer = next((i for i, name in enumerate(fields) if i != status and name in {
            "决定", "结论", "结论内容", "决议", "裁定", "answer", "decision", "outcome"}), None)
        sources = [i for i, name in enumerate(fields)
                   if re.search(r"证据|来源|依据|凭据|回答|evidence|source|^(?:src|evd)id$", name)
                   and not re.search(r"调研|背景|research", name)]
        columns = {i: key for key, names in dimensions.items() for i, name in enumerate(fields) if name in names}
        for line_no, cells in rows:
            def cell(i: int | None) -> str:
                return cells[i].strip(" `*") if i is not None and i < len(cells) else ""
            ident = cell(owner).upper()
            if not ident.startswith(("DEC-", "UNK-")) or not ID_RE.fullmatch(ident):
                continue
            state = _normalized_topic(cell(status))
            confirmed = ident.startswith("DEC-") and _confirmed_status(state)
            if not confirmed and not (ident.startswith("UNK-") and re.search(
                    "未关闭|开放|阻断|待确认|open|blocked|unresolved|pending", state)):
                continue
            scope = {key: cells[i].strip(" `").casefold() for i, key in columns.items() if i < len(cells)
                     and cells[i].strip(" `").casefold() not in {"", "-", "待定", "unknown"}}
            records.append(_Decision(ident, line_no, cell(topic), confirmed, scope, cell(answer),
                                     "；".join(cell(i) for i in sources if cell(i))))
    return records


def _claim_text(value: str) -> str:
    """Compare literal wording, preserving decimal points, signs, codes and units."""
    return value.strip(" `").rstrip("。.")


def _incompatible(a: str, b: str) -> bool:
    """Only explicit opposite operators can prove a contradiction."""
    if {a.casefold(), b.casefold()} in ({"是", "否"}, {"允许", "禁止"}, {"yes", "no"}, {"true", "false"}):
        return True
    for x, y in ((a, b), (b, a)):
        if x.startswith("允许") and y in {"不" + x, "禁止" + x[2:]}:
            return True
        if re.fullmatch("仅[一-龥]{1,20}", x) and re.fullmatch("(?:每个人|所有人|任何人)都?可(?:以)?", y):
            return True
    return False


def _conflicts(records: list[_Decision]) -> list[SemFinding]:
    findings = []
    groups: dict[str, dict[tuple, _Decision]] = {}
    for current in records:
        topic = _normalized_topic(current.topic)
        if not topic:
            continue
        # Similar question wording suggests a review, not proof of equivalence.
        key = re.sub(r"^(?:谁有|谁能|是否)", "", topic)
        prior = groups.setdefault(key, {})
        # A duplicate formulation is one comparison point. Repeated IDs are
        # diagnosed separately below, regardless of their wording.
        fingerprint = topic, current.confirmed, tuple(sorted(current.scope.items())), _claim_text(current.answer)
        if fingerprint in prior:
            continue
        for previous in prior.values():
            if not (current.confirmed or previous.confirmed):
                continue
            a, b = previous.scope, current.scope
            broad = {"全部", "所有", "通用", "全国", "all", "global", "*"}
            if any(a[k] != b[k] and not {a[k], b[k]} & broad for k in a.keys() & b.keys()):
                continue
            ref = f"{previous.ref} vs {current.ref}"
            uncertain = a != b or topic != _normalized_topic(previous.topic)
            if previous.confirmed and current.confirmed:
                one, two = _claim_text(previous.answer), _claim_text(current.answer)
                if not one or not two or one == two:
                    continue
                uncertain |= not _incompatible(one, two)
                code = "PRD-CONFIRMED-DECISION-CONFLICT"
                why = "同一问题在相同范围有相互排斥的已确认结论。核对原决定、适用对象与生效期，不按行序覆盖"
            else:
                code = "PRD-CONFIRMED-OPEN-UNKNOWN-CONFLICT"
                why = "同一适用范围的问题同时为已确认和未关闭。核对现行依据和未决分支"
            findings.append(SemFinding(
                "GAP" if uncertain else "BLOCK",
                "PRD-DECISION-SCOPE-UNRESOLVED" if uncertain else code,
                "两行的主题、适用范围或结论需对照原件确认是否相冲，不能自动合并或覆盖" if uncertain else why,
                ref,
            ))
        prior[fingerprint] = current
    return findings


def check_body_decision_conflicts(raw: str) -> list[SemFinding]:
    return _conflicts(_decision_rows(_markdown_tables(raw)))


def _duplicates(tables) -> list[SemFinding]:
    findings = []
    definitions = {}
    for heading, header, rows in tables:
        owner = _identity_column(heading, header)
        if owner is None:
            continue
        fields = [_column_name(c) for c in header]
        for line_no, cells in rows:
            if owner >= len(cells):
                continue
            item_id = cells[owner].upper().strip(" `*")
            if ID_RE.fullmatch(item_id):
                for key in _definition_keys(item_id, fields, cells):
                    definitions.setdefault((item_id, key), []).append(line_no)
    reported = set()
    for (item_id, key), lines in sorted(definitions.items()):
        duplicate = (item_id, tuple(lines))
        if len(lines) > 1 and duplicate not in reported:
            reported.add(duplicate)
            findings.append(SemFinding(
                "BLOCK", "PRD-DUPLICATE-STABLE-ID-DEFINITION",
                f"稳定 ID {item_id} 有多处同类定义。核对所列行的对象和范围，保留一处主定义，其他位置引用它",
                f"{item_id}@lines {','.join(str(item) for item in lines)}",
            ))
    return findings


def check_duplicate_stable_id_definitions(raw: str) -> list[SemFinding]:
    return _duplicates(_markdown_tables(raw))


_CITATION = re.compile(r"\[([^\]\n]{1,200})\]\(([^()\n]{1,500})\)")
_ARTICLE = re.compile(r"^\s*(?:第\s*)?([0-9]{1,5})\s*(?:条|[\.、)])\s*(.+)$")
_INFERRED = re.compile(r"模型(?:推断|建议)|AI\s*(?:inference|suggestion)|竞品做法|原型观察|assumption", re.I)
_WITHHELD = re.compile(r"(?:未|待|未曾|未经.{0,12})(?:批准|确认|签字|签署)|否决|驳回|无记录|不详|"
                       r"禁止采纳|不批准|不予(?:批准|采纳)|不同意|not\s+(?:approved|confirmed)|\b(?:denied|rejected)\b", re.I)
_SIGNED = re.compile(r"\S(?:签字|签署|签批|批复|批准|确认|决定)|(?:approved|confirmed|signed)\s+by\s+\S+|"
                     r"(?:customer|owner|user)\s+(?:approved|confirmed|decided)", re.I)


def _articles(document: Path, name: str) -> dict[str, str] | None:
    """Index an explicitly cited sibling, not a path supplied by a link outside the folder."""
    if name.startswith("./"):
        name = name[2:]
    if not re.fullmatch(r"[\w\-()（）][\w .\-()（）]{0,180}\.(?:md|txt)", name, re.I):
        return None
    try:
        if document.is_symlink():
            return None
        parent = document.resolve(strict=True).parent
        file = parent / name
        if (os.path.isreserved(name) if hasattr(os.path, "isreserved") else file.is_reserved()) or file.is_symlink():
            return None
        info = file.lstat()
        limit = 512 * 1024
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            return None
        if file.resolve(strict=True).parent != parent or document.samefile(file):
            return None
        with file.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit or not data.strip() or b"\0" in data:
            return None
        text = data.decode("utf-8-sig")
    except (OSError, ValueError, RuntimeError):
        return None
    articles: dict[str, str] = {}
    for _, line in _prose_lines(text):
        if match := _ARTICLE.fullmatch(line):
            articles[match[1]] = _claim_text(match[2]) if match[1] not in articles else ""
    return articles


def _authority(records: list[_Decision], document: Path | None, raw: str) -> list[SemFinding]:
    findings = []
    files: dict[str, dict[str, str] | None] = {}
    defined = None
    for row in records:
        if not row.confirmed:
            continue
        source = row.source
        words = _CITATION.sub("", source).strip(" 、，；,;。")
        clauses = [s.strip() for s in re.split(r"[。；;，,]", words) if s.strip()]
        negative = [s for s in clauses if _WITHHELD.search(s)]
        positive = any(_SIGNED.search(_INFERRED.sub("", s).strip()) for s in clauses if not _WITHHELD.search(s))
        reason = ""
        if not source or source.casefold() in {"-", "无", "待确认", "unknown", "n/a"}:
            reason = "没有列出决定依据"
        elif negative and (not positive or any(re.search("此主张|本项|本决定|该项|禁止采纳", s) for s in negative)):
            reason = "来源写明未获批准、被否决或无记录"
        elif _INFERRED.search(words) and not (
                positive and re.search(r"用户|客户|负责人|业务方|签字|签批|签署|approved\s+by|customer|owner", words, re.I)):
            reason = "只有推断、竞品或原型观察，缺少采纳依据"
        if reason:
            findings.append(SemFinding(
                "BLOCK", "PRD-CONFIRMED-DECISION-NO-AUTHORITY",
                f"{row.ident} 标为已确认却{reason}。核对对应决定的原话与适用范围，无授权则保留未决",
                row.ref,
            ))
            continue

        # A citation is a locator. A mismatch, unsafe target or unrecognised
        # structure is an explicit review gap, never a factual veto.
        links = _CITATION.findall(source)
        refs = [m[0] for m in ID_RE.finditer(words) if m[0].startswith(("SRC-", "EVD-"))]
        if refs and defined is None:
            defined = collect_defined_ids(raw)
        if refs and not positive and not links and not any(ref in defined for ref in refs):
            reason = "仅有本文件中无法定位的来源编号"
        elif negative and not all(re.search(r"仅为|仅限", text) for text in negative):
            reason = "同一来源有批准与未批准的说法，请分清所指对象"
        elif not (links or refs or positive or re.search(r"(?:会议|邮件|工单|合同|法规|制度).+", words)):
            reason = "来源不能静态定位到具体决定或签认"
        for label, name in links:
            if name not in files:
                files[name] = _articles(document, name) if document and len(files) < 16 else None
            articles = files[name]
            if articles is None:
                reason = "引用未读取。仅检查同目录、可读的 Markdown 或文本原件，其他来源需手工核对"
                break
            clause = re.search(r"第\s*([0-9]{1,5})\s*条", label)
            if not clause:
                reason = "原件可读，未能定位被引用条款"
                break
            passage = articles.get(clause[1])
            claim = _claim_text(row.answer or row.topic)
            if not passage or claim != passage:
                reason = f"无法唯一定位第{clause[1]}条或表述与原句不同，需核对是否支持本行决定"
                break
        if reason:
            findings.append(SemFinding(
                "GAP", "PRD-DECISION-SOURCE-UNVERIFIED",
                f"{row.ident} 的来源未核实。{reason}。保留原状态，不据此推断通过或否决",
                row.ref,
            ))
    return findings


def check_confirmed_decision_authority(raw: str, *, document: Path | None = None) -> list[SemFinding]:
    return _authority(_decision_rows(_markdown_tables(raw)), document, raw)


def check_acceptance_falsifiability(raw: str) -> list[SemFinding]:
    """Check recognized acceptance forms; this is not semantic or runtime proof."""
    findings: list[SemFinding] = []
    weak = re.compile(r"^(?:正常|功能正常|处理成功|显示正确|符合预期|可正常使用|pass|passed|ok|无|暂无|n/?a)$", re.I)
    for _heading, header, rows in _markdown_tables(raw):
        normalized = [re.sub(r"[`*_\s]", "", cell).casefold() for cell in header]
        id_col = next((i for i, cell in enumerate(normalized) if cell in {"acid", "验收id"}), None)
        if id_col is None:
            # Human-facing cases have no mandatory AC ID, per-row evidence or
            # separate negative column: rejection cases are ordinary case rows.
            human_aliases = {
                "case": {"用例", "验收场景", "case", "scenario"},
                "steps": {"前置", "前提", "前置数据与操作", "前提与操作", "precondition", "preconditionsandactions"},
                "visible": {"页面结果", "界面结果", "visibleresult", "pageresult"},
                "domain": {"业务结果", "领域结果", "businessresult", "domainresult"},
            }
            human_columns = {key: next((i for i, cell in enumerate(normalized) if cell in aliases), None)
                             for key, aliases in human_aliases.items()}
            if any(index is None for index in human_columns.values()):
                continue
            for line_no, cells in rows:
                failed = [key for key, index in human_columns.items()
                          if index >= len(cells) or not cells[index].strip()
                          or weak.fullmatch(re.sub(r"[`*_。.!！]", "", cells[index]).strip())]
                if failed:
                    label = cells[human_columns["case"]] if human_columns["case"] < len(cells) else "未命名用例"
                    findings.append(SemFinding("BLOCK", "PRD-AC-NOT-FALSIFIABLE",
                        f"验收场景 {label} 缺少可判定的前置/页面/业务结果：{', '.join(failed)}",
                        f"{label}@line {line_no}"))
            continue
        aliases = {
            "steps": ("步骤/输入", "步骤", "输入", "steps/input", "steps"),
            "visible": ("预期可见结果", "可见结果", "expectedvisible"),
            "domain": ("预期领域结果", "领域结果", "expecteddomain"),
            "negative": ("反例", "负向", "negativecase", "negative"),
            "evidence": ("证据", "evidence"),
        }
        columns: dict[str, int] = {}
        for key, names in aliases.items():
            index = next((i for i, cell in enumerate(normalized) if cell in {re.sub(r"\s", "", name).casefold() for name in names}), None)
            if index is not None:
                columns[key] = index
        if set(columns) != set(aliases):
            continue
        for line_no, cells in rows:
            if id_col >= len(cells):
                continue
            item_id = cells[id_col].strip("`* ").upper()
            if not item_id.startswith("AC-"):
                continue
            failures: list[str] = []
            for key, index in columns.items():
                value = cells[index].strip() if index < len(cells) else ""
                if not value or weak.fullmatch(re.sub(r"[`*_。.!！]", "", value).strip()):
                    failures.append(key)
            if failures:
                findings.append(SemFinding(
                    "BLOCK", "PRD-AC-NOT-FALSIFIABLE",
                    f"验收标准 {item_id} 缺少可执行、可证伪的双结果/反例/证据：{', '.join(failures)}",
                    f"{item_id}@line {line_no}",
                ))
    # Recommended inline scene form. Keep this conservative: only explicitly
    # titled acceptance scenes are inspected; other prose is not an empty test.
    lines = raw.splitlines()
    headings = _headings(lines)
    label = re.compile(r"^\s*(?:\d+[.、]\s*)?(?:\*\*)?(?:预期结果|Expected result)(?:\*\*)?\s*[:：]\s*(.*)", re.I)
    next_label = re.compile(r"^\s*(?:\d+[.、]\s*)?(?:\*\*)?(?:场景编号|前提|操作|预期结果|Scenario ID|Preconditions?|Action|Expected result)(?:\*\*)?\s*[:：]", re.I)
    for index, (level, title, start) in enumerate(headings):
        if level < 2 or not re.search(r"验收场景|Acceptance scenario", title, re.I):
            continue
        end = headings[index + 1][2] if index + 1 < len(headings) else len(lines)
        section = lines[start + 1:end]
        result = next(((offset, match[1]) for offset, line in enumerate(section)
                       if (match := label.match(line))), None)
        if result is None:
            continue
        offset, value = result
        if not value.strip():
            continuation = next((line for line in section[offset + 1:] if line.strip()), "")
            value = "" if next_label.match(continuation) else continuation
        if not value.strip() or weak.fullmatch(re.sub(r"[`*_。.!！]", "", value).strip()):
            findings.append(SemFinding("BLOCK", "PRD-AC-NOT-FALSIFIABLE",
                "验收场景的预期结果不能只写功能正常或符合预期；写可观察、可判定的结果。",
                f"{title}@line {start + offset + 2}"))
    return findings


def check_representation_gap(raw: str) -> list[SemFinding]:
    """D10: error/debug values in a field dictionary must state their carrier."""
    findings: list[SemFinding] = []
    risky_value = re.compile(r"错误原因|失败原因|请求编号|请求ID|requestId|同步游标|lastCursor|失败明细", re.I)
    carrier = re.compile(r"业务持久|持久字段|非持久|瞬时|接口响应|响应字段|审计|日志|计算投影|derived|transient|audit|log", re.I)
    for heading, header, rows in _markdown_tables(raw):
        normalized_header = " ".join(re.sub(r"[`*_]", "", cell) for cell in header)
        if not re.search(r"FLD\s*ID|字段", normalized_header, re.I):
            continue
        if not re.search(r"字段字典|field dictionary", heading + " " + normalized_header, re.I):
            continue
        for line_no, cells in rows:
            row = " | ".join(cells)
            item = ID_RE.search(row.upper())
            if item and item.group(0).startswith("FLD-") and risky_value.search(row) and not carrier.search(row):
                findings.append(SemFinding(
                    "BLOCK", "PRD-REPRESENTATION-GAP",
                    f"{item.group(0)} 展示错误/追踪值但未说明它是业务持久字段、瞬时响应、审计日志还是计算投影",
                    f"{item.group(0)}@line {line_no}",
                ))
    return findings


def check_guard_contradiction(raw: str) -> list[SemFinding]:
    """D4（弱信号，WARN）：同一动作的“仅 X/Y 可 Z”许可集与“∉/不可”拒绝集显式互斥。

    配对条件（宁严勿宽）：两侧集合均 ≥2 个状态词，且绑定同一 RULE/ACT ID，
    或许可侧动词出现在拒绝侧同一行。两侧集合求交为空说明守卫的显式拒绝域
    完全没有覆盖规则声明的“仅”许可域（真实案例：RULE-SELECT-001 仅 due/ready
    可勾选 vs ACT-UNIT-SELECT 守卫 state ∉ succeeded/not_due/running）。
    信号不明确（无动词、无 ID、单侧缺失）一律不报。
    """
    allows: list[tuple[frozenset[str], str, str, int]] = []  # (states, verb, bound_id, line_no)
    denies: list[tuple[frozenset[str], str, str, int, str]] = []  # (states, verb, bound_id, line_no, line)
    for line_no, line in _prose_lines(raw):
        if _is_example_line(line):
            continue
        bound = _GUARD_ID_RE.search(line)
        bound_id = bound.group(0) if bound else ""
        for match in _GUARD_ALLOW_RE.finditer(line):
            states = frozenset(STATE_TOKEN_RE.findall(match.group(1)))
            if len(states) >= 2:
                allows.append((states, match.group(2), bound_id, line_no))
        for match in _GUARD_DENY_SET_RE.finditer(line):
            states = frozenset(STATE_TOKEN_RE.findall(match.group(1)))
            if len(states) >= 2:
                denies.append((states, "", bound_id, line_no, line))
        for match in _GUARD_DENY_CN_RE.finditer(line):
            states = frozenset(STATE_TOKEN_RE.findall(match.group(1)))
            if len(states) >= 2:
                denies.append((states, match.group(2), bound_id, line_no, line))
    findings: list[SemFinding] = []
    seen: set[tuple[frozenset[str], frozenset[str]]] = set()
    for allow_states, allow_verb, allow_id, allow_line in allows:
        for deny_states, deny_verb, deny_id, deny_line, deny_text in denies:
            if deny_line == allow_line:
                continue
            paired = bool(allow_id and deny_id and allow_id == deny_id)
            paired = paired or bool(allow_verb and allow_verb in deny_text)
            paired = paired or bool(deny_verb and deny_verb and allow_verb == deny_verb)
            if not paired or allow_states & deny_states:
                continue
            key = (allow_states, deny_states)
            if key in seen:
                continue
            seen.add(key)
            findings.append(SemFinding(
                "WARN", "PRD-GUARD-CONTRADICTION",
                f"“仅 {'/'.join(sorted(allow_states))} 可{allow_verb}”（line {allow_line}）与"
                f"“∉/不可 {'/'.join(sorted(deny_states))}”（line {deny_line}）的显式状态集合互斥："
                f"守卫拒绝域未覆盖规则许可域，其余状态两处结论可能相反。对齐两处状态集合",
                f"line {allow_line} vs line {deny_line}",
            ))
    return findings


def _introduced_enum_count(lines: list[str], line_no: int) -> int | None:
    """claim 直接引出的结构化枚举项数：其后 4 行内开始的连续列表段或表格数据行数。

    中间跨标题、列表/表格不以 claim 开头引出（如 claim 自身在列表/表格中）时返回 None。
    """
    for lookahead in range(line_no, min(line_no + 4, len(lines))):
        candidate = lines[lookahead]
        if re.match(r"^#{1,6}\s", candidate):
            return None
        if _BULLET_RE.match(candidate):
            cursor = lookahead
            while cursor < len(lines) and _BULLET_RE.match(lines[cursor]):
                cursor += 1
            return cursor - lookahead
        if (
            candidate.lstrip().startswith("|")
            and lookahead + 1 < len(lines)
            and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[lookahead + 1])
        ):
            cursor = lookahead + 2
            while cursor < len(lines) and lines[cursor].lstrip().startswith("|"):
                cursor += 1
            return cursor - lookahead - 2
        if candidate.strip():
            return None  # 非空散文行隔断：枚举不是由该 claim 引出
    return None


def check_enum_cardinality(raw: str) -> list[SemFinding]:
    """D5 变体一（WARN）：“N 组/类/大项/宫格”基数表述与其直接引出的结构化枚举数不符。

    宁严勿宽：一行多个基数表述、claim 在表格行/列表项内、枚举不是由 claim 直接引出
    （其后 4 行内无列表段或表格）时一律不报。
    """
    lines = raw.splitlines()
    findings: list[SemFinding] = []
    for line_no, line in _prose_lines(raw):
        if line.lstrip().startswith("|") or _BULLET_RE.match(line) or _is_example_line(line):
            continue
        claims = list(CARDINALITY_CLAIM_RE.finditer(line))
        if len(claims) != 1:
            continue
        claim = claims[0]
        if re.match(r"^\s*#{1,6}\s*(?:附录|章节|Appendix)\s*$", line[:claim.start()], re.I):
            continue  # “附录 3 类目覆盖度” uses a section number, not a count.
        claimed = int(claim.group(1)) if claim.group(1).isdigit() else CN_NUM[claim.group(1)]
        if not 2 <= claimed <= 12:
            continue
        count = _introduced_enum_count(lines, line_no)
        if count is None or count < 2 or claimed == count:
            continue
        findings.append(SemFinding(
            "WARN", "PRD-ENUM-NOT-DEFINED",
            f"文中称“{claim.group(1)}{claim.group(2)}”，但其引出的枚举清单只有 {count} 项；"
            f"若基数已修订请同步枚举清单，若枚举清单才是最新则修订措辞",
            f"line {line_no}",
        ))
    return findings


def check_enum_value_coverage(raw: str) -> list[SemFinding]:
    """D5 变体二（WARN）：枚举字段的中文取值在枚举定义位之外再未出现。

    枚举定义位：`枚举：` 标记行，以及行内含“周期/状态/cycle/state”语义的 FLD 字典行
    中的纯中文斜杠链单元格（其余 FLD 链如来源/结果类型不判定）。
    ascii code 枚举（如 enterprise_data/person）按机器标识豁免——它们通常只在
    字典中定义一次。仅当同枚举存在“至少一个取值被引用、其余取值零引用”时报告
    （真实案例：周期枚举含“实时”，但状态机与规则从未定义其实时流转）。
    """
    prose = _prose_lines(raw)
    sites: list[tuple[int, list[str]]] = []  # (line_no, cjk tokens)
    site_lines: set[int] = set()
    for line_no, line in prose:
        tokens: list[str] = []
        marked = ENUM_SITE_RE.search(line)
        if marked:
            site_lines.add(line_no)
            tokens = [t for t in re.split(r"[/、,，]\s*", marked.group(1)) if CJK_TOKEN_RE.match(t.strip())]
        elif FLD_ROW_RE.match(line) and FLD_ENUM_ROW_HINT_RE.search(line):
            for cell in (cell.strip().strip("`") for cell in line.strip().strip("|").split("|")):
                if CJK_CHAIN_RE.match(cell):
                    site_lines.add(line_no)
                    tokens.extend(part.strip() for part in cell.split("/"))
        tokens = sorted(set(tokens))
        if len(tokens) >= 2:
            sites.append((line_no, tokens))
    if not sites:
        return []
    coverage_text = "\n".join(line for line_no, line in prose if line_no not in site_lines)
    findings: list[SemFinding] = []
    for line_no, tokens in sites:
        missing = [token for token in tokens if token not in coverage_text]
        if missing and len(missing) < len(tokens):
            findings.append(SemFinding(
                "WARN", "PRD-ENUM-NOT-DEFINED",
                f"枚举取值 {'、'.join(missing)} 在枚举定义位之外（含状态机与规则）再未出现，"
                f"其流转/处理语义未定义；同枚举其余取值（{'、'.join(t for t in tokens if t not in missing)}）均有引用",
                f"line {line_no}",
            ))
    return findings


_BEFORE_APPROVAL = r"(?:在此之前|(?:在|未)?确认(?:之)?前|in the meantime\b|before (?:approval|confirmation)\b|until then\b)"
_PENDING = re.compile(r"(.*?)(?:仍待确认|待确认|待复核|\b(?:pending (?:approval|confirmation)|awaiting approval))$", re.I)
_QUOTED_EXAMPLE = re.compile(
    r"(?:反例|示例|引用|摘录|example|quotation|quote)(?:为|如下)?\s*[:：]?\s*"
    r'(?:“[^”]*”|「[^」]*」|"[^"]*")'
)


def _executes_pending_topic(topic: str, directive: str) -> bool:
    """Accept an immediate anaphoric command or an execution verb with a matching object."""
    topic = re.split(r"[:：]", topic)[-1].strip()
    zh = re.fullmatch(r"(?:系统|实现)?(?:必须|须|应该|应|先)(?:先)?(?:按默认(?:值|规则)?|默认)?(.*)", directive)
    if zh:
        action = zh[1]
        if re.fullmatch(r"(?:执行|实施|应用)(?:该规则|该方案|该决定)?|按该(?:规则|方案)执行|采用默认值", action):
            return True
        target = re.fullmatch(r"(?:执行|实施|应用|发起|办理|采用)?(?:全额|部分)?(.+)", action)
        return bool(target and target[1] in (topic, re.sub(r"(?:金额|规则|方案|策略)$", "", topic)))

    en = re.fullmatch(r"(?:(?:the system|implementation) )?(?:must|shall|will) (.+)", directive)
    if not en:
        return False
    action = en[1].removesuffix(" by default")
    if re.fullmatch(r"(?:apply|execute|implement) (?:(?:the )?defaults?(?: value)?|it|this rule)", action):
        return True
    target = re.fullmatch(r"(?:apply defaults? to|apply|execute|implement|issue) (?:(?:the|a) )?(?:full |partial )?(.+)", action)
    topic = re.sub(r"^(?:the|a) | (?:is|remains)$", "", topic)
    return bool(target and target[1] in (topic, re.sub(r" (?:amount|rule|policy|decision)$", "", topic)))


def check_pending_execution(raw: str) -> list[SemFinding]:
    """Bounded check of adjacent clauses. Unknown object relationships require human review."""
    findings = []
    for n, line in _prose_lines(raw):
        if line.lstrip().startswith(">"):
            continue
        line = _QUOTED_EXAMPLE.sub("…", line.casefold())
        line = line.translate(str.maketrans("", "", '“”「」"'))
        # Leave a temporal lead-in and its optional comma attached to the command.
        line = re.sub(rf"({_BEFORE_APPROVAL})\s*[,，]\s*", r"\1 ", line)
        clauses = [part.strip() for part in re.split(r"[。.!?！？；;，,|]", line)]
        for pending, instruction in zip(clauses, clauses[1:]):
            claim = _PENDING.fullmatch(pending.lstrip("-* "))
            before = re.match(_BEFORE_APPROVAL, instruction)
            if not claim or not before:
                continue
            if re.search(r"(?:反例|示例|概念验证|example|concept.only)\s*[:：]|(?:不再|无需|并非|不是|\bnot|\bno longer)\s*$", claim[1]):
                continue
            if not _executes_pending_topic(claim[1].strip(), instruction[before.end():].strip()):
                continue
            findings.append(SemFinding('BLOCK','PRD-PENDING-EXECUTION',
                '同一处把业务选择标为待确认，又要求确认前执行。删除相互冲突的实施承诺；已有授权则引用授权并同步状态，未决只限制依赖分支。',f'line {n}'))
            break
    return findings


def run_semantic_checks(raw: str, *, document: Path | None = None) -> list[SemFinding]:
    """Run bounded semantic invariants wired into ``gate --profile prd``."""
    tables = _markdown_tables(raw)
    decisions = _decision_rows(tables)
    return [
        *check_pending_execution(raw),
        *check_dangling_refs(raw),
        *check_prefix_collision(raw),
        *check_state_count(raw),
        *check_guard_contradiction(raw),
        *check_enum_cardinality(raw),
        *check_enum_value_coverage(raw),
        *_conflicts(decisions),
        *_duplicates(tables),
        *_authority(decisions, document, raw),
        *check_acceptance_falsifiability(raw),
        *check_representation_gap(raw),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="PRD 语义一致性静态检查（悬空引用/前缀碰撞/态数不符）")
    parser.add_argument("document", type=Path)
    args = parser.parse_args()
    if not args.document.is_file():
        print(f"BLOCK: GATE-NOT-FILE: 输入 PRD 不存在: {args.document}")
        return 1
    findings = run_semantic_checks(args.document.read_text(encoding="utf-8"), document=args.document)
    for item in findings:
        ref = f" [{item.ref}]" if item.ref else ""
        print(f"{item.severity}: {item.code}: {item.message}{ref}")
    if any(item.severity == "BLOCK" for item in findings):
        return 1
    if not findings:
        print("PASS: 本次静态检查未发现已覆盖类型的问题；业务正确性与实际执行仍需核对")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
