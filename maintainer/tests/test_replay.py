import json
from pathlib import Path
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[2]
def row(x, results, answer=4, actual=4):
    return dict(input=x, expected=answer, control=actual, alternatives=results)


def call(tmp_path, past, now, rc, cli=False, order=None):
    files = [tmp_path / ('第 %d 轮.json' % i) for i in (1, 2)]
    for f, v in zip(files, [past, now]):
        f.write_text(json.dumps(v, ensure_ascii=False), encoding='utf-8')
    command = ['ai_delivery_spec_cli.py','reconcile'] if cli else ['continuity.py']
    options = ['--row-order', order] if order else []
    p = subprocess.run([sys.executable, '-B', '-X', 'utf8', ROOT/'scripts'/command[0],
                        *command[1:], '--replay', *options, *files], capture_output=True, encoding='utf-8')
    assert p.returncode == rc, (p.stdout, p.stderr)
    return json.loads(p.stdout) if rc < 2 else p.stderr


def test_new_input_same_fault(tmp_path):
    for cli in (True, False):
        before = [row(1, {'wrong':5, 'second':4})]
        r = call(tmp_path, before, [row(2, {'wrong':4, 'second':3})], 1, cli)
        assert r['lost'] == ['wrong'] and r['newly_detected'] == ['second']
        assert r['same_name_only'] == ['second', 'wrong']
        assert r['current']['detected']['second']['row'] == 1
        r = call(tmp_path, before, [row(3, {'wrong':False, 'second':None},0,0)], 1, cli)
        assert r['unverified'] == ['wrong'] and not r['lost'] and not r['retained']
        assert r['current']['detected']['wrong']['alternative'] is False


def test_no_false_credit_or_accidental_retirement(tmp_path):
    before = [row({'id':0}, {'a':3,'b':2,'c':1})]
    r = call(tmp_path, before, [row(2, {'a':5,'b':5},actual=5), row(3, {'b':4})],1)
    assert r['current']['control_mismatch']==[1]
    assert r['current']['missing']=={'a':[2]}
    assert r['unverified']==['a','b','c'] and r['not_supplied_again']==['c']
    assert not r['lost'] and not r['retained']
    r=call(tmp_path,before,[row(2,{'a':5}),row(3,{'b':3})],1)
    assert not r['retained'] and r['unverified']==['a','b','c'] and r['needs_review']


@pytest.mark.parametrize('invalid', [[],[{}],[row(1,{})],[row(1,{' ':5})],
                                     [row(1,{'a':3}),row(1,{'a':4})]])
def test_invalid_input(tmp_path,invalid):
    assert call(tmp_path, [row(2,{'a':3})], invalid, 2)


def test_numeric_equivalence_and_true_loss(tmp_path):
    old = [row({'id':0}, {'late':5})]
    nxt = [row(2, {'late':[5.0, -0.0], 'typed':[5.0, False]}, [5, 0], [5.0, 0])]
    result = call(tmp_path, old, nxt, 1, cli=True)
    assert result['lost'] == ['late'] and result['first_seen'] == ['typed']
    assert not result['newly_detected'] and not result['retained']
    assert call(tmp_path, old, [row(7, {'late':5}), row(7.0, {'late':5})], 2)


def test_uncertain_baseline_is_not_a_gain(tmp_path):
    result = call(tmp_path, [row(1, {'m':5}, actual=5)], [row(2, {'m':5})], 1)
    assert result['baseline_uncertain'] == ['m'] and not result['newly_detected']
    for x in [None, {}, [], '  ']:
        assert call(tmp_path, [row(0, {'m':5})], [row(x, {'m':5})], 2)


def test_format_in_strings_is_observable(tmp_path):
    before = [row(0, {'m':5})]
    now = [row(False, {'m':'5'}, '5.00', '5.00'), row(0, {'m':'5.00'}, '5.00', '5.00')]
    result = call(tmp_path, before, now, 1)
    assert result['current']['detected']['m']['row'] == 1
    assert result['unverified'] == ['m'] and not result['retained']


