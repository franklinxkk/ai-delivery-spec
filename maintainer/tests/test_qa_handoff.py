"""A test plan is not a run. Recheck old and new observations independently."""
from pathlib import Path
import json
import shutil
import subprocess

import pytest

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="requires Node.js")
KIT = Path(__file__).resolve().parents[2] / "examples" / "configuration-to-consumption.cjs"


def invoke(*args, status=0):
    p = subprocess.run([NODE, str(KIT), *map(str, args)], capture_output=True, encoding="utf-8")
    assert p.returncode == status, (p.stderr, p.stdout)
    return json.loads(p.stdout) if not p.stderr else p.stderr


def put(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8-sig")
    return path


def card():
    return dict(baseline="spec 3", scope={"§2": "single row"}, cases=[
        dict(name="one", covers=["§2"], steps="change A, read B", expected={"a": 0, "b": 7}),
        dict(name="two", covers=["§2"], steps="permission removed", expected={"denied": True}),
    ])


def setup_plan(d):
    spec = put(d / "a b.json", card())
    meta = invoke("--plan", spec, d / "交接.html")
    assert meta["counts"] == {"未执行": 2}
    return spec, dict(planHash=meta["planHash"], environment="qa", kind="browser", build="a")


def test_contrast_and_replay(tmp_path):
    spec, run = setup_plan(tmp_path)
    prior = put(tmp_path / "old", dict(run, results=[
        dict(name="one", actual={"a": False, "b": 6}),
        dict(name="two", blocked="missing target"),
    ]))
    a = dict(name="one", actual={"a": 0, "b": 7}, evidence="reopened #5")
    b = dict(name="two", actual={"denied": True}, evidence="audit 4")
    now = put(tmp_path / "new", dict(run, build="b", results=[b, a]))
    dest = tmp_path / "replay.html"
    out = invoke("--review", spec, now, dest, prior)
    assert out["counts"] == {"相符": 2}
    before = dest.read_bytes()
    assert "不符 → 相符" in before.decode() and "阻塞 → 相符" in before.decode()
    invoke("--review", spec, now, dest, status=2)
    assert dest.read_bytes() == before
    for index, rows in enumerate([[a], [dict(a, evidence=" ")], [dict(a, actual={"a": 0})], [
            dict(a, actual={"a": None})], [dict(a, actual={"b": 6})]]):
        put(now, dict(run, results=rows))
        out = invoke("--review", spec, now, tmp_path / f"{index}.html", status=1)
        assert out["counts"] == {"未执行": 1, ["相符","缺证","缺证","不符","不符"][index]: 1}


def test_no_silent_scope_or_context_switch(tmp_path):
    spec, run = setup_plan(tmp_path)
    row = dict(name="two", actual={"denied": True}, evidence="log")
    prior = put(tmp_path / "prior", dict(run, results=[row]))
    dest = tmp_path / "bad.html"
    for change in [dict(planHash="older"), dict(environment="prod"), dict(kind="handler"),
                   dict(results=[row, row]), dict(results=[dict(row, name="another")]),
                   dict(results=[dict(row, blocked="unknown")])]:
        now = put(tmp_path / "now", dict(dict(run, results=[row]), **change))
        invoke("--review", spec, now, dest, prior, status=2)
        assert not dest.exists()
    for field, value in [("covers", ["wrong"]), ("expected", {}), ("steps", ""), ("name", "two")]:
        task = card()
        task["cases"][0][field] = value
        invoke("--plan", put(spec, task), dest, status=2)
    plan = card()
    plan["scope"]["new"] = "<script>throw 3</script>"
    assert invoke("--plan", put(spec, plan), dest, status=1)["gaps"] == ["new"]
    assert "<script>throw 3" not in dest.read_text(encoding="utf-8")


def test_existing_adapter(tmp_path):
    adapter = tmp_path / "existing.cjs"
    adapter.write_text("""module.exports={subject:'v1',kind:'handler',scenarios:[
      {name:'ok',expected:0,observe:()=>0},
      {name:'split',expected:false,observe:()=>0},
      {name:'blocked',expected:[],observe:()=>{throw Error('missing')}}]};""", encoding="utf8")
    actual = invoke("--actual", adapter, status=1)
    assert [r["status"] for r in actual["results"]] == ["MATCH", "DIFFERENT", "UNOBSERVED"]



def test_snapshot_before_side_effects_and_distinguish_no_reading(tmp_path):
    adapter = tmp_path / "mutating.cjs"
    adapter.write_text("""const shared={v:5},limit={v:2};
    module.exports={subject:'v1',kind:'handler',scenarios:[
      {name:'first',expected:{v:5},observe(){limit.v=8;return shared}},
      {name:'second',expected:limit,observe(){shared.v=8;return {v:8}}},
      {name:'unread',expected:null,observe(){}},
      {name:'realNull',expected:null,observe(){return null}}]};""", encoding="utf8")
    rows = invoke("--actual", adapter, status=1)["results"]
    assert [r["status"] for r in rows] == ["MATCH", "DIFFERENT", "UNOBSERVED", "MATCH"]
    assert rows[0]["actual"] == {"v":5} and rows[1]["expected"] == {"v":2}
    invalid = tmp_path / "preflight.cjs"
    invalid.write_text("""require('node:fs').writeFileSync(__filename+'.loaded','loaded');
    module.exports={subject:'q',kind:'handler',scenarios:[
      {name:'avoid',expected:0,observe(){require('node:fs').writeFileSync(__filename+'.ran','ran');return 0}},
      {name:'absent',expected:undefined,observe(){}}]};""", encoding="utf8")
    usage = subprocess.run([NODE, str(KIT), "--help"], capture_output=True, encoding="utf-8", check=True)
    assert all(term in usage.stdout for term in ("--actual", "可信", "授权", "顶层代码", "校验"))
    invoke("--actual", invalid, status=2)
    assert (tmp_path / "preflight.cjs.loaded").read_text() == "loaded"
    assert not (tmp_path / "preflight.cjs.ran").exists()


def test_smoke_exposes_loss_even_with_full_plan(tmp_path):
    spec = card()
    spec["scope"]={"§2a":"edit","§2b":"revoked","§3":"later","§4":"wrong row"}
    spec["cases"][0]["covers"]=["§2a"]
    spec["cases"][1]["covers"]=["§2b"]
    spec["cases"].extend([
        dict(name="both", covers=["§2b", "§4"], steps="change user, recheck",expected={"hold":True}),
        dict(name="extra", covers=["§3"], steps="check", expected={"value":5})
    ])
    spec["smoke"] = dict(first=["one"], risks=["§2a","§2b","§4"])
    def run(label,status):
        return invoke("--plan",put(tmp_path/"demo",spec),tmp_path/(label+".html"),status=status)
    data = run("initial", 1)
    assert not data["gaps"] and data["smoke"]["gaps"] == ["§2b","§4"]
    assert data["smoke"]["suggest"] == [dict(name="both", adds=["§2b","§4"])]
    assert data["smoke"]["first"] == ["one"]
    spec["smoke"]["first"].append("both")
    assert run("covered", 0)["smoke"]["gaps"] == []
    spec["scope"]["§5"]="new"
    spec["smoke"]["risks"].append("§5")
    assert run("missing", 1)["smoke"]["missing"] == ["§5"]
    for idx,(key,items) in enumerate([("first",["ghost"]),("first",["one","one"]),("risks",["ghost"]),("risks",[])]):
        spec["smoke"]=dict(first=["one"],risks=["§2a"])
        spec["smoke"][key]=items
        run(str(idx),2)


def test_ordered_readings_do_not_guess_unknown_or_hide_early_failure(tmp_path):
    task=card()
    case=task["cases"][0]
    case.update(steps=["save-1","save-2","consume"],expected={"consume":2,"save-1":1,"save-2":2})
    plan=put(tmp_path/"plan",task)
    meta=invoke("--plan",plan,tmp_path/"first.html")
    ctx=dict(build="A",environment="desk",kind="browser",planHash=meta["planHash"])
    def result(key,values):
        return put(tmp_path/key,dict(ctx,results=[
            dict(name="one",actual=values,evidence="raw browser log"),
            dict(name="two",actual={"denied":True},evidence="proof")]))
    gap=result("gap",[["save-1",1],["consume",3]])
    early=result("early",[["save-1",0],["save-2",2],["consume",2]])
    ok=result("ok",[["save-1",1],["save-2",2],["consume",2]])
    page=tmp_path/"review.html"
    got=invoke("--review",plan,early,page,gap,status=1)
    assert got["counts"]=={"不符":1,"相符":1}
    html=page.read_text(encoding="utf8")
    assert "最早观察到不符　save-1" in html and "此前最后相符　save-1" in html
    assert "此前有缺测" in html and "最早观察到不符　consume" in html
    assert invoke("--review",plan,ok,tmp_path/"end.html",early)["counts"]=={"相符":2}
    partial=result("partial",[["save-1",1],["consume",2]])
    assert invoke("--review",plan,partial,tmp_path/"part.html",status=1)["counts"]["缺证"]==1
    for i,bad in enumerate([[["save-2",2],["save-1",1]], [["save-1",1],["save-1",2]],
                            [["other",2]],{"consume":2},[["save-1"]]]):
        invoke("--review",plan,result("bad",bad),tmp_path/f"bad{i}.html",status=2)
    case["steps"]=["save-1","save-1","consume"]
    invoke("--plan",put(plan,task),tmp_path/"dup.html",status=2)


def test_setup_is_an_observation_not_a_business_failure(tmp_path):
    task = card()
    task["cases"][0].update(steps=["owner", "balance", "after"], ready="balance",
                            expected={"after": 5, "balance": 7, "owner": "A"})
    task["smoke"] = {"first": ["one", "two"], "risks": ["§2"]}
    plan = put(tmp_path / "plan", task)
    meta = invoke("--plan", plan, tmp_path / "first.html")
    ctx = dict(planHash=meta["planHash"], environment="desk", kind="browser", build="A")
    def trial(name, entries, status=1, prior=None):
        path = put(tmp_path / name, dict(ctx, results=[
            dict(name="one", actual=entries, evidence="origin 2"),
            dict(name="two", actual={"denied": True}, evidence="origin 3")]))
        dest = tmp_path / (name + ".html")
        data = invoke("--review", plan, path, dest, *([prior] if prior else []), status=status)
        return data["smoke"]["unresolved"], dest.read_text(encoding="utf8")
    wrong = [["owner", "B"], ["balance", 7], ["after", 5]]
    for name, values in [("wrong", wrong), ("skipped", wrong[1:]),
                         ("zero", [["owner", "A"], ["balance", 0], ["after", 6]])]:
        issues, html = trial(name, values)
        assert issues == [dict(id="§2", name="one", reason="阻塞")]
        assert "起点未证实" in html and "origin 2" in html
    good = [["owner", "A"], ["balance", 7]]
    assert trial("partial", good)[0][0]["reason"] == "缺证"
    assert trial("diff", good + [["after", 6]])[0][0]["reason"] == "不符"
    issues, html = trial("ok", good + [["after", 5]], 0, tmp_path / "wrong")
    assert not issues and "阻塞 → 相符" in html
    for i, key in enumerate(["missing", "after", None]):
        task["cases"][0]["ready"] = key
        invoke("--plan", put(plan, task), tmp_path / f"bad{i}.html", status=2)


def test_unselected_and_unexecuted_do_not_vanish(tmp_path):
    task = card()
    task["scope"]["§3"] = "different rule"
    task["cases"][1]["covers"] = ["§3"]
    task["smoke"] = {"first": ["one"], "risks": ["§2", "§3"]}
    spec = put(tmp_path / "task", task)
    meta = invoke("--plan", spec, tmp_path / "first.html", status=1)
    run = put(tmp_path / "run", dict(planHash=meta["planHash"], build="v", environment="qa",
              kind="browser", results=[dict(name="two", actual={"denied": True}, evidence="real")]))
    result = invoke("--review", spec, run, tmp_path / "report.html", status=1)
    assert result["smoke"]["unresolved"] == [
        dict(id="§2", name="one", reason="未执行"), dict(id="§3", reason="未选")]


def shared():
    return dict(baseline="A", scope={"r":{"source":"§4","expected":{"read":18,"extra":0}}},
        cases=[dict(name=x,covers=["r"],steps="reopen "+x)for x in ("one","two")],
        smoke=dict(risks=["r"],first=["one"]))


def test_inherited_expected_cannot_be_skipped(tmp_path):
    spec = shared()
    spec["cases"][1]["expected"] = {"visible": True}
    p = put(tmp_path/"base",spec)
    h = invoke("--plan",p,tmp_path/"plan.html")["planHash"]
    for missing,extra,status in [(False,1,"不符"),(True,0,"缺证"),(False,0,"相符")]:
        a = {"read":18} if missing else {"read":18,"extra":extra}
        run = dict(planHash=h,build="B",environment="qa",kind="handler",results=[
            dict(name="one",actual=a,evidence="entry"),
            dict(name="two",actual={"read":18,"extra":0,"visible":True},evidence="desk")])
        out = tmp_path/(status+".html")
        result = invoke("--review",p,put(tmp_path/"data",run),out,status=int(status!="相符"))
        assert result["counts"][status]==(2 if status=="相符" else 1)
        assert ("§4" in out.read_text("utf8")) and ("[object Object]" not in out.read_text("utf8"))
        assert bool(result["smoke"]["unresolved"])==(status!="相符")


@pytest.mark.parametrize("key",["expected","source","local","order","other","unknown"])
def test_invalid_inheritance(tmp_path,key):
    a=shared()
    if key in ("expected","source"):del a["scope"]["r"][key]
    if key=="local":a["cases"][0]["expected"]={"extra":False}
    if key=="order":a["cases"][0]["steps"]=["read"]
    if key=="unknown":a["scope"]["r"]["source"]="未决"
    if key=="other":
        a["scope"]["x"]={"source":"§5","expected":{"read":19}}
        a["cases"][1]["covers"].append("x")
    invoke("--plan",put(tmp_path/"p",a),tmp_path/"out.html",status=2)


def test_carry_diff(tmp_path):
    a=shared()
    a["cases"][0].update(steps=["start","read","extra"],ready="start",expected={"start":3})
    b=json.loads(json.dumps(a))
    before=put(tmp_path/"old",a)
    b["baseline"]="B"
    b["cases"].append(dict(name="another",covers=["r"],steps="reopen"))
    ok=invoke("--carry",before,put(tmp_path/"extra",b))
    assert ok["before"]!=ok["after"] and not ok["needsReview"]
    b["smoke"]["first"]=["two"]
    b["scope"]["r"]["source"]="§7"
    b["cases"][0].pop("ready")
    del b["scope"]["r"]["expected"]["extra"]
    b["cases"][0]["steps"].remove("extra")
    b["cases"][1]["expected"]={"extra":0}
    diff=invoke("--carry",before,put(tmp_path/"new",b),status=1)
    assert diff["needsReview"] and not diff["gaps"]
    assert set(d["reason"]for d in diff["changes"])=={
        "原路径移出首批","原路径或准备条件有变化","原决定的共用预期缺失或变化","缺少原预期","出处或判据有变化"}
    assert not any(d["item"]=="two" and d["reason"]=="缺少原预期"for d in diff["changes"])


def test_legacy_digest_and_removals(tmp_path):
    import hashlib
    a=card()
    before=put(tmp_path/"old",a)
    h=invoke("--plan",before,tmp_path/"p.html")["planHash"]
    assert h==hashlib.sha256(json.dumps(a,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    a["cases"].pop()
    a["cases"][0]["expected"]["b"]=0
    r=invoke("--carry",before,put(tmp_path/"new",a),status=1)
    assert {c["item"]for c in r["changes"]}=={"one","two"}


def test_carry_ordered_and_legacy(tmp_path):
    a=shared()
    a["cases"][0]["steps"]=["read","extra"]
    a["scope"]["s"]="other"
    a["cases"][0]["covers"].append("s")
    p=put(tmp_path/"p",a)
    h=invoke("--plan",p,tmp_path/"plan.html")["planHash"]
    run=dict(planHash=h,build="1",kind="handler",environment="qa",results=[
        dict(name="one",actual=[["read",18],["extra",0]],evidence="trace")])
    assert invoke("--review",p,put(tmp_path/"r",run),tmp_path/"r.html",status=1)["counts"]=={"相符":1,"未执行":1}


def controls(path, plan, h):
    return put(path, {"planHash":h,"cases":[dict(name="one",source="policy 4",
        valid={"read":18,"extra":0,"active":True},faults={"extra":1})]})


def test_carry_positive_control_and_same_fault(tmp_path):
    a=shared()
    old=put(tmp_path/"old",a)
    h=invoke("--plan",old,tmp_path/"page.html")["planHash"]
    c=controls(tmp_path/"control",a,h)
    ok=invoke("--carry",old,old,c)
    assert ok["replay"]["results"][0]["status"]=="保留"
    assert ok["replay"]["withoutControls"]==["two"]
    a["cases"][0]["expected"]={"active":False}
    new=put(tmp_path/"new",a)
    assert not invoke("--carry",old,new)["needsReview"]
    verdict=invoke("--carry",old,new,c,status=1)["replay"]["results"][0]
    assert verdict["status"]=="误拒正常样本" and verdict["current"]["wrong"]==["active"]
    assert verdict["changedFieldRejected"]
    a["cases"][0]["expected"]={"other":True}
    assert invoke("--carry",old,put(new,a),c,status=1)["replay"]["results"][0]["status"]=="正常读数不足"
    a["cases"][0]["expected"]={"active":True}
    del a["scope"]["r"]["expected"]["extra"]
    a["cases"][1]["expected"]={"extra":0}
    assert invoke("--carry",old,put(new,a),c,status=1)["replay"]["results"][0]["status"]=="漏掉原错误"


@pytest.mark.parametrize("why",["digest","unseen","constant","no source","duplicate","extra","unknown"])
def test_controls_require_bound_independent_readings(tmp_path,why):
    a=shared()
    old=put(tmp_path/"old",a)
    h=invoke("--plan",old,tmp_path/"page.html")["planHash"]
    c=controls(tmp_path/"control",a,h)
    body=json.loads(c.read_text("utf-8-sig"))
    row=body["cases"][0]
    if why=="digest":body["planHash"]="fake"
    if why=="constant":row["faults"]["extra"]=0
    if why=="unseen":del row["valid"]["extra"]
    if why=="no source":row["source"]="未决"
    if why=="duplicate":body["cases"].append(row)
    if why=="extra":row["name"]="other"
    if why=="unknown":body["cases"]=[]
    invoke("--carry",old,old,put(c,body),status=2)


@pytest.mark.parametrize("why",["old","unproven","path","source","case","precondition"])
def test_control_does_not_transfer_unknown_or_replaced_path(tmp_path,why):
    a=shared()
    if why=="precondition":a["cases"][0].update(steps=["extra","read"],ready="extra")
    if why=="old":a["cases"][0]["expected"]={"active":False}
    if why=="unproven":del a["scope"]["r"]["expected"]["extra"]
    old=put(tmp_path/"old",a)
    h=invoke("--plan",old,tmp_path/"page.html")["planHash"]
    c=controls(tmp_path/"control",a,h)
    if why=="path":a["cases"][0]["steps"]="different"
    if why=="source":a["scope"]["r"]["source"]="changed"
    if why=="case":a["cases"].pop(0);a.pop("smoke")
    assert invoke("--carry",old,put(tmp_path/"new",a),c,status=1)["replay"]["results"][0]["status"]!="保留"


def test_append_preserves_plan_and_validates_combined_cases(tmp_path):
    a=shared()
    old=put(tmp_path/'原 计划',a)
    h=invoke('--plan',old,tmp_path/'old.html')['planHash']
    item=dict(a['cases'][0],name='另一个入口')
    patch=put(tmp_path/'增补',{'appendTo':h,'cases':[item]})
    result=invoke('--carry',old,patch)
    merged=result['mergedPlan']
    assert merged==dict(a,cases=[*a['cases'],item])
    assert result['after']!=h and not result['changes']
    assert json.loads(old.read_text('utf-8-sig'))==a
    new=put(tmp_path/'合并',merged)
    assert invoke('--plan',new,tmp_path/'new.html')['planHash']==result['after']
    invoke('--carry',new,patch,status=2)
    for bad in [{'appendTo':h,'cases':[]},{'appendTo':h,'cases':[a['cases'][0]]},
                {'appendTo':h,'cases':[item],'scope':{}},
                {'appendTo':h,'cases':[dict(item,covers=['unknown'])]},
                {'appendTo':h,'cases':[dict(item,expected={'extra':33})]}]:
        invoke('--carry',old,put(patch,bad),status=2)


def test_blind_input_and_control(tmp_path):
    a=card()
    given={"日期":"五月","已有":False}
    a["cases"][0].update(given=given, privateNote="omit me")
    one=put(tmp_path/"原计划",a)
    prompt=invoke("--brief",one)
    assert prompt["cases"][0]==dict(name="one",steps="change A, read B",given=given,observe=["a","b"])
    assert set(prompt)=={"planHash","cases"}
    h=prompt["planHash"]
    c=put(tmp_path/"control",dict(planHash=h,cases=[
        dict(name="one",source="order 22",valid={"a":0,"b":7},faults={"a":9},given=given)]))
    assert invoke("--carry",one,one,c)["replay"]["results"][0]["status"]=="保留"
    a["cases"][0]["given"]={**given,"已有":0}
    r=invoke("--carry",one,put(tmp_path/"新计划",a),c,status=1)
    assert r["changes"][0]["reason"]=="原输入变化"
    assert r["replay"]["results"][0]["status"]=="原输入变化"
    other=json.loads(c.read_text("utf-8-sig"))
    del other["cases"][0]["given"]
    assert invoke("--carry",one,one,put(c,other),status=1)["replay"]["results"][0]["status"]=="对照输入未证实"


@pytest.mark.parametrize("reported", [None,{"flag":False},{"flag":0},{"flag":False,"extra":3}])
def test_read_back_input_before_comparing(tmp_path,reported):
    a=card()
    a["cases"]=a["cases"][:1]
    a["cases"][0].update(given={"flag":False})
    one=put(tmp_path/"原计划",a)
    h=invoke("--brief",one)["planHash"]
    observed=dict(name="one",actual={"a":0,"b":7},evidence="reopen")
    if reported is not None:
        observed["given"]=reported
    run=dict(planHash=h,build="1",environment="lab",kind="review",results=[observed])
    target=tmp_path/"对照.html"
    ok=reported=={"flag":False} and reported["flag"] is False
    result=invoke("--review",one,put(tmp_path/"读数",run),target,status=0 if ok else 1)
    assert result["counts"]=={"相符" if ok else "阻塞":1}
    assert "原定输入" in target.read_text("utf8")


def test_forecasts_are_not_runs(tmp_path):
    a=card()
    a['cases'][0]['given']={"batch":2}
    spec=put(tmp_path/'报价计划.json',a)
    brief=invoke('--brief',spec)
    left,right=brief['cases']
    left.update(predict=dict(a=False,b=8))
    right.update(predict={'denied': True})
    draft=put(tmp_path/'独立核对 1',brief)
    start=invoke('--rehearse',spec,draft,status=1)
    assert start['results'][0]['end']==dict(status='有差异',fields=['a','b'])
    assert 'expected' not in str(start) and 'counts' not in start
    left['predict']={'a':0,'b':7}
    ok=put(tmp_path/'独立核对 2',brief)
    assert invoke('--rehearse',spec,draft,ok)['results'][0]['change']=='差异消除'
    invoke('--review',spec,ok,tmp_path/'结果.html',status=2)
    right['predict']['denied']=False
    result=invoke('--rehearse',spec,draft,put(ok,brief),status=1)
    assert result['results'][1]['change']=='原相符项丢失'
    assert result['results'][0]['change']=='差异消除'
    right['predict']['extra']=None
    del right['predict']['denied']
    assert set(invoke('--rehearse',spec,put(ok,brief),status=1)['results'][1]['end']['fields'])=={'extra','denied'}
    brief['cases'].pop()
    left['given']={'batch':3}
    r=invoke('--rehearse',spec,put(ok,brief),status=1)
    assert [v['end']['status'] for v in r['results']]==['输入不一致','未答']
    brief['cases'].append(left)
    invoke('--rehearse',spec,put(ok,brief),status=2)


@pytest.mark.parametrize('key',['actual','expected','fingerprint','other'])
def test_forecast_rejects_wrong_provenance(tmp_path,key):
    spec=put(tmp_path/'plan',card())
    q=invoke('--brief',spec)
    for c in q['cases']:c['predict']={'flag':1}
    if key=='fingerprint':q['planHash']='other'
    elif key=='other':q['cases'][0]['name']='other'
    else:q['cases'][0][key]={}
    invoke('--rehearse',spec,put(tmp_path/'answer',q),status=2)
