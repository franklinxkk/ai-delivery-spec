"""A restored rule must retain an explicitly marked adjacent condition."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from review_delta import apply, fingerprint, main


@pytest.mark.parametrize("source,rule,condition", [
    ("允许重发。前提是已失败。", "允许重发", "前提是已失败"),
    ("须先确认失败。\n允许重发。", "允许重发", "须先确认失败"),
    ("允许重发。\r\n仅适用于本批次。", "允许重发", "仅适用于本批次"),
    ("须先确认失败，\n核对原单。允许重发。", "允许重发", "核对原单"),
    ("Retry. ONLY IF the request failed.", "Retry", "ONLY IF the request failed"),
    ("Only after confirmation. Retry.", "Retry", "Only after confirmation"),
])
def test_missing_or_changed_condition_at_the_edit(source, rule, condition):
    stop = source[-1]
    change = dict(old="旧文", new=rule, quote=rule + stop)
    draft = source.replace(rule, "旧文")
    assert apply(draft, source, [change], restore=True) == source
    for wrong in ("旧文" + stop, draft.replace(condition, "其他说明"), "旧文" + stop + " 另见。" + source):
        with pytest.raises(ValueError, match=condition):
            apply(wrong, source, [change], restore=True)


def test_whole_quote_and_two_edits_can_restore_the_condition():
    source = "允许重发。前提是已失败。"
    full = dict(old="旧文", new=source[:-1], quote=source)
    assert apply("旧文。", source, [full], restore=True) == source
    edits = [dict(old="待核", new="前提是已失败", quote="前提是已失败。"),
             dict(old="旧文", new="允许重发", quote="允许重发。")]
    assert apply("旧文。待核。", source, edits, restore=True) == source


@pytest.mark.parametrize("source", [
    "允许重发。审批的前提是提交材料。",
    "Retain inputs. 允许重发。",
    "允许重发。The export is available only if approved.",
])
def test_unrelated_neighbours_still_reported(source):
    notes = []
    change = dict(old="旧文", new="允许重发", quote="允许重发。")
    assert apply("旧文。", source, [change], restore=True, report=notes.append) == "允许重发。"
    assert len(notes) == 1 and "复核" in notes[0]


def test_missing_condition_blocks_entire_file_unless_explicitly_drafting(tmp_path, capsys):
    draft, source, edits, output = [tmp_path / name for name in ("草稿.md", "原件.md", "编辑.json", "成稿.md")]
    draft.write_bytes("旧句。旧文。".encode())
    source.write_bytes("留档。允许重发。前提是已失败。".encode())
    changes = [dict(old="旧句", new="留档", quote="留档。"),
               dict(old="旧文", new="允许重发", quote="允许重发。")]
    edits.write_text(json.dumps(dict(sha256=fingerprint(draft.read_bytes(), source.read_bytes()),
                                     edits=changes)), encoding="utf8")
    args = [str(draft), str(source), "--edits", str(edits), "--output", str(output)]
    assert main(args) == 2 and not output.exists()
    message = capsys.readouterr().err
    assert "第 2 处" in message and "前提是已失败" in message and "--draft-only" in message
    assert main([*args, "--draft-only"]) == 0
    assert "DRAFT: 待复核" in capsys.readouterr().err
    assert output.read_bytes() == "留档。允许重发。".encode()