def test_common_input_must_distinguish_the_fault(tmp_path):
    plain, old, new = row(1, {'m':4}), row(2, {'m':5}), row(3, {'m':5})
    for before, after in [([old], [new]), ([plain, old], [plain, new])]:
        result = call(tmp_path, before, after, 1)
        assert not result['retained'] and result['unverified'] == ['m']
        assert result['previous']['detected']['m']['input'] == 2
        assert result['current']['detected']['m']['input'] == 3
    assert call(tmp_path, [old], [old], 0)['retained'] == ['m']
    # The first distinguishing read differs across runs. A later one proves continuity.
    result = call(tmp_path, [row(0, {'m':3}), old], [new, old], 0)
    assert result['retained'] == ['m'] and not result['unverified']


def test_row_order_needs_an_explicit_contract(tmp_path):
    rows = [['a', 2], ['b', 2]]
    results = [row('x', {'reverse': rows[::-1]}, rows, rows)]
    pending = call(tmp_path, results, results, 1, cli=True)
    assert not pending['retained'] and not pending['current']['undetected']
    assert pending['current']['order_uncertain'] == [dict(row=1, field='alternatives', name='reverse')]
    assert call(tmp_path, results, results, 1, order='unordered')['current']['undetected'] == ['reverse']
    assert call(tmp_path, results, results, 0, cli=True, order='ordered')['retained'] == ['reverse']
    results[0]['control'] = rows[::-1]
    uncertain = call(tmp_path, results, results, 1)
    assert uncertain['current']['order_uncertain'] == [dict(row=1, field='control')]
    assert not uncertain['current']['control_mismatch']
    assert call(tmp_path, results, results, 1, order='ordered')['current']['control_mismatch'] == [1]


def test_unordered_preserves_duplicates_input_order_and_nested_sequences(tmp_path):
    rows = [['a', 0], ['b', 2], ['a', 0]]
    faults = {'count': rows[:2], 'inside': [[0, 'a'], *rows[1:]], 'type': [['a', False], *rows[1:]]}
    suite = [row([1, 2], faults, rows, [rows[1], rows[0], rows[2]]), row([2, 1], faults, rows, rows)]
    assert call(tmp_path, suite, suite, 0, order='unordered')['retained'] == sorted(faults)


def test_reused_name_with_conflicting_readings(tmp_path):
    old = [row(1, {'a': 3, 'b': 3, 'c': 4}), row(2, {'a': 3, 'b': 4, 'c': 4})]
    new = [old[1], row(1, {'a': 5, 'b': 4, 'c': 2})]
    result = call(tmp_path, old, new, 1)
    assert not result['retained'] and not result['lost'] and not result['newly_detected']
    assert result['unverified'] == ['a', 'b']
    assert result['conflicting_observations'] == {
        name: dict(previous_row=1, current_row=2, order_only=False) for name in 'abc'}
    assert not result['same_name_only']


def test_order_only_change_between_two_fault_readings(tmp_path):
    old = [row(1, {'m': [1, 2]}, [3], [3])]
    new = [row(1, {'m': [2, 1]}, [3], [3])]
    assert call(tmp_path, old, new, 1)['conflicting_observations']['m']['order_only']
    assert call(tmp_path, old, new, 0, order='unordered')['retained'] == ['m']
    assert not call(tmp_path, old, new, 1, order='ordered')['retained']


def test_new_case_reveals_mistake_without_changing_existing_observation(tmp_path):
    original = [row(3, {'late': 299}, 299, 299)]
    expanded = [*original, row(4, {'late': 279}, 299, 299)]
    improved = call(tmp_path, original, expanded, 0)
    assert improved['newly_detected'] == ['late'] and not improved['same_name_only']
    assert call(tmp_path, expanded, original, 1)['lost'] == ['late']



