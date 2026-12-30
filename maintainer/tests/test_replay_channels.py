"""A shared fault name must not let one channel stand in for another."""
import json
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPTS = Path(__file__).resolve().parents[2] / 'scripts'


def row(channel, ticket, wrong=5, field='channel'):
    return dict(input={field: channel, 'ticket': ticket}, expected=4, control=4, alternatives={'m': wrong})


def run(tmp_path, old, new, code, *, cli=False, basis=None):
    command = [SCRIPTS / 'ai_delivery_spec_cli.py', 'reconcile'] if cli else [SCRIPTS / 'continuity.py']
    args = [sys.executable, '-B', '-X', 'utf8', *command, '--replay']
    for i, data in enumerate([old, new, *(basis or [])]):
        path = tmp_path / f'读数 {i}.json'
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
        if i == 2:
            args.append('--basis')
        args.append(path)
    p = subprocess.run(args, capture_output=True, encoding='utf8')
    assert p.returncode == code, (p.stdout, p.stderr)
    result = json.loads(p.stdout)
    assert result['needs_review'] == bool(code)
    return result


def test_loss_is_local_to_channel_and_fault(tmp_path):
    old = [row('道具房', 1, field='渠道'), row('装车口', 1, field='渠道'), row('装车口', 2, 4, '渠道')]
    for case in old:
        case['alternatives']['other'] = 6
    r = run(tmp_path, old, old[::2], 1, cli=True)
    assert r['lost'] == ['m'] and r['retained'] == ['other'] and not r['unverified']
    assert r['channel_issues'] == [dict(name='m', 渠道='装车口', previous_row=2, reason='lost')]
    assert run(tmp_path, old, old[::-1], 0)['retained'] == ['m', 'other']


@pytest.mark.parametrize('replacement', [
    [], [row('柜台', 18)], [row('新入口', 17)], [dict(row('柜台', 17), control=5)],
    [dict(row('柜台', 17), alternatives={})],
])
def test_absent_or_changed_evidence_is_not_loss(tmp_path, replacement):
    old = [row('柜台', 17), row('线上', 9)]
    r = run(tmp_path, old, [old[1], *replacement], 1)
    assert r['unverified'] == ['m'] and not r['lost'] and not r['retained']
    assert r['channel_issues'][0]['channel'] == '柜台'


def test_basis_cannot_be_borrowed_from_another_channel(tmp_path):
    both = [row('柜台', 17), row('线上', 9)]
    actual = [dict(input=x['input'], actual=4) for x in both]
    r = run(tmp_path, both, both, 1, basis=[actual, actual[1:]])
    assert r['current']['basis_issues'] == [dict(row=1, reason='missing_input')]
    assert r['unverified'] == ['m'] and not r['retained'] and not r['lost']


def test_one_common_witness_per_old_channel_is_enough(tmp_path):
    old = [row(0, 1), row(0, 2), row(False, 1)]
    new = [row(0.0, 2), old[2], row('新入口', 1)]
    assert run(tmp_path, old, new, 0)['retained'] == ['m']
    lost = run(tmp_path, old, [row(0, 3, 4), old[2]], 1)
    assert lost['lost'] == ['m'] and not lost['retained']
    assert lost['channel_issues'][0]['channel'] is not False


@pytest.mark.parametrize('case', [{'ticket': 1}, {'channel': ' '}, {'channel': None},
                                  {'channel': '柜台', '渠道': '线上'}])
def test_partial_labels_need_review(tmp_path, case):
    both = [row('线上', 9), dict(row('柜台', 17), input=case)]
    r = run(tmp_path, both, both, 1)
    assert not r['retained'] and r['unverified'] == ['m']
    assert r['channel_issues'][0]['reason'] == 'unclear_channel'


def test_no_implicit_grouping_on_other_fields(tmp_path):
    old = [row('柜台', 17, field='entry'), row('线上', 9, field='entry')]
    r = run(tmp_path, old, [old[1]], 0)
    assert r['retained'] == ['m'] and 'channel_issues' not in r
