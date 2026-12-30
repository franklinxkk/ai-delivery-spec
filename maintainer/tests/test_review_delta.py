import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile
import pytest
import yaml

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / 'scripts'))
from review_delta import apply, main


def edit(old, new, quote='收货日'):
    return dict(old=old, new=new, quote=quote)


def test_use_original_coordinates_keep_surrounding_text():
    assert apply('A-B-C', '收货日', [edit('B', 'C'), edit('A', 'B')]) == 'B-C-C'
    assert apply('正文\n', '原件', []) == '正文\n'


@pytest.mark.parametrize('draft,edits', [
    ('xx', [edit('x', 'Y')]), ('xxx', [edit('xx', 'Y')]),
    ('abc', [edit('ab', 'd'), edit('bc', 'f')]),
    ('abc', [edit('ab', 'd', '别的稿')]), ('abc', [edit('gone', 'd')]),
    ('abc', [edit('ab', ' ')]), ('abc', [edit('ab', 'X', '')]),
    ('abc', 'missing'), ('abc', [{'old':'ab','new':'X'}]),
])
def test_ambiguous_edits_are_not_applied(draft, edits):
    with pytest.raises(ValueError):
        apply(draft, '收货日', edits)


def test_stale_inputs_and_existing_files(tmp_path, capsys):
    draft, sources, changes, result = [tmp_path / f'核对 文件{i}.txt' for i in range(4)]
    before = b'\xef\xbb\xbf' + '发凭证周一\r\n保修周一\r\n'.encode()
    draft.write_bytes(before)
    sources.write_text('按收货日', encoding='utf8')
    inputs = [str(draft),str(sources)]
    assert main(inputs) == 0
    data = json.loads(capsys.readouterr().out)
    data['edits'] = [edit('保修周一','保修周三')]
    changes.write_text(json.dumps(data), encoding='utf8')
    args = inputs + ['--edits',str(changes),'--output',str(result)]
    for file in (draft, sources):
        old = file.read_bytes()
        file.write_bytes(old + b'!')
        assert main(args) == 2 and not result.exists()
        file.write_bytes(old)
    # "按收货日" gives no day of week. A paraphrase must be requested as a draft.
    assert main(args) == 2 and not result.exists()
    args = ["--draft-only", *args]
    assert main(args) == 0
    assert "DRAFT" in capsys.readouterr().err
    assert result.read_bytes() == before.replace('保修周一'.encode(), '保修周三'.encode())
    assert draft.read_bytes() == before
    assert main(args) == 2
    assert main(args[:-1]+[str(draft)]) == 2
    assert draft.read_bytes() == before


def test_auto_and_standalone_policy(tmp_path, monkeypatch):
    sys.path.insert(0, str(BASE / 'maintainer/tools'))
    import build_runtime_package as build
    monkeypatch.setattr(build, 'self_check', lambda root: [])
    results = []
    for i, flags in enumerate([[], ['--auto-review'], ['--legacy-name']]):
        target = tmp_path / f'{i}.zip'
        monkeypatch.setattr(sys, 'argv', ['build', '--output', str(target), *flags])
        assert build.main() == 0
        with zipfile.ZipFile(target) as z:
            assert 'AGENTS.md' not in z.namelist()
            ui = yaml.safe_load(z.read('agents/openai.yaml'))
            assert ui['policy']['allow_implicit_invocation'] is True
            manifest = json.loads(z.read('runtime-manifest.json'))
            hashes = {r['path']:r['sha256'] for r in manifest['files']}
            assert hashes['agents/openai.yaml'] == hashlib.sha256(z.read('agents/openai.yaml')).hexdigest()
            results.append(hashes)
    assert results[0] == results[1] == results[2]


def test_decision_cases():
    cases = list((BASE / 'maintainer/evals/decision-review').glob('*.json'))
    assert len(cases)==8
    for p in cases:
        data=json.loads(p.read_text(encoding='utf-8-sig'))
        assert len(data['fields']) == len(set(data['fields'])) == 6
        assert len(data['rounds']) == len(data['keys']) == len(data['rubrics']) == 3
        assert all(len(r) == 6 for r in data['keys']+data['rubrics'])
        for a,b in zip(data['keys'],data['keys'][1:]):
            assert 1 <= sum(x != y for x,y in zip(a,b)) <= 4


@pytest.mark.parametrize("tail", ["，前提是明确失败", "；不含结果未知的请求", ", only if failed", "，说明见下文"])
def test_requires_complete_source_at_edit_location(tail):
    src = "允许重发" + tail + "。"
    for quote in (src, "允许重发"):
        change = edit("待定", "允许重发", quote)
        with pytest.raises(ValueError, match="完整原句"):
            apply("待定。后文又说" + src, src, [change], restore=True)
        assert apply("待定" + tail + "。", src, [change], restore=True) == src
        assert apply("待定。", src, [edit("待定", src[:-1], src)], restore=True) == src


def test_delta_validates_joined_text_and_does_not_split_decimal():
    src = "通过。上限1.5吨，按单计算。"
    a = edit("待复核", "通过", "通过。")
    b = edit("待定", "上限1", "上限1.5吨，按单计算。")
    assert apply("待复核。待定.5吨，按单计算。", src, [b,a], restore=True) == src
    with pytest.raises(ValueError):
        apply("待复核。待定。", src, [b,a], restore=True)


@pytest.mark.parametrize("draft", ["不待定。", "待定0。", "待定但只限甲。", "待定.5。"])
def test_final_context_must_not_change_value(draft):
    with pytest.raises(ValueError):
        apply(draft, "限额10。", [edit("待定", "限额10", "限额10。")], restore=True)


def test_wrapping_after_comma_preserves_condition():
    for wrap in ("", "\r\n"):
        src = "准许，" + wrap + "仅甲。"
        change = edit("待定", "准许", "准许")
        with pytest.raises(ValueError):
            apply("待定。", src, [change], restore=True)
        assert apply("待定，\n仅甲。", src, [change], restore=True) == "准许，\n仅甲。"


@pytest.mark.parametrize("source", ["允许重发。记录操作时间。", "保留输入。\n允许重发。"])
def test_changed_neighbours_visible_to_reviewer(source):
    messages = []
    change = edit("待定", "允许重发", "允许重发。")
    assert apply("待定。", source, [change], restore=True, report=messages.append) == "允许重发。"
    assert len(messages) == 1 and ("记录操作时间" in messages[0] or "保留输入" in messages[0])
    messages.clear()
    assert apply(source.replace("允许重发", "待定"), source, [change], restore=True, report=messages.append) == source
    assert not messages