@pytest.mark.parametrize('scenario', ['gain', 'loss', 'retention'])
def test_cross_period_expected_permutation(tmp_path, scenario):
    a = row(1, {'m': [1, 2], 'other': [3]}, [1, 2], [1, 2])
    b = row(1, {'m': [2, 3], 'other': [3]}, [2, 1], [2, 1])
    common = row(2, {'m': [2, 3], 'other': [4]}, [1, 2], [1, 2])
    if scenario == 'loss':
        a, b = b, a
    stable = [common] if scenario == 'retention' else []
    old, new = [a] + stable, [b] + stable
    r = call(tmp_path, old, new, 1, cli=True)
    assert r['conflicting_observations']['m']['field'] == 'expected'
    assert not r['newly_detected'] and not r['lost']
    assert 'm' not in r['retained'] and 'other' not in r['conflicting_observations']
    if stable:
        assert r['retained'] == ['other']
        assert call(tmp_path, old, new, 0, order='ordered')['retained'] == ['m', 'other']
        assert call(tmp_path, old, new, 1, order='unordered')['retained'] == ['other']


def test_unrelated_permutation_keeps_independent_witness(tmp_path):
    common = row(2, {'m': [2, 3]}, [1, 2], [1, 2])
    a = row(1, {'m': [1, 2]}, [1, 2], [1, 2])
    b = row(1, {'m': [2, 1]}, [2, 1], [2, 1])
    assert call(tmp_path, [a, common], [b, common], 0)['retained'] == ['m']
    assert call(tmp_path, [a], [b, common], 0)['newly_detected'] == ['m']


def test_basis_separates_shared_error_from_detection(tmp_path):
    fixtures = [tmp_path / (name+'.json') for name in ('旧','新','旧核','新核')]
    suite = [row({'month':3}, {'report':299}, 279, 279)]
    actual = [{'input':{'month':3},'actual':299}]
    def run(data, status, *, from_cli=True, extra=()):
        for file, rows in zip(fixtures,data):
            file.write_text(json.dumps(rows),encoding='utf8')
        prefix = [ROOT/'scripts/ai_delivery_spec_cli.py', 'reconcile'] if from_cli else [ROOT/'scripts/continuity.py']
        cmd = [sys.executable,'-B','-X','utf8',*prefix,'--replay',*fixtures[:2]]
        if len(data)>2:
            cmd += ['--basis',*fixtures[2:]]
        result=subprocess.run([*cmd,*extra],capture_output=True,encoding='utf8')
        assert result.returncode==status, (result.stdout,result.stderr)
        if status!=2:
            return json.loads(result.stdout)
    legacy=run([suite,suite],0)
    assert legacy['comparison']=='readings_only' and legacy['retained']==['report']
    for source in (True,False):
        bad=run([suite,suite,actual,actual],1,from_cli=source)
        assert not bad['retained'] and not bad['current']['detected']
        assert bad['previous']['basis_issues'][0]['actual']==299
        assert bad['comparison']=='basis_supplied'
    corrected=[row({'month':3},{'report':279},299,299)]
    ok=run([corrected,corrected,actual,actual],0)
    assert ok['retained']==['report']
    different=[{'input':{'month':4}, 'actual':299}]
    missing=run([corrected,corrected,actual,different],1)
    assert missing['unverified']==['report'] and not missing['lost']
    assert missing['current']['basis_issues'][0]['reason']=='missing_input'
    run([corrected,corrected,actual,actual*2],2)
    run([corrected,corrected,actual,[{'input':3}]],2)
    run([corrected,corrected],2,extra=['--basis',*fixtures[:2]])
    timed=[row(1,{'order':[3]},[1,2],[1,2])]
    permute=[{'input':1,'actual':[2,1]}]
    pending=run([timed,timed,permute,permute],1)
    assert pending['current']['basis_issues'][0]['reason']=='order_uncertain'
    assert run([timed,timed,permute,permute],0,extra=['--row-order','unordered'])['retained']==['order']
    typed=run([[row(1,{'m':True},0,0)]]*2+[[{'input':1,'actual':False}]]*2,1)
    assert not typed['retained']
