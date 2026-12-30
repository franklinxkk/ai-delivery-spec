"""Early checks should recognize evidence and keep routing advice independent of policy."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from scan_requirement_ambiguity import scan
from stage_contract import gate_analysis, load_artifact
from triage_requirement import recommend, render_markdown


FRAME = [
    ("problem_owner", "谁遇到问题、谁对结果负责", "调度员排车，车队长决定是否调整。"),
    ("pain_moment", "发生在什么时刻", "调度员早班排车时误选了停驶车辆。"),
    ("success_signal", "何谓改善", "减少因选错车辆而返工的班次。"),
    ("evidence_hypothesis", "已知事实、证据与假设", "昨日排班表有两次重排，是否因状态标识不清还需核实。"),
    ("unknowns", "未知项与风险", "当时车辆状态是否已更新？"),
    ("next_step", "下一步", "先核对停驶记录与两次排班时间。"),
]
EXPLORE = [
    ("problem_ref", "问题与约束", "早班选错车辆，必须允许查询停驶记录。"),
    ("options", "选项比较", ""),
    ("option OPT-001", "方案一：标出停驶车辆", "加停驶标记，保留查询，先用纸样验证辨认速度。"),
    ("opt_out", "维持现状", "继续人工查车况会慢，但若状态经常延迟则更稳妥。"),
    ("assumptions", "可证伪假设", "ASM-001 调度员核对停驶记录，看排车前是否已有最新状态。"),
    ("recommendation", "推荐与取舍", "先核对时差，暂缓开发标记。"),
    ("next_validation", "下一验证与停止条件", "若主要由更新延迟引起，则停止调整界面。"),
]


def markdown(profile, entries, *, tags=True, titles=True):
    kind = "problem_brief" if profile == "frame" else "solution_sketch"
    text = f"---\nartifact: {kind}\nstage: {profile}\n---\n" if tags else ""
    for tag, title, body in entries:
        if tags:
            text += f"<!-- ADS:{tag} -->\n"
        if titles:
            text += f"## {title}\n"
        text += body + "\n"
    return text


def run_public(*args):
    result = subprocess.run([sys.executable, "-B", "scripts/ai_delivery_spec_cli.py", *args, "--format", "json"],
                            cwd=ROOT, capture_output=True, encoding="utf-8")
    assert not result.stderr, result.stderr
    return result.returncode, json.loads(result.stdout)


@pytest.mark.parametrize("profile,entries", [("frame", FRAME), ("explore", EXPLORE)])
def test_entry_accepts_existing_headings_or_markers_but_not_shells(tmp_path, profile, entries):
    path = tmp_path / "车队 评估.md"
    for tags, titles, shell in [(False, True, False), (True, False, False), (True, True, True)]:
        tested = [(tag, title, "<!-- ASM-001 -->") for tag, title, _ in entries] if shell else entries
        body = markdown(profile, tested, tags=tags, titles=titles)
        path.write_text(body, encoding="utf-8")
        code, data = run_public("gate", "--profile", profile, "--artifact", str(path))
        assert (code, data["status"]) == ((2, "BLOCKED") if shell else (0, "PASS")), data
        assert path.read_text("utf-8") == body


def findings(tmp_path, text, profile="explore"):
    path = tmp_path / "方案评估.md"
    path.write_text(text, encoding="utf-8")
    return {i["code"]: i for i in gate_analysis(load_artifact(path), profile)}


def test_unlocated_prose_is_a_review_question_not_a_template_requirement(tmp_path):
    for text in ("# 车队交班\n排车状态可能滞后，先检查录入时间。",
                 "---\nartifact: solution_sketch\n---\n先留用人工核对，电子状态有延迟。"):
        issues = findings(tmp_path, text)
        assert issues and all(i["severity"] == "GAP" and "未定位" in i["message"] and "无需" in i["how_to_fix"]
                              and "existing" in i["fix_en"] for i in issues.values())


def test_no_phantom_option_and_no_boilerplate_second_change(tmp_path):
    real = markdown("explore", EXPLORE)
    assert not findings(tmp_path, real)
    marker = "<!-- ADS:option OPT-002 -->\n"
    redundant = real.replace("<!-- ADS:opt_out -->", marker + "<!-- ADS:opt_out -->")
    issues = findings(tmp_path, redundant)
    assert "STAGE-SECTION-EMPTY" in issues and "@line" in issues["STAGE-SECTION-EMPTY"]["message"]
    assert "EXPLORE-OPTIONS-TOO-FEW" not in issues
    two_changes = redundant.replace(marker, marker + "停驶车辆折叠，查阅多一步，但减少误选。\n")
    assert not findings(tmp_path, two_changes)
    no_baseline = two_changes.replace("<!-- ADS:opt_out -->\n## 维持现状\n" + EXPLORE[3][2], "")
    assert "EXPLORE-OPT-OUT-MISSING" in findings(tmp_path, no_baseline)
    duplicate = real.replace(EXPLORE[3][2], EXPLORE[2][2])
    assert "EXPLORE-OPTIONS-TOO-FEW" in findings(tmp_path, duplicate)


@pytest.mark.parametrize("filler", ["", "<!-- ASM-002 -->", "ASM-002", "| ID | 假设 |\n|---|---|", "~~~\n演示\n~~~", "- 假设：\n- 验证："])
def test_substantive_passage_cannot_borrow_from_next_heading(tmp_path, filler):
    text = markdown("explore", EXPLORE).replace(EXPLORE[4][2], filler + "\n## 其他材料\n保留原始排班。")
    assert "STAGE-SECTION-EMPTY" in findings(tmp_path, text)


def test_optional_assumption_register_is_checked_against_visible_prose(tmp_path):
    from stage_contract import validate_assumption_sidecar

    register = tmp_path / "assumptions.yaml"
    register.write_text("""assumptions:
  - id: ASM-001
    statement: 停驶记录及时
    category: 可用性
    validation_method: 核对时间
    success_threshold: 早于排班
    failure_action: 暂缓
    owner: 调度员
    status: untested
