#!/usr/bin/env python3
"""Extract a first-pass interaction ledger from a local HTML prototype.

This helper is intentionally conservative. It reads static HTML/JS and reports
views, data-actions, handler registries, testids, fields, metrics, acceptance
anchors, modal-like nodes, and statically unreachable surfaces. Dynamic behavior
still requires browser verification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from bisect import bisect_right
from functools import cached_property
from html.parser import HTMLParser
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

JS_IDENTIFIER = re.compile(r"[\w$]+")
JS_SOURCE_TOKEN = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*[\s\S]*?\*/''')


class PrototypeMarkup(HTMLParser):
    """Only executable script blocks and actual document nodes belong to this page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.testids = []
        self.main_views = []
        self.inert_depth = 0
        self.scripts = []
        self.script_type = ""
        self.links = set()
        self.has_controls = False
        self.interactive_tags = set()

    def handle_starttag(self, tag, attrs):
        if tag == "template":
            self.inert_depth += 1
        if self.inert_depth:
            return
        props = dict(attrs)
        if (tag in {"button", "input", "form", "select", "textarea", "iframe", "object", "embed",
                    "details", "summary"}
                or tag in {"audio", "video"} and "controls" in props
                or tag == "script" and ("src" in props or (props.get("type") or "").strip().lower()
                                         not in {"application/json", "application/ld+json"})
                or "contenteditable" in props and (props["contenteditable"] or "").strip().lower() != "false"
                or tag == "meta" and (props.get("http-equiv") or "").strip().lower() == "refresh"
                or tag in {"a", "area"} and ("download" in props or "href" in props)
                or (props.get("role") or "").casefold() in {"button", "tab", "switch", "link", "menuitem", "checkbox"}
                or any(k.startswith("on") or k in {"data-action", "data-bind"} for k in props)):
            self.interactive_tags.add(tag)
        if tag == "main" and (props.get("data-view") or "").strip():
            self.main_views.append(props["data-view"].strip())
        if props.get("data-testid"):
            self.testids.append(props["data-testid"])
        if tag == "a" and props.get("href"):
            target = re.split(r"[?#]", props["href"].strip(), 1)[0]
            if target.lower().endswith((".html", ".htm")) and not re.match(r"^(?:[\w+.-]+:|//)", target):
                self.links.add(target)
        if tag in {"button", "input", "form", "select", "textarea", "iframe"} or any(
            name.startswith("on") or name in {"data-action", "data-field", "data-bind", "data-metric", "contenteditable"}
            for name in props
        ):
            self.has_controls = True
        if tag == "script":
            kind = (props.get("type") or "text/javascript").lower().strip()
            if kind in {"text/javascript", "application/javascript", "module"}:
                if "src" in props:
                    self.scripts.append((props["src"] or "", "", kind, self.getpos()[0]))
                else:
                    self.script_type = kind

    def handle_data(self, data):
        if self.script_type:
            self.scripts.append((None, data, self.script_type, self.getpos()[0]))

    def handle_startendtag(self, tag, attrs):
        if tag != "template":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "script":
            self.script_type = ""
        if tag == "template" and self.inert_depth:
            self.inert_depth -= 1


def unique(items):
    seen = set()
    out = []
    for item in items:
        key = json.dumps(item, ensure_ascii=False, sort_keys=True) if isinstance(item, dict) else item
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def attr_values(html: str, attr: str):
    inventory = attribute_inventory(html, attr)
    return inventory["template_values"] + [item["value"] for item in inventory["dynamic_candidates"]]


def _without_non_executable_content(html: str) -> str:
    def blank(text):
        return re.sub(r"[^\n]+", lambda run: " " * len(run[0]), text)

    html = re.sub(r"<!--.*?-->|<script\b[^>]*\btype\s*=\s*['\"]application/(?:ld\+)?json['\"][^>]*>.*?</script\s*>",
                  lambda m: blank(m[0]), html, flags=re.I | re.S)
    return re.sub(r"(<script\b[^>]*>)(.*?)(</script\s*>)",
                  lambda m: m[1] + JS_SOURCE_TOKEN.sub(lambda t: blank(t[0]) if t[0].startswith(("//", "/*")) else t[0], m[2]) + m[3],
                  html, flags=re.I | re.S)


def dynamic_attribute_fragments(html: str, attr: str) -> list[str]:
    """Only recognize a quoted JS concatenation, never excuse a malformed static ID."""
    scripts = list(re.finditer(r"<script\b[^>]*>(.*?)</script\s*>", _without_non_executable_content(html), re.I | re.S))
    outside = re.sub(r"<script\b[^>]*>.*?</script\s*>", "", html, flags=re.I | re.S)
    static = {row[attr] for row in extract_attrs(outside, [attr]) if attr in row}
    pattern = re.compile(r"\b" + re.escape(attr) + r"\s*=\s*[\"']([A-Za-z0-9_-]+)[\"']\s*\+", re.I)
    return sorted({m[1] for script in scripts for m in pattern.finditer(script[1]) if m[1] not in static})


def attribute_inventory(html: str, attr: str) -> dict:
    """Inventory templates and unresolved JS declarations without claiming DOM evidence."""
    template_values = [row[attr] for row in extract_attrs(html, [attr]) if attr in row]
    candidates = []
    if attr not in {"data-action", "data-testid", "data-metric", "data-field", "data-bind", "data-state", "data-ac"}:
        return {"template_values": template_values, "dynamic_candidates": candidates}
    source = _without_non_executable_content(html)
    tokens = JS_SOURCE_TOKEN
    seen = set(template_values)

    def add(value, offset, origin):
        if value in seen or not re.fullmatch(r"[\w.:-]+", value):
            return
        seen.add(value)
        candidates.append({"value": value, "line": html.count("\n", 0, offset) + 1,
                           "origin": origin, "status": "candidate", "dom_verified": False})

    for script in re.finditer(r"<script\b[^>]*>(.*?)</script\s*>", source, re.I | re.S):
        code = script[1]
        # Keep string contents; discard JS comments. This does not execute JS.
        clean = tokens.sub(lambda m: " " * len(m[0]) if m[0].startswith(("//", "/*")) else m[0], code)
        for token in tokens.finditer(clean):
            if token[0][0] not in "\"'`":
                continue
            literal = re.sub(r'''\\(["'\\])''', r"\1", token[0][1:-1])
            for match in re.finditer(rf'''(?<![\w:-]){re.escape(attr)}\s*=\s*(["'])([^"']+)\1''', literal, re.I):
                add(match[2], script.start(1) + token.start(), "script_attribute_literal")
        if attr == "data-action":
            for match in re.finditer(r'''\b(?:act|button)\s*\(\s*['"]((?:ACT|UIACT)-[A-Z0-9-]+)['"]''', clean, re.I):
                add(match[1], script.start(1) + match.start(), "render_call_literal")
        if attr == "data-testid":
            for match in re.finditer(r'''\btestid\s*:\s*['"]((?:page|modal|drawer|region)-[\w-]+)['"]''', clean, re.I):
                add(match[1], script.start(1) + match.start(), "render_option_literal")
    return {"template_values": template_values, "dynamic_candidates": candidates}


