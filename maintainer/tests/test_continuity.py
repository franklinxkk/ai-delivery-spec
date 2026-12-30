import json
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(*args, rc=0, cli=False):
    path = ROOT / 'scripts' / ('ai_delivery_spec_cli.py' if cli else 'continuity.py')
    p = subprocess.run([sys.executable, '-B', '-X', 'utf8', path,
                        *(['reconcile'] if cli else []), *args], capture_output=True, encoding='utf8')
    assert p.returncode == rc, (p.stderr, p.stdout)
    return json.loads(p.stdout) if p.stdout else p.stderr


def test_material(tmp_path):
    p = tmp_path / '甲站 交接.md'
    p.write_text('本月例外\n\n只取整箱\n不派人\n其余不变\n', encoding='utf8')
    for cli in (False, True):
        result = run('--source', p, '--find', '整箱', cli=cli)
        assert [v['at'] for v in result['evidence'][0]['excerpts']] == ['L1', 'L3', 'L4']
        assert run('--source', p, '--find', '撤回', cli=cli)['evidence'][0]['hits'] == 0


def test_changes(tmp_path):
    p, q, r = [tmp_path / name for name in ['前.json', '后.json', '真.json']]
    p.write_text('[["a",{"k":2,"a":0},[0,null]],["a",false,3]]', encoding='utf8')
    q.write_text('[["a",0,3],["a",{"a":0,"k":2},[false]]]', encoding='utf8')
    r.write_text('[["a",{"a":0,"k":2},[false]],["b",2,4]]', encoding='utf8')
    keys = ['--key','0','--key','1']
    args = [*keys, '--value','2']
    assert run(p, *keys) == {'inputs':[{'0':'a','1':{'k':2,'a':0}}, {'0':'a','1':False}]}
    result = run(p,q,*args,'--observed',r,rc=1)
    assert result['equal_to_current'] == result['compared_with_observations'] == 1
    a,b,c,d = result['findings']
    assert a['changes'] == [{'field':'/2/0','before':0,'after':False},{'field':'/2/1','before':None}]
    assert 'before' in a['changes'][0] and '依据' in a['execution']
    assert b['previous']['2'] == 3 and '缺' in c['execution'] and '缺本期' in d['review']
    assert not run(p,*args,'--observed',q,rc=1)['equal_to_current']
    assert '同一文件' in run(p,*args,'--observed',p,rc=2)
    assert '01' in run(p,q,*keys,'--value','01',rc=2)
    assert '独立试算' in run(p,*keys,'--source',q,'--find','3',rc=2)


def test_corrupt(tmp_path):
    p = tmp_path / 'a.json'
    for text in ['[["A"],["A"]]','[]','[{"0":1,"0":2}]','[[NaN]]','[[0.10000000000000001]]']:
        p.write_text(text,encoding='utf8')
        assert run(p,'--key','0',rc=2)


def test_csv(tmp_path):
    p,q = (tmp_path / i for i in ('a.csv','b.csv'))
    p.write_text('单号,值\n0003,1\n03,2\n',encoding='utf-8-sig')
    q.write_text('值,单号\n2,03\n1,0003\n',encoding='utf8')
    args = [p,'--key','单号','--value','值','--observed',q]
    result = run(*args)
    assert result['equal_to_current'] == 2 and not result['findings']
    q.write_text('值,单号\n2,03\n1,03\n',encoding='utf8')
    assert '重复' in run(*args,rc=2)
    q.write_text('单号,单号\n03,03\n',encoding='utf8')
    assert '重复' in run(*args,rc=2)


def test_three_tables_originals_and_absence(tmp_path):
    old, new, obs = [tmp_path / name for name in ('旧 表.json', '本 表.json', '实 表.json')]
    old.write_text('[[1,0],[2,false],[3,null],[4,""],[6,3]]', encoding='utf8')
    new.write_text('[[3,null],[1,false],[4,""],[5,0],[6,3]]', encoding='utf8')
    obs.write_text('[[5,null],[2,0],[3,null],[1,false],[7,""],[6,0]]', encoding='utf8')
    args = [old,new,'--observed',obs,'--key','0','--value','1']
    expected = {1:{'old':0,'current':False,'observed':False},2:{'old':False,'observed':0},
                4:{'old':'','current':''},5:{'current':0,'observed':None},6:{'old':3,'current':3,'observed':0},7:{'observed':''}}
    for cli in (False, True):
        result = run(*args,'--brief',cli=cli,rc=1)
        assert result['compared_with_observations']==4 and result['equal_to_current']==2
        rows = result['findings']
        actual = {v['inputs']['0']:{s:rec['1'] for s,rec in v['results'].items()} for v in rows}
        assert json.dumps(actual,sort_keys=True)==json.dumps(expected,sort_keys=True)
        assert rows[0]['rows']=={'old':1,'current':2,'observed':4}
    assert run(*args,rc=1)['findings'][-1]['observed']=={'1':''}
    assert '--brief' in run(old,'--key','0','--brief',rc=2)


def test_brief_does_not_reveal_unselected_fields(tmp_path):
    a,b=tmp_path/'a.csv',tmp_path/'b.csv'
    a.write_text('号,组,值,备注\n01,1,0,private\n01,2,2,private',encoding='utf8')
    b.write_text('组,值,号,备注\n2,2,01,other\n1,,01,other',encoding='utf8')
    result = run(a,'--key','号','--key','组','--observed',b,'--value','值','--brief',rc=1)
    assert result['findings']==[dict(inputs={'号':'01','组':'1'}, rows=dict(current=1,observed=2),
                                     results={'current':{'值':'0'},'observed':{'值':''}})]