""", encoding="utf-8")
    source = tmp_path / "proposal.md"
    for ref, other in [("ASM-001", set()), ("ASM-002", {"ASM-REGISTER-UNBOUND"}),
                       ("<!-- ASM-001 -->", {"EXPLORE-ASSUMPTION-MISSING"})]:
        source.write_text(markdown("explore", EXPLORE).replace("ASM-001", ref), encoding="utf-8")
        issues = validate_assumption_sidecar(load_artifact(register), load_artifact(source))
        assert {item["code"] for item in issues} == {"ASM-UNTESTED"} | other


def test_declared_stage_resume_and_applicability_still_checked(tmp_path):
    text = markdown("explore", EXPLORE).replace("stage: explore", "stage: frame\nresume_context:\n  completed_stages: [other]")
    issues = findings(tmp_path, text + "\n需核对竞品做法是否符合本地司法辖区。<!-- DEC-COMPAT-1 -->")
    assert {"STAGE-ARTIFACT-TYPE", "STAGE-RESUME-STAGES", "EXPLORE-COMPAT-UNDECIDED"} <= set(issues)


@pytest.mark.parametrize("title", ["逾期自动通过审批", "超时自动通过审批", "当审批超时后自动通过", "审批超过规定时间便自动通过", "加一个自动审批，超时就通过"])
def test_unresolved_approval_uses_same_clock_and_authority_question(title):
    assert any(f["kind"] == "undefined-default" for f in scan(title))
    result = recommend({"title": title})
    assert result["recommendation"] == "clarify" and not result["lifecycle_mutated"]
    assert any("开始" in q and "多久" in q and "谁" in q for q in result["next_questions"])


@pytest.mark.parametrize("title", [
    "系统不得超时自动通过审批", "禁止逾期自动通过审批", "审批超时不允许自动通过", "系统不支持超时自动通过审批",
    "申请提交满 24 小时无人审批则自动通过，已由财务经理决定", "财务经理已决定，申请提交后 24 小时自动通过",
    "把提示文案改为“超时自动通过审批”", "把按钮文案改为超时自动通过审批", "把标签从“自动审批”改为“人工审核”", "将保存按钮改名为提交",
])
def test_resolved_negative_or_copy_only_stays_quiet(title):
    result = recommend({"title": title})
    assert (result["recommendation"], result["next_questions"]) == ("accept", [])
    assert "改写稿" not in render_markdown(result)


def test_unrelated_prohibition_or_label_does_not_hide_second_choice():
    for before in ["不得修改审批人。", "将标签改为“超时自动通过审批”；", "本期禁止导出，但", "金额已确认，", "上限已确定，但"]:
        assert recommend({"title": before + "逾期自动通过审批"})["recommendation"] == "clarify"
    questions = recommend({"title": "禁止超时自动通过审批；自动归档"})["next_questions"]
    assert questions and all("超时" not in q for q in questions)


def test_first_question_checks_the_reported_problem_and_impact(tmp_path):
    doc = {"title": "客户说审批太慢，想加一个自动审批功能。", "request": "结合现有流程，先帮我判断真正的问题和可选方案，再带我把需求做清楚。"}
    path = tmp_path / "分诊 案例.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf8")
    code, result = run_public("triage", "--input", str(path))
    assert code == 0 and result["recommendation"] == "clarify"
    first = result["next_questions"][0]
    assert "环节" in first and "影响" in first and first in render_markdown(result)
    assert "生效" not in first
    query = "客户说流程太慢，想加自动审批，先查值得做吗"
    assert recommend({"title": query})["next_questions"] == [first]
    assert "环节" in recommend({"title": "审批太慢"})["next_questions"][0]
    assert "解决" in recommend({"title": "想知道值不值得做自动审批"})["next_questions"][0]
    assert "step" in recommend(doc, "en-US")["next_questions"][0]
    assert recommend({"title": "审批太慢", "brief": "请把按钮从“申请”改成“提交”"})["recommendation"] == "accept"
