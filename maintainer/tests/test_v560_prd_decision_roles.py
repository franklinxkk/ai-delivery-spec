"""Document roles, scoped decisions and original-source checks at the PRD entry."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from validators.validate_prd_semantics import collect_prd_ids, run_semantic_checks


def table(header, *rows):
    return "\n".join(f"|{row}|" for row in (header, "|".join("---" for _ in header.split("|")), *rows))


def signals(text, path=None):
    return {(row.code, row.severity) for row in run_semantic_checks(text, document=path)}


def decision(source, *, topic="转场费为 1.5 元", state="已确认"):
    return table("裁定凭据|调研来源|问题|状态|决定编号", f"{source}|竞品做法|{topic}|{state}|DEC-MOVE")


UNVERIFIED = ("PRD-DECISION-SOURCE-UNVERIFIED", "GAP")
REJECT = ("PRD-CONFIRMED-DECISION-NO-AUTHORITY", "BLOCK")
DUP = ("PRD-DUPLICATE-STABLE-ID-DEFINITION", "BLOCK")
DANGLING = "PRD-DANGLING-REF"


@pytest.mark.parametrize("header", ["REV ID", "评审编号", "ID"])
def test_owner_is_a_role_not_a_physical_column(header):
    text = "## 评审事项定义（另附索引）\n" + table(f"事项|{header}", "期次|REV-01", "单价|REV-01")
    assert DUP in signals(text)
    refs = table(f"{header}|指向页", "REV-01|收费页", "REV-01|回单页")
    text = text.replace("单价|REV-01", "单价|REV-02") + "\n## 仅引用已有记录\n" + refs
    assert not signals(text)
    assert "REV-01" not in collect_prd_ids("## 追溯索引\n" + refs).defined


@pytest.mark.parametrize("source", [
    "", "模型建议", "原型观察", "负责人不详，无记录", "模型推断已确认",
    "结算人否决此主张", "负责人未批准，禁止采纳", "not approved by the owner",
])
def test_unsupported_confirmation_is_blocked_but_an_open_question_is_not_approval(source):
    assert REJECT in signals(decision(source))
    assert REJECT in signals(decision(source, state="已批准"))
    assert REJECT not in signals(decision(source, state="待确认"))
    assert REJECT not in signals(decision(source, state="not approved"))


def test_evidence_cannot_vanish_when_the_source_column_is_removed():
    text = table("ID|决定|状态", "DEC-A|停用|已确认", "DEC-A|启用|已确认")
    assert {REJECT, DUP} <= signals(text)
    assert UNVERIFIED in signals(decision("SRC-GONE"))
    assert not signals(decision("用户在工单中批准采用模型建议"))
    assert UNVERIFIED in signals(table("DEC ID|SRC ID|状态", "DEC-A|SRC-X|approved"))


def test_local_clause_is_checked_on_each_pass_without_inventing_business_authority(tmp_path):
    path = tmp_path / "说明.md"
    original = tmp_path / "调价.md"
    claim = "转场费为 1.5 元"
    text = decision("派运部主任罗颖签字，[裁定第2条](调价.md)。未确认的仅为下月方案")
    path.write_text(text, encoding="utf8")
    assert UNVERIFIED in signals(text, path)
    original.write_text("1. 结算规则。\n2. " + claim + "。", encoding="utf8")
    assert not signals(text, path)
    assert not signals(text.replace("派运部主任", "业务方"), path)
    assert UNVERIFIED in signals(text.replace("1.5", "15"), path)
    assert UNVERIFIED in signals(text.replace("第2条", "第3条"), path)
    original.write_text("2. " + claim + "\n2. 另一条", encoding="utf8")
    assert UNVERIFIED in signals(text, path)
    original.write_text("2. 另一条", encoding="utf8")
    assert UNVERIFIED in signals(text, path)


def test_gate_and_standalone_both_consult_the_supplied_document(tmp_path):
    path = tmp_path / "material.md"
    peer = tmp_path / "evidence.txt"
    peer.write_text("2. 已关闭", encoding="utf8")
    path.write_text(decision("出纳签字，[裁定第2条](evidence.txt)", topic="已开启"), encoding="utf8")
    def run(*argv):
        env = {**os.environ, "PYTHONUTF8": "1"}
        return subprocess.run([sys.executable, "-B", *argv], cwd=tmp_path, capture_output=True,
                              encoding="utf8", env=env, timeout=30)
    direct = run(SCRIPTS / "validators/validate_prd_semantics.py", path)
    assert direct.returncode == 0 and UNVERIFIED[0] in direct.stdout
    gate = run(SCRIPTS / "ai_delivery_spec_cli.py", "gate", "--profile", "prd", "--prd", path, "--format", "json")
    result = json.loads(gate.stdout)
    assert UNVERIFIED in {(item["code"], item["severity"]) for item in result["findings"]}


@pytest.mark.parametrize("name", ["../other.md", "https://invalid.example/a.md", "C:/a.md", "NUL.md",
                                    "file:stream.md", r"\\localhost\file.md", "self.md", "too_big.md"])
def test_citation_is_not_permission_to_open_an_arbitrary_file(tmp_path, name, monkeypatch):
    path = tmp_path / "self.md"
    path.write_text("1. 已批准", encoding="utf8")
    (tmp_path / "too_big.md").write_bytes(b"x" * (512 * 1024 + 1))
    with monkeypatch.context() as m:
        m.setattr(Path, "open", lambda *args: pytest.fail("opened an unsupported path"))
        assert UNVERIFIED in signals(decision(f"签批[第1条]({name})"), path)


def test_linked_files_are_not_followed(tmp_path):
    source = tmp_path / "signed.md"
    target = tmp_path / "alias.md"
    source.write_text("1. 价格不变。", encoding="utf8")
    path = tmp_path / "说明.md"
    path.write_text("说明", encoding="utf8")
    target.hardlink_to(source)
    assert UNVERIFIED in signals(decision("出纳签字，[第1条](alias.md)", topic="价格不变"), path)


@pytest.mark.parametrize("scope, second, signal", [
    ("甲", "禁止转单", ("PRD-CONFIRMED-DECISION-CONFLICT", "BLOCK")),
    ("甲", "限工作日", ("PRD-DECISION-SCOPE-UNRESOLVED", "GAP")),
    ("乙", "禁止转单", None),
    ("*", "禁止转单", ("PRD-DECISION-SCOPE-UNRESOLVED", "GAP")),
])
def test_conflict_compares_outcomes_with_their_scope(scope, second, signal):
    rows = table("DEC ID|问题|租户|状态|结论内容|来源", "DEC-A|权限|甲|已确认|允许转单|出纳签字",
                 f"DEC-B|权限|{scope}|已确认|{second}|主管签字")
    assert signals(rows) == ({signal} if signal else set())


def test_same_topic_different_wording_cannot_close_an_unknown():
    rows = table("DEC/UNK ID|问题|租户|状态|来源", "DEC-A|转单权|乙|已确认|主管签字",
                 "UNK-1|谁有转单权|乙|待确认|")
    assert ("PRD-DECISION-SCOPE-UNRESOLVED", "GAP") in signals(rows)


def test_exclusive_owner_survives_a_navigation_suffix_but_not_an_exception():
    def owner(label):
        return collect_prd_ids(table("适用范围|验收编号", f"{label}|AC-STORE")).acceptance_links
    assert owner("仅适用于 REQ-A，详见第二节") == {"AC-STORE": [(3, {"REQ-A"})]}
    for text in ("仅适用于 REQ-A，详见 REQ-B", "仅适用于 REQ-A 或 REQ-B", "仅适用于 REQ-A 的明细，但节日除外"):
        assert not owner(text)


@pytest.mark.parametrize("text", [
    "## 价格详见 RULE-T", table("参考|用途", "详见 RULE-T|计算"), "填写格式详见 RULE-T。", "See RULE-T.",
])
def test_explicit_navigation_wins_over_layout_and_incidental_words(text):
    assert (DANGLING, "BLOCK") in signals(text)
    assert (DANGLING, "INFO") in signals("这里提到了 RULE-T。")
    assert not signals(text + "\nRULE-T：按月核算。")


@pytest.mark.parametrize("label", ["方法+路径", "请求方式 ＋ 接口路径", "HTTP Method / URL", "path、method"])
def test_api_grouped_headers_define_the_same_facts_as_split_headers(label):
    endpoint = table("API ID|" + label, "API-X|POST /jobs")
    access = table("API ID|权限／幂等", "API-X|允许，按请求号防重")
    assert DUP not in signals(endpoint + "\n\n" + access)
    assert DUP in signals(endpoint + "\n\n" + table("API ID|方法|路径", "API-X|GET|/jobs"))
    assert DUP in signals(access + "\n\n" + table("API ID|权限|幂等", "API-X|拒绝|不防重"))
    assert DUP in signals(endpoint + "\n\n## 接口映射\n" + endpoint)


@pytest.mark.parametrize("field,value,blocked", [
    ("权限", "拒绝", True), ("幂等性", "不支持", True), ("方法|路径", "GET|/jobs", True),
    ("调用方法+路径说明", "参考手册", False), ("权限说明/幂等备注", "示意", False),
    ("角色|权限", "财务|允许", False), ("版本号|方法＋路径", "v2|GET /jobs", False),
])
def test_api_row_compares_each_claim_in_its_own_scope(field, value, blocked):
    mixed = table("API ID|方法+路径|权限/幂等", "API-X|POST /jobs|允许，按请求号防重")
    second = table("API ID|" + field, "API-X|" + value)
    assert (DUP in signals(mixed + "\n\n" + second)) == blocked


def test_sparse_api_rows_and_separate_idempotency_are_not_duplicate_access():
    t = table("API ID|方法|路径|权限", "API-X|POST|/jobs|", "API-X|||允许")
    idem = table("API ID|幂等策略", "API-X|按请求号")
    assert DUP not in signals(t + "\n\n" + idem)
    assert DUP in signals(t + "\n\n" + table("API ID|权限", "API-X|拒绝"))


def test_combined_api_facts_respect_operation_and_role():
    grant = table("API ID|角色|操作|权限/幂等", "API-X|运营|查单|允许，按请求号")
    other = table("API ID|角色|动作|权限", "API-X|运营|改派|禁止", "API-X|财务|查单|禁止")
    assert DUP not in signals(grant + "\n\n" + other)
    assert DUP in signals(grant + "\n\n" + other.replace("改派", "查单"))
    double = grant + "\n\n" + grant
    assert sum(f.code == DUP[0] for f in run_semantic_checks(double)) == 1
    legacy = table("角色|API ID|操作|幂等", "运营|API-X|允许|逐单", "运营|API-X|拒绝|逐单")
    assert DUP in signals(legacy)
    assert DUP not in signals(legacy.replace("允许", "查单").replace("拒绝", "退单"))