def extract_attrs(html: str, attrs):
    html = _without_non_executable_content(html)
    tag_pattern = re.compile(r"<([a-zA-Z][\w:-]*)([^>]*)>", re.S)
    rows = []
    for tag, raw_attrs in tag_pattern.findall(html):
        row = {"tag": tag.lower()}
        matched = False
        for attr in attrs:
            if attr == "hidden":
                m = re.search(r"(?:^|\s)hidden(?:\s|=|$)", raw_attrs, re.I)
                if m:
                    row[attr] = True
                    matched = True
                continue
            m = re.search(rf"""(?<![\w:-]){re.escape(attr)}\s*=\s*["']([^"']+)["']""", raw_attrs, re.I)
            if m:
                row[attr] = m.group(1)
                matched = True
        if matched:
            rows.append(row)
    return rows


def extract_handler_actions(source: str, *, scan: ScriptScan | None = None) -> list[str]:
    """Return stable action IDs declared by common static dispatch patterns."""
    scan = scan or ScriptScan(source)
    patterns = (
        r"\bcase\s*[\"']((?:ACT|UIACT)-[A-Z0-9-]+)[\"']",
        r"\.set\s*\(\s*[\"']((?:ACT|UIACT)-[A-Z0-9-]+)[\"']",
        r"(?:action|actionId)\s*={2,3}\s*[\"']((?:ACT|UIACT)-[A-Z0-9-]+)[\"']",
        r"\[\s*[\"']((?:ACT|UIACT)-[A-Z0-9-]+)[\"']\s*\]\s*=",
    )
    found: set[str] = set()
    # Follow a local action-read binding instead of prescribing a variable name.
    aliases = {
        m[1].casefold() for m in re.finditer(
            r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*[\w.$]+\s*(?:\.dataset\.action|\.getAttribute\(\s*['\"]data-action['\"]\s*\))",
            source,
        ) if not scan.masked[m.start()].isspace()
    }
    if aliases:
        comparison = r"""\b([A-Za-z_$][\w$]*)\s*={2,3}\s*['"]((?:ACT|UIACT)-[A-Z0-9-]+)['"]"""
        found.update(m[2].upper() for m in re.finditer(comparison, source, re.I)
                     if m[1].casefold() in aliases and not scan.masked[m.start()].isspace())
    for pattern in patterns:
        found.update(m[1].upper() for m in re.finditer(pattern, source, re.I)
                     if not scan.masked[m.start()].isspace())
    # Match each key to the object that contains it. A nested metadata object,
    # comment or quoted example must never stand in for a registered handler.
    registries = {
        m.end() for m in re.finditer(r"(?<![\w$])([\w$]+)\s*=\s*\{", scan.masked)
        if re.search(r"action|handler|registry|dispatch", m[1], re.I)
    }
    if registries:
        found.update(key for key, pos in scan.action_keys if scan.lexical.at(pos)[0] in registries)
    return sorted(found)


def _mask_javascript_literals(source: str) -> str:
    """Mask strings/comments/regexes, preserving offsets and executable braces."""
    masked = list(source)
    index = 0
    regex_allowed = True
    # A template is opaque to these bounded checks. Track each interpolation's
    # brace depth so an inner backtick cannot expose markup or hide later code.
    interpolations: list[int] = []
    template_start = 0
    while index < len(source):
        char = source[index]
        if char == "`" or (char == "}" and interpolations and not interpolations[-1]):
            if char == "}":
                interpolations.pop()
            elif not interpolations:
                template_start = index
            index += 1
            while index < len(source):
                if source[index] == "\\":
                    index = min(index + 2, len(source))
                elif source.startswith("${", index):
                    interpolations.append(0)
                    index += 2
                    regex_allowed = True
                    break
                elif source[index] == "`":
                    index += 1
                    regex_allowed = False
                    break
                else:
                    index += 1
            if not interpolations:
                for pos in range(template_start, index):
                    if source[pos] not in "\r\n":
                        masked[pos] = " "
            continue
        if interpolations and char in "{}":
            interpolations[-1] += 1 if char == "{" else -1
        if char in {"'", '"'}:
            quote = char
            masked[index] = " "
            index += 1
            while index < len(source):
                current = source[index]
                if current == "\\":
                    masked[index] = " "
                    if index + 1 < len(source):
                        masked[index + 1] = " "
                    index += 2
                    continue
                if current == quote:
                    masked[index] = " "
                    index += 1
                    break
                if current not in "\r\n":
                    masked[index] = " "
                index += 1
            regex_allowed = False
            continue
        if source.startswith("//", index):
            masked[index:index + 2] = [" ", " "]
            index += 2
            while index < len(source) and source[index] not in "\r\n":
                masked[index] = " "
                index += 1
            continue
        if source.startswith("/*", index):
            masked[index:index + 2] = [" ", " "]
            index += 2
            while index < len(source):
                if source.startswith("*/", index):
                    masked[index:index + 2] = [" ", " "]
                    index += 2
                    break
                if source[index] not in "\r\n":
                    masked[index] = " "
                index += 1
            continue
        if char == "/" and regex_allowed:
            # A regex can contain quotes, comment-like text and braces. Treating
            # those as JS strings/comments hides real bindings after /["']/g.
            start = index
            index += 1
            in_class = False
            while index < len(source):
                current = source[index]
                if current == "\\":
                    index += 2
                    continue
                if current == "[":
                    in_class = True
                elif current == "]":
                    in_class = False
                elif current == "/" and not in_class:
                    index += 1
                    while index < len(source) and source[index].isalpha():
                        index += 1
                    break
                if current in "\r\n":
                    break  # Invalid regex syntax is handled by Node, not guessed.
                index += 1
            for position in range(start, min(index, len(source))):
                if source[position] not in "\r\n":
                    masked[position] = " "
            regex_allowed = False
            continue
        if char.isalpha() or char in "_$":
            token = JS_IDENTIFIER.match(source, index)
            if token:
                regex_allowed = token[0] in {"return", "throw", "case", "delete", "void", "typeof", "instanceof", "in", "of", "yield", "await", "new"}
                index = token.end()
                continue
        if source[index:index + 2] in {"++", "--"}:
            index += 2
            continue
        if not char.isspace():
            regex_allowed = char in "=(:,[!&|?{;~+-*%^<>/"
        index += 1
    if interpolations:  # Unclosed template: retain offsets, never expose its tail.
        for pos in range(template_start, len(source)):
            if source[pos] not in "\r\n":
                masked[pos] = " "
    return "".join(masked)


def _javascript_brace_pairs(masked: str) -> dict[int, int]:
    """Return balanced JavaScript brace pairs for conservative scope checks."""
    stack: list[int] = []
    brace_pairs: dict[int, int] = {}
    for index, char in enumerate(masked):
        if char == "{":
            stack.append(index)
        elif char == "}" and stack:
            brace_pairs[stack.pop()] = index
    return brace_pairs


def _javascript_function_scopes(masked: str, brace_pairs: dict[int, int]) -> list[tuple[int, int]]:
    """Return conservative function/method/brace-arrow body spans."""
    openings: set[int] = set()
    patterns = (
        re.compile(r"\bfunction\b(?:\s+[A-Za-z_$][\w$]*)?\s*\([^(){}]*\)\s*\{", re.I),
        re.compile(r"(?:\([^(){};]*\)|\b[A-Za-z_$][\w$]*)\s*=>\s*\{", re.I),
    )
    for pattern in patterns:
        for match in pattern.finditer(masked):
            opening = masked.rfind("{", match.start(), match.end())
            if opening >= 0:
                openings.add(opening)

    # Cover class/object shorthand methods without treating control blocks as
    # functions.  Duplicate openings from ordinary function declarations are
    # harmless because this collection is a set.
    method_pattern = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\([^(){}]*\)\s*\{", re.I)
    control_words = {"if", "for", "while", "switch", "catch", "with", "function"}
    for match in method_pattern.finditer(masked):
        if match.group(1).casefold() in control_words:
            continue
        opening = masked.rfind("{", match.start(), match.end())
        if opening >= 0:
            openings.add(opening)

    return sorted(
        (opening + 1, brace_pairs[opening])
        for opening in openings
        if opening in brace_pairs
    )


class _ScopeIndex:
    """Look up the innermost balanced span without rescanning sibling blocks."""

    def __init__(self, length, spans):
        top = (0, length)
        stack = [top]
        self.positions = [-1]
        self.scopes = [top]
        for start, end in sorted(spans):
            while len(stack) > 1 and stack[-1][1] <= start:
                self.positions.append(stack.pop()[1])
                self.scopes.append(stack[-1])
            stack.append((start, end))
            self.positions.append(start)
            self.scopes.append(stack[-1])
        while len(stack) > 1:
            self.positions.append(stack.pop()[1])
            self.scopes.append(stack[-1])

    def at(self, position: int) -> tuple[int, int]:
        return self.scopes[bisect_right(self.positions, position) - 1]


class ScriptScan:
    """Per-script lexical facts. Nothing survives the caller's current check."""

    def __init__(self, source: str):
        self.source = source

    @cached_property
    def masked(self):
        return _mask_javascript_literals(self.source)

    @cached_property
    def braces(self):
        return _javascript_brace_pairs(self.masked)

    @cached_property
    def functions(self):
        return _ScopeIndex(len(self.source), _javascript_function_scopes(self.masked, self.braces))

    @cached_property
    def lexical(self):
        return _ScopeIndex(len(self.source), ((i + 1, j) for i, j in self.braces.items()))

    @cached_property
    def action_keys(self):
        return [
            (m[1].upper(), m.end() - 1)
            for m in re.finditer(r"""["']((?:ACT|UIACT)-[A-Z0-9-]+)["']\s*:""", self.source, re.I)
            if self.masked[m.end() - 1] == ":"
        ]

    @cached_property
    def catches(self):
        catches = {}
        for match in re.finditer(r"\bcatch\s*\(([^(){}]*)\)\s*\{", self.masked, re.I):
            opening = match.end() - 1
            for name in JS_IDENTIFIER.findall(match[1]):
                catches.setdefault(name, []).append((opening, self.braces.get(opening, -1)))
        return catches

    @cached_property
    def for_headers(self):
        # Only a declaration can be exempted. Check its own header, never a
        # for-loop body or the entire file for each assignment.
        starts = {m.end() - 1 for m in re.finditer(r"\bfor\s*\(", self.masked, re.I)}
        spans = []
        if starts:
            stack = []
            for marker in re.finditer(r"[()]", self.masked):
                if marker[0] == "(":
                    stack.append(marker.start())
                elif stack:
                    start = stack.pop()
                    if start in starts:
                        spans.append((start + 1, marker.start()))
        return _ScopeIndex(len(self.source), spans)


def _has_unbraced_arrow_parameter_shadow(
    masked: str, target: str, start: int, offset: int,
) -> bool:
    """Conservatively catch expression-arrow parameters that shadow target."""
    arrow = re.compile(
        r"(?P<params>\([^(){};]*\)|(?<![\w$])[A-Za-z_$][\w$]*)\s*=>\s*(?!\{)",
        re.I,
    )
    for match in arrow.finditer(masked, start, offset):
        identifiers = JS_IDENTIFIER.findall(match.group("params"))
        if target not in identifiers:
            continue
        # Without a complete JS parser, only accept that the expression still
        # contains the action when no explicit statement terminator intervenes.
        # False uncertainty remains unsafe, which is the intended narrow policy.
        if masked.find(";", match.end(), offset) == -1:
            return True
    return False


def _is_fresh_dynamic_element(scan: ScriptScan, target: str, offset: int) -> bool:
    """Return whether the latest same-scope write creates ``target`` as a node.

    The exemption stays deliberately narrow: the creation and data-action
    assignment must share one statically visible function/top-level scope, and
    no later same-scope declaration or reassignment may replace the node.  This
    prevents a createElement in one function from proving a same-named parameter
    or local in another function safe.
    """
    current_scope = scan.functions.at(offset)
    window_start = max(current_scope[0], offset - 4000)
    if (
        _has_unbraced_arrow_parameter_shadow(scan.masked, target, window_start, offset)
        or any(lo < offset < hi for lo, hi in scan.catches.get(target, ()))
    ):
        return False
    # Preserve offsets while blanking comments and literals. Regex-based write
    # discovery must never treat examples or prose as executable reassignment.
    prefix = scan.masked[window_start:offset]
    target_pattern = re.escape(target)
    events: list[tuple[int, str | None]] = []

    assignments = re.compile(
        rf"(?<![\w$.])(?:(?P<kind>const|let|var)\s+)?{target_pattern}(?![\w$])\s*="
        rf"(?!=|>)\s*([^;\r\n]+)",
    )
    for match in assignments.finditer(prefix):
        absolute = window_start + match.start()
        if scan.functions.at(absolute) != current_scope:
            continue
        kind = (match.group("kind") or "").casefold()
        declaration_scope = scan.lexical.at(absolute)
        # let/const are visible only while their declaring block contains the
        # action write. Plain assignments are kept equally narrow; var remains
        # function-scoped. This rejects borrowing a node from a finished block.
        if kind in {"const", "let"} and scan.for_headers.at(absolute)[0] > 0:
            continue
        if kind != "var" and not (declaration_scope[0] <= offset < declaration_scope[1]):
            continue
        events.append((absolute, match.group(2).strip()))

    # A later declaration without an initializer shadows/replaces an earlier
    # provable creation.  Treat it as an unsafe write instead of borrowing the
    # previous createElement assignment.
    declarations = re.compile(
        rf"\b(?P<kind>const|let|var)\s+{target_pattern}(?![\w$])(?!\s*=(?!=|>))",
    )
    for match in declarations.finditer(prefix):
        absolute = window_start + match.start()
        if scan.functions.at(absolute) != current_scope:
            continue
        kind = match.group("kind").casefold()
        declaration_scope = scan.lexical.at(absolute)
        if kind != "var" and not (declaration_scope[0] <= offset < declaration_scope[1]):
            continue
        events.append((absolute, None))

    # Compound/logical writes and explicit destructuring can replace the node
    # without using a plain ``target =`` form. Any later same-function match is
    # conservatively invalidating; property writes such as target.title remain
    # allowed because the receiver itself is unchanged.
    replacing_writes = (
        re.compile(
            rf"(?<![\w$.])(?:{target_pattern}\s*(?:&&=|\|\|=|\?\?=|\*\*=|<<=|>>>=|>>=|[+\-*/%&|^]=|\+\+|--)|"
            rf"(?:\+\+|--)\s*{target_pattern}\b)",
        ),
        re.compile(rf"\[[^\]\r\n]*\b{target_pattern}\b[^\]\r\n]*\]\s*=(?!=|>)"),
        re.compile(rf"\{{[^{{}}\r\n]*\b{target_pattern}\b[^{{}}\r\n]*\}}\s*=(?!=|>)"),
        re.compile(rf"\bfor\s*\(\s*{target_pattern}\s+(?:of|in)\b", re.I),
    )
    for pattern in replacing_writes:
        for match in pattern.finditer(prefix):
            absolute = window_start + match.start()
            if scan.functions.at(absolute) == current_scope:
                events.append((absolute, None))

    if not events:
        return False
    _position, initializer = max(events, key=lambda item: item[0])
    return bool(
        initializer
        and re.match(r"document\s*\.\s*createElement(?:NS)?\s*\(", initializer, re.I)
    )


def inspect_runtime_action_assignments(source: str, *, scan: ScriptScan | None = None) -> tuple[list[str], list[str]]:
    """Split script-side data-action assignments into safe literals and risks.

    A literal stable action ID attached to a freshly-created element is a
    statically enumerable dynamic anchor.  A variable, concatenated value, or
    assignment to an existing/unknown node remains an unsafe runtime retrofit.
    The second return value contains compact source snippets for gate evidence.
    """
    scan = scan or ScriptScan(source)
    action_id = r"(?:ACT|UIACT)-[A-Z0-9-]+"
    literal = re.compile(rf"^\s*(['\"`])({action_id})\1\s*$", re.I)
    patterns = (
        re.compile(
            r"(?<![\w$.])(?P<target>(?:[^\W\d]|\$)[\w$]*)\s*\.\s*setAttribute\s*\(\s*"
            r"['\"]data-action['\"]\s*,\s*(?P<value>[^)\r\n]+?)\s*\)",
            re.I,
        ),
        re.compile(
            r"(?<![\w$.])(?P<target>(?:[^\W\d]|\$)[\w$]*)\s*\.\s*dataset\s*\.\s*action\s*="
            r"(?!=)\s*(?P<value>[^;\r\n}]+)",
            re.I,
        ),
    )
    safe: set[str] = set()
    unsafe: list[str] = []
    consumed: list[tuple[int, int]] = []
    for pattern in patterns:
        for match in pattern.finditer(source):
            if scan.masked[match.start()].isspace():
                continue  # Quoted examples and comments are not executable assignments.
            consumed.append(match.span())
            value_match = literal.fullmatch(match.group("value"))
            if value_match and _is_fresh_dynamic_element(scan, match.group("target"), match.start()):
                safe.add(value_match.group(2).upper())
            else:
                unsafe.append(re.sub(r"\s+", " ", match.group(0)).strip()[:160])

    # Preserve the old conservative behavior for complex receivers that the
    # simple-identifier parser cannot classify (for example query(...).dataset).
    generic = re.compile(
        r"(?:setAttribute\s*\(\s*['\"]data-action['\"]\s*,|"
        r"dataset\s*\.\s*action\s*=(?!=))",
        re.I,
    )
    spans = iter(sorted(consumed))
    pending = next(spans, None)
    end = 0
    for match in generic.finditer(source):
        while pending and pending[0] <= match.start():
            end = max(end, pending[1])
            pending = next(spans, None)
        if match.start() < end or scan.masked[match.start()].isspace():
            continue
        unsafe.append(re.sub(r"\s+", " ", source[match.start():match.start() + 160]).strip())
    return sorted(safe), unique(unsafe)


def extract_dynamic_anchor_actions(source: str, *, literal_assignments: list[str] | None = None) -> list[str]:
    """Return literal action IDs passed through statically visible UI factories."""
    split_name = r"(?:data-action|data-\s*[\"']\s*\+\s*[\"']action|[\"']data-[\"']\s*\+\s*[\"']action)"
    act_factory = re.search(
        rf"(?:\bfunction\s+act\s*\([^)]*\)\s*\{{|\b(?:const|let|var)\s+act\s*=)[\s\S]{{0,800}}?{split_name}",
        source,
        re.I,
    )
    if literal_assignments is None:
        literal_assignments, _ = inspect_runtime_action_assignments(source)
    found = set(literal_assignments)
    if not act_factory:
        return sorted(found)
    found.update({
        item.upper()
        for item in re.findall(r"\bact\s*\(\s*[\"']((?:ACT|UIACT)-[A-Z0-9-]+)[\"']", source, re.I)
    })
    if re.search(r"\bact\s*\(\s*options\.confirmAction", source, re.I):
        for fragment in re.findall(r"\bconfirmAction\s*:\s*([^,}\n]+)", source, re.I):
            found.update(item.upper() for item in re.findall(r"\b(?:ACT|UIACT)-[A-Z0-9-]+\b", fragment, re.I))
    add_factory = re.search(
        r"\b(?:const|let|var)\s+add\s*=\s*[\s\S]{0,600}?insertAdjacentHTML[\s\S]{0,300}?\bact\s*\(",
        source,
        re.I,
    )
    if add_factory:
        found.update(
            item.upper()
            for item in re.findall(
                r"\badd\s*\(\s*(?:'[^']*'|\"[^\"]*\")\s*,\s*[\"']((?:ACT|UIACT)-[A-Z0-9-]+)[\"']",
                source,
                re.I,
            )
        )
    return sorted(found)


class ScriptActions(NamedTuple):
    anchors: set[str]
    candidates: dict[str, dict]
    unsafe: list[str]
    handlers: set[str]
    dispatch_keys: set[str]


def script_action_inventory(sources) -> ScriptActions:
    """Separate enumerable bindings, unresolved keyed render choices and unsafe writes."""
    anchors, candidates, unsafe = set(), {}, []
    handlers, dispatch_keys = set(), set()
    keyed = re.compile(
        r"""(?<![\w:-])data-action\s*=\s*["']["']\s*(?P<plus>\+)\s*"""
        r"""\(?\s*\{(?P<map>[^{}]*)\}\s*\)?\s*\[[^\]\r\n]+\]\s*\+\s*["']["']""",
        re.I,
    )
    value = re.compile(r"""(?:^|,)\s*["']?[\w$-]+["']?\s*:\s*(['"])((?:ACT|UIACT)-[A-Z0-9-]+)\1\s*(?=,|$)""", re.I)
    for origin, line, script in sources:
        scan = ScriptScan(script)
        handlers.update(extract_handler_actions(script, scan=scan))
        dispatch_keys.update(key for key, _ in scan.action_keys)
        literals, risks = inspect_runtime_action_assignments(script, scan=scan)
        anchors.update(extract_dynamic_anchor_actions(script, literal_assignments=literals))
        unsafe.extend(risks)
        # Example: '<button data-action="' + ({open:'ACT-OPEN'})[key] + '">'
        # A registry or a quoted example alone cannot establish an entry.
        offset = 0
        for match in keyed.finditer(script):
            if scan.masked[match.start("plus")] != "+":
                continue
            line += script.count("\n", offset, match.start())
            offset = match.start()
            for item in value.finditer(match["map"]):
                action = item[2].upper()
                candidates.setdefault(action, {
                    "value": action, "origin": "script_action_map", "source": origin,
                    "line": line, "status": "candidate", "dom_verified": False,
                })
    return ScriptActions(anchors, candidates, unique(unsafe), handlers, dispatch_keys)


def reachability_inventory(rows: list[dict], source: str) -> list[dict]:
    """Flag explicitly hidden page/modal/drawer roots with no static route target."""
    target_values = {
        value.casefold()
        for row in rows
        for key in ("data-view", "data-target")
        if (value := row.get(key))
    }
    for pattern in (
        r"(?:showPage|showView|navigate|openSurface|openModal|openDrawer)\s*\(\s*[\"']([^\"']+)[\"']",
        r"(?:targetView|viewId|pageId|modalId|drawerId)\s*[:=]\s*[\"']([^\"']+)[\"']",
    ):
        target_values.update(item.casefold() for item in re.findall(pattern, source, re.I))
    for variable, target in re.findall(
        r"\bconst\s+([A-Za-z_$][\w$]*)\s*=\s*\$\(\s*[\"']#([^\"']+)[\"']\s*\)"
        r"[\s\S]{0,600}?\b\1\.hidden\s*=\s*(?:false|!\s*\1\.hidden)",
        source,
        re.I,
    ):
        target_values.add(target.casefold())
    target_values.update(
        item.casefold()
        for item in re.findall(
            r"\$\(\s*[\"']#([^\"']+)[\"']\s*\)\.hidden\s*=\s*false",
            source,
            re.I,
        )
    )
    target_values.update(item.lstrip("#.") for item in list(target_values))

    surfaces: list[dict] = []
    for row in rows:
        testid = str(row.get("data-testid", ""))
        classes = str(row.get("class", ""))
        class_tokens = {item.casefold() for item in re.split(r"\s+", classes) if item}
        is_surface = (
            testid.casefold().startswith(("page-", "modal-", "drawer-"))
            or bool(class_tokens & {"page", "modal", "drawer", "dialog", "sheet"})
        )
        if not is_surface:
            continue
        keys = {
            str(row.get(key, "")).casefold()
            for key in ("id", "data-testid", "data-view")
            if row.get(key)
        }
        aliases = set(keys)
        for key in list(keys):
            aliases.update({
                re.sub(r"^(?:page|modal|drawer)-", "", key),
                key.replace("view-", ""),
                re.sub(r"^(?:(?:page|modal|drawer|view)-)+", "", key),
            })
        explicitly_hidden = bool(row.get("hidden")) or "hidden" in class_tokens
        initially_visible = bool(class_tokens & {"active", "open", "show", "visible", "is-visible"})
        referenced = bool(aliases & target_values)
        surfaces.append({
            "surface": testid or row.get("id") or row.get("data-view") or "<anonymous>",
            "explicitlyHidden": explicitly_hidden,
            "initiallyVisible": initially_visible,
            "staticallyReferenced": referenced,
            "unreachable": explicitly_hidden and not initially_visible and not referenced,
        })
    return surfaces


class _StaticActionTargets(HTMLParser):
    """Keep actual nodes and ancestry for ID bindings and native form submit."""

    _VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.nodes: list[tuple[str, dict[str, str], int | None, bool]] = []
        self.stack: list[int] = []

    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1] if self.stack else None
        inert = tag in {"template", "script", "style"} or (parent is not None and self.nodes[parent][3])
        # The browser keeps the first value of a duplicated HTML attribute.
        self.nodes.append((tag, dict(reversed(attrs)), parent, inert))
        if tag not in self._VOID_TAGS:
            self.stack.append(len(self.nodes) - 1)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self._VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for position in range(len(self.stack) - 1, -1, -1):
            if self.nodes[self.stack[position]][0] == tag:
                self.stack = self.stack[:position]
                break


def _id_bound_actions(raw: str, scripts: str | list[str], *, inline_code: list[str] | None = None) -> set[str]:
    """Resolve listener targets and inline handlers on actual DOM nodes.

    Only actual, uniquely identified nodes qualify. A thin ID helper must have
    an exact getElementById body; unknown/reassigned/shadowed helpers do not.
    Native submit belongs to its form, not every button under that form.
    This remains static binding evidence, not proof that a handler ran.
    """
    parser = _StaticActionTargets()
    parser.feed(raw)
    ids: dict[str, list[int]] = defaultdict(list)
    data: dict[tuple[str, str], list[int]] = defaultdict(list)
    inline = []
    for index, (_tag, attrs, _parent, inert) in enumerate(parser.nodes):
        if inert:
            continue
        if attrs.get("id"):
            ids[attrs["id"]].append(index)
        for key, value in attrs.items():
            if key.startswith("data-") and value:
                data[key, value].append(index)
            if key in {"onclick", "onchange", "oninput", "onsubmit", "onreset", "oncancel", "onkeydown", "onkeyup"} and value:
                # A string, comment or bare function reference runs no action.
                code = _mask_javascript_literals(value)
                if re.search(r"[\w$]\s*\(|(?<![!=<>])=(?!=|>)|\+\+|--", code):
                    inline.append((index, key[2:], value))
    targets = {key: values[0] for key, values in ids.items() if len(values) == 1}
    if not (targets or data or inline):
        return set()
    # Preserve script boundaries. A const in one module cannot establish the
    # target of a listener in another, even if the identifiers are identical.
    starts = [0]
    if isinstance(scripts, list):
        for part in scripts[:-1]:
            starts.append(starts[-1] + len(part) + 1)
        scripts = "\n".join(scripts)
    scan = ScriptScan(scripts)
    masked = scan.masked
    braces = scan.braces
    ident = r"[A-Za-z_$][\w$]*"
    helpers: dict[str, tuple[int, int]] = {}
    helper_patterns = (
        rf"\bconst\s+({ident})\s*=\s*\(?\s*({ident})\s*\)?\s*=>\s*document\.getElementById\(\s*\2\s*\)(?=\s*[;,\r\n])",
        rf"\bfunction\s+({ident})\s*\(\s*({ident})\s*\)\s*\{{\s*return\s+document\.getElementById\(\s*\2\s*\)\s*;?\s*\}}",
    )
    for pattern in helper_patterns:
        for match in re.finditer(pattern, masked):
            name = match[1]
            writes = list(re.finditer(rf"(?<![\w$.]){re.escape(name)}\s*=(?!=|>)|\bfunction\s+{re.escape(name)}\s*\(", masked))
            if len(writes) == 1:
                helpers[name] = scan.lexical.at(match.start())

    def visible(name: str, offset: int, scope: tuple[int, int]) -> bool:
        lo, hi = scope
        if not lo <= offset < hi:
            return False
        # A parameter may shadow a canonical helper within a nested callback.
        for signature in re.finditer(r"(?:(?:function(?:\s+[\w$]+)?|catch)\s*\(([^()]*)\)|\(([^()]*)\)\s*=>)\s*\{", masked):
            opening = signature.end() - 1
            if opening < offset < braces.get(opening, -1):
                if name in re.findall(ident, (signature[1] or signature[2] or "")):
                    return False
        return not _has_unbraced_arrow_parameter_shadow(masked, name, lo, offset)

    def callback(offset: int, seen: frozenset[str] = frozenset()) -> tuple[str, str] | None:
        head = re.compile(rf"\s*(?:function(?:\s+{ident})?\s*\(([^()]*)\)|\(([^()]*)\)\s*=>|({ident})\s*=>)\s*").match(scripts, offset)
        if head:
            body_start = head.end()
            params = head[1] or head[2] or head[3] or ""
            param = params.strip() if re.fullmatch(ident, params.strip()) else ""
            if body_start < len(masked) and masked[body_start] == "{":
                end = braces.get(body_start)
                if end is not None and masked[body_start + 1:end].strip("; \t\r\n") not in {"", "return"}:
                    return param, scripts[body_start + 1:end]
            elif "=>" in head[0]:
                end = re.compile(r"[;\n]").search(masked, body_start)
                body = scripts[body_start:end.start()] if end else scripts[body_start:]
                if _mask_javascript_literals(body).strip(" ),\t\r\n"):
                    return param, body
            return None
        name_match = re.compile(rf"\s*({ident})\s*(?=[,);]|$)").match(scripts, offset)
        if not name_match or name_match[1] in seen:
            return None
        name = name_match[1]
        declarations = [
            d for d in re.finditer(rf"\b(function|const|let|var)\s+{re.escape(name)}\s*(?=\W|$)", masked)
            if visible(name, offset, scan.lexical.at(d.start()))
        ]
        if len(declarations) != 1:
            return None
        declaration = declarations[0]
        if declaration[1] == "function":
            return callback(declaration.start(), seen | {name})
        start = declaration.end()
        if declaration[1] == "const" and start < offset and masked[start:start + 1] == "=":
            return callback(start + 1, seen | {name})
        return None

    # Follow one immutable, literal lookup in the listener's own block. Never
    # infer a receiver from a similar variable name, alias chain or fallback.
    lookup = r"""document\.(?:getElementById|querySelector)\(\s*(?:'[^'\\\r\n]+'|"[^"\\\r\n]+")\s*\)"""
    refs = defaultdict(list)

    def ref_key(name: str, offset: int):
        return bisect_right(starts, offset), scan.lexical.at(offset), name

    for decl in re.finditer(rf"(?<![\w$.])const\s+({ident})\s*=\s*({lookup})(?=\s*;|[ \t]*\r?\n[ \t]*[\w$])", scripts):
        if masked[decl.start()] == "c" and not scan.for_headers.at(decl.start())[0]:
            refs[ref_key(decl[1], decl.start())].append(decl)
    check_document = re.search(r"(?<![\w$.])document(?![\w$]|\s*\.)", masked)
    local_documents = [
        scan.lexical.at(d.start())
        for d in re.finditer(r"\b(?:class|function|const|let|var)\s+document(?![\w$])", masked)
    ]
    receiver = r"document|" + lookup
    if refs:
        receiver += "|" + ident
    if helpers:
        receiver += r"|(?:" + "|".join(map(re.escape, helpers)) + r")\(\s*['\"][^'\"]+['\"]\s*\)"
    binding = re.compile(
        r"(?<![\w$.])(?P<receiver>" + receiver + r")\s*\.\s*(?:"
        r"addEventListener\(\s*['\"](?P<event>click|change|input|submit|reset|cancel|keydown|keyup)['\"]\s*,"
        r"|on(?P<property>click|change|input|submit|reset|cancel|keydown|keyup)\s*=)"
    )
    found: set[str] = set()

    def add_node(index: int, event: str, body: str = "") -> None:
        tag, attrs, _parent, inert = parser.nodes[index]
        if inert:
            return
        if event in {"change", "input"} and tag not in {"input", "select", "textarea"}:
            return
        if event == "cancel" and not (tag == "dialog" or
                (tag == "input" and (attrs.get("type") or "").lower() == "file")):
            return
        if event in {"submit", "reset"} and tag != "form":
            return
        if attrs.get("data-action"):
            found.add(attrs["data-action"].upper())
            if body and inline_code is not None:
                inline_code.append(body)
        if event != "submit" or tag != "form":
            return
        for child, (child_tag, child_attrs, parent, child_inert) in enumerate(parser.nodes):
            if child_inert or not child_attrs.get("data-action"):
                continue
            control_type = (child_attrs.get("type") or ("submit" if child_tag == "button" else "text")).lower()
            if child_tag not in {"button", "input"} or control_type not in {"submit", "image"}:
                continue
            if child_attrs.get("form"):
                owner = targets.get(child_attrs["form"])
            else:
                while parent is not None and parser.nodes[parent][0] != "form":
                    parent = parser.nodes[parent][2]
                owner = parent
            if owner == index:
                found.add(child_attrs["data-action"].upper())

    for index, event, code in inline:
        add_node(index, event, code)

    for match in binding.finditer(scripts):
        if masked[match.start():match.start() + 1] != scripts[match.start():match.start() + 1]:
            continue  # A commented/stringified listener is not executable evidence.
        received = match["receiver"]
        helper = received.split("(", 1)[0]
        lookup_at = match.start()
        if received != "document" and "(" not in received:
            candidates = refs.get(ref_key(received, match.start()), ())
            if len(candidates) != 1 or candidates[0].end() > match.start():
                continue
            decl = candidates[0]
            write = rf"(?<![\w$.]){re.escape(received)}\s*(?:=(?!=|>)|[+\-*/%&|^?]+[=+\-])"
            if re.search(write, masked[decl.end():match.start()]):
                continue
            if _has_unbraced_arrow_parameter_shadow(masked, received, decl.end(), match.start()):
                continue
            lookup_at = decl.start()
            received = decl[2]
        elif helper in helpers and not visible(helper, match.start(), helpers[helper]):
            continue
        if check_document and received.startswith("document"):
            if any(lo <= lookup_at < hi for lo, hi in local_documents) or not visible("document", lookup_at, (0, len(scripts))):
                continue
        bound = callback(match.end())
        if bound is None:
            continue
        event = match["event"] or match["property"]
        literal = re.search(r"""\(\s*(['"])(.+)\1\s*\)$""", received)
        if received.startswith("document.querySelector("):
            selector = literal[2].strip() if literal else ""
            if re.fullmatch(r"#[a-zA-Z_][\w-]*", selector):
                target = targets.get(selector[1:])
            else:
                # Require one literal equality selector and a unique node,
                # including matches on nodes with no action of their own.
                attr = re.fullmatch(r"""\[(data-[\w-]+)\s*=\s*(['"])([\w.:-]+)\2\]""", selector, re.I)
                matches = data.get((attr[1].lower(), attr[3]), ()) if attr else ()
                if len(matches) != 1:
                    continue
                target = matches[0]
        else:
            target = targets.get(literal[2]) if literal else None
        if received != "document" and target is None:
            continue
        if target is not None:
            add_node(target, event)
        # A delegated ID branch is evidence only for a receiver-derived target,
        # within this listener and inside its actual DOM container.
        param, body = bound
        if not param or event != "click":
            continue
        body_masked = _mask_javascript_literals(body)
        aliases = [(re.escape(param) + r"\.target", "")]
        aliases.extend((re.escape(m[1]), m[2]) for m in re.finditer(
            rf"\b(?:const|let|var)\s+({ident})\s*=\s*{re.escape(param)}\.target\.closest\(\s*['\"]([a-z]+)['\"]\s*\)", body
        ) if body_masked[m.start():m.start() + 1] == body[m.start():m.start() + 1])
        for alias, tag_filter in aliases:
            for branch in re.finditer(rf"(?<![\w$.]){alias}\.id\s*={{2,3}}\s*['\"]([^'\"]+)['\"]", body):
                if body_masked[branch.start():branch.start() + 1] != body[branch.start():branch.start() + 1]:
                    continue
                child = targets.get(branch[1])
                if child is None or (tag_filter and parser.nodes[child][0] != tag_filter):
                    continue
                parent = child
                while parent is not None and parent != target:
                    parent = parser.nodes[parent][2]
                if target is None or parent == target:
                    add_node(child, event)
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="HTML file path")
    parser.add_argument("--output", required=True, help="JSON output path, or - for stdout")
    args = parser.parse_args()

    html_path = Path(args.input)
    if not html_path.is_file():
        print(f"FAIL: input HTML file not found: {html_path}", file=sys.stderr)
        return 2
    if args.output != "-" and Path(args.output).exists() and html_path.samefile(args.output):
        print("FAIL: choose a ledger output distinct from the source HTML.", file=sys.stderr)
        return 2
    html = html_path.read_text(encoding="utf-8", errors="replace")

    data_rows = extract_attrs(
        html,
        [
            "id",
            "class",
            "data-testid",
            "data-action",
            "data-state",
            "data-view",
            "data-target",
            "data-visible-role",
            "data-api",
            "data-method",
            "data-field",
            "data-bind",
            "data-metric",
            "data-ac",
            "hidden",
            "onclick",
        ],
    )

    onclicks = attr_values(html, "onclick")
    data_actions = [item for item in attr_values(html, "data-action") if not re.search(r"\$\{|\{\{|<%", item)]
    data_testids = attr_values(html, "data-testid")
    data_states = attr_values(html, "data-state")
    data_fields = attr_values(html, "data-field")
    data_binds = attr_values(html, "data-bind")
    data_metrics = attr_values(html, "data-metric")
    data_acceptance = attr_values(html, "data-ac")
    ids = attr_values(html, "id")
    dynamic_declarations = {
        attr: attribute_inventory(html, attr)["dynamic_candidates"]
        for attr in ("data-action", "data-testid", "data-metric", "data-field", "data-bind", "data-state", "data-ac")
    }

    functions = re.findall(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(", html)
    arrow_assignments = re.findall(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>", html)
    markup = PrototypeMarkup()
    markup.feed(html)
    markup.close()
    inline = [(str(html_path), line, code) for src, code, _, line in markup.scripts if src is None]
    inventory = script_action_inventory(inline)
    direct = _id_bound_actions(html, [code for _, _, code in inline])
    handler_actions = sorted(set(inventory.handlers) | direct)
    candidates, anchors = inventory.candidates, inventory.anchors
    dynamic_anchor_actions = sorted(anchors)
    dom_actions = {item.upper() for item in attribute_inventory(html, "data-action")["template_values"]} | anchors
    unresolved = sorted(candidates.keys() - dom_actions)
    dynamic_declarations["data-action"].extend(candidates[item] for item in unresolved)
    data_actions.extend(unresolved)
    orphan_handler_actions = sorted(set(handler_actions) - dom_actions - candidates.keys())
    reachability = reachability_inventory(data_rows, html)

    view_candidates = []
    for row in data_rows:
        classes = row.get("class", "")
        if row.get("data-view") or row.get("data-testid", "").startswith("page-") or "section" in classes:
            view_candidates.append(row)

    modal_candidates = []
    for row in data_rows:
        text = " ".join(str(v) for v in row.values()).lower()
        if "modal" in text or "drawer" in text or "dialog" in text or "sheet" in text:
            modal_candidates.append(row)

    state_snapshot = {
        "dataStates": sorted(set(data_states)),
        "dataActions": sorted(set(data_actions)),
        "dataTestids": sorted(set(data_testids)),
    }
    state_snapshot["stateChecksum"] = hashlib.sha256(
        json.dumps(state_snapshot, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()

    ledger = {
        "artifact": str(html_path),
        "schemaVersion": "interaction-ledger/v2",
        "annotationPattern": {
            "hasDataActions": bool(data_actions),
            "hasDataTestids": bool(data_testids),
            "hasInlineOnclick": bool(onclicks),
        },
        "counts": {
            "dataActions": len(data_actions),
            "uniqueDataActions": len(set(data_actions)),
            "dataTestids": len(data_testids),
            "dataStates": len(data_states),
            "uniqueDataStates": len(set(data_states)),
            "dataFields": len(data_fields),
            "uniqueDataFields": len(set(data_fields)),
            "dataBinds": len(data_binds),
            "dataMetrics": len(data_metrics),
            "uniqueDataMetrics": len(set(data_metrics)),
            "acceptanceRefs": len(set(data_acceptance)),
            "handlerActions": len(handler_actions),
            "dynamicAnchorActions": len(dynamic_anchor_actions),
            "orphanHandlerActions": len(orphan_handler_actions),
            "unreachableSurfaces": sum(item["unreachable"] for item in reachability),
            "onclicks": len(onclicks),
            "ids": len(ids),
            "functions": len(set(functions + arrow_assignments)),
            "dynamicDeclared": sum(len(items) for items in dynamic_declarations.values()),
        },
        "views": unique(view_candidates),
        "actions": unique(
            [{"type": "data-action", "name": a} for a in data_actions]
            + [{"type": "onclick", "name": o} for o in onclicks]
        ),
        "testids": sorted(set(data_testids)),
        "states": sorted(set(data_states)),
        "stateSnapshot": state_snapshot,
        "fields": sorted(set(data_fields)),
        "binds": sorted(set(data_binds)),
        "metrics": sorted(set(data_metrics)),
        "dynamicDeclarations": dynamic_declarations,
        "linksNotFollowed": sorted(markup.links),
        "externalScriptsNotRead": [src for src, _, _, _ in markup.scripts if src is not None],
        "acceptanceRefs": sorted(set(data_acceptance)),
        "handlerActions": handler_actions,
        "dynamicAnchorActions": dynamic_anchor_actions,
        "orphanHandlerActions": orphan_handler_actions,
        "reachability": reachability,
        "modalsOrDrawers": unique(modal_candidates),
        "functions": sorted(set(functions + arrow_assignments)),
        "notes": [
            "Static ledger only; verify dynamic routes and handlers in browser.",
            "Inventories include dynamic declaration candidates, not proven rendered elements; dynamicDeclarations records origin and unresolved DOM evidence.",
            "orphanHandlerActions lack a matching source binding or keyed render candidate. Verify dynamic entries and external scripts before deciding to restore or retire a control.",
            "reachability only blocks explicitly hidden roots with no static target; dynamic routing still needs browser evidence.",
            "stateSnapshot.stateChecksum protects high-value state/action/testid boundaries from lossy summarization.",
            "Inline onclick prototypes should be upgraded with data-action/data-testid before L2 handoff.",
        ],
    }

    rendered = json.dumps(ledger, ensure_ascii=False, indent=2)
    if args.output == "-":
        print(rendered)
    else:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
