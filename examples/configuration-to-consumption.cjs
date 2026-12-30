'use strict';

// Optional, dependency-free model demonstration. Run with Node.js:
// node examples/configuration-to-consumption.cjs --demo
// All rules and data below are synthetic; this does not test a user's prototype.
const assert = require('node:assert/strict');
const copy = value => JSON.parse(JSON.stringify(value));

// JSON serialization models save/reopen, not disk durability or browser controls.
class DemoTask {
  constructor(fault) {
    this.fault = fault;
    this.saved = JSON.stringify({
      config: { renames: [], outputScope: 'retain', priority: ['A', 'B'] },
      output: [{ id: 'OLD', value: 11 }],
      watermark: 40
    });
  }

  reopen() { return JSON.parse(this.saved); }

  saveConfiguration(config) {
    const state = this.reopen();
    state.config = copy(config);
    this.saved = JSON.stringify(state);
  }

  mapAndCalculate(input) {
    const config = this.reopen().config;
    // An absent scope belongs to the legacy fixture and still means mapped-only.
    const retain = config.outputScope === 'retain' && this.fault !== 'drop-unmapped';
    const row = retain ? copy(input) : {};
    for (const { fieldId, name } of config.renames) {
      delete row[fieldId];
      row[name] = input[fieldId];
    }
    if (!Object.hasOwn(row, 'weight')) {
      return { ok: false, code: 'MISSING_WEIGHT', row };
    }
    if (Object.hasOwn(row, 'freight') && this.fault === 'reject-source-name') {
      return { ok: false, code: 'RESERVED_FIELD', row };
    }
    if (this.fault === 'overwrite-source-name') row.freight = row.weight * 2;
    return { ok: true, row, freight: row.weight * 2 };
  }

  combineAndCalculate(sources) {
    const config = this.reopen().config;
    const priority = this.fault === 'ignore-priority' ? ['A', 'B'] : config.priority;
    const byKey = new Map();
    for (const sourceId of priority) {
      for (const row of sources[sourceId]) {
        if (!byKey.has(row.id)) byKey.set(row.id, copy(row));
      }
    }
    return [...byKey.values()].map(row => ({ ...row, freight: row.weight * row.rate }));
  }

  adoptBatch(rows, nextWatermark, failAdoption = false) {
    const seen = new Set();
    const duplicate = rows.find(row => {
      if (seen.has(row.id)) return true;
      seen.add(row.id);
      return false;
    });
    if (duplicate) {
      if (this.fault === 'warn-but-write') this.commit(rows, nextWatermark);
      return { ok: false, code: 'DUPLICATE_KEY', key: duplicate.id,
        recovery: 'Correct the duplicate key in this batch and submit again.' };
    }
    if (failAdoption) {
      const state = this.reopen();
      if (this.fault === 'advance-on-failure') state.watermark = nextWatermark;
      if (this.fault === 'replace-on-failure') state.output = copy(rows);
      if (this.fault === 'advance-on-failure' || this.fault === 'replace-on-failure') {
        this.saved = JSON.stringify(state);
      }
      return { ok: false, code: 'OUTPUT_NOT_ADOPTED' };
    }
    this.commit(rows, nextWatermark);
    return { ok: true };
  }

  commit(rows, nextWatermark) {
    const state = this.reopen();
    state.output = copy(rows);
    state.watermark = nextWatermark;
    this.saved = JSON.stringify(state);
  }
}

// Decided fixture: app scope is sufficient; the former full-column condition
// was cancelled. Fixing the response wrapper must not bring that condition back.
function queryApplication(grant, structureChanged, fault) {
  if (!grant || (fault === 'revive-cancelled-rule' && !grant.allColumns)) {
    return { ok: false, status: 403, code: 'NO_APPLICATION_GRANT' };
  }
  if (structureChanged) {
    return { ok: false, status: fault === 'wrong-error-status' ? 422 : 409,
      code: 'STRUCTURE_CHANGED' };
  }
  const published = [{ q: 1, total: 10 }, { q: 2, total: 20 }, { q: 3, total: 30 }];
  const rows = published.filter(row => row.q >= grant.minimumQ)
    .map(row => Object.fromEntries(grant.columns.map(name => [name, row[name]])));
  return { ok: true, status: 200, rows };
}

// Expected values are literal answers derived from the declared fixture rules,
// never calculated by calling the implementation under test.
const scenarios = [
  {
    id: 'rename',
    label: 'Rename only: retained columns feed freight = 16; legacy scope stays unchanged',
    run(fault) {
      const task = new DemoTask(fault);
      const draft = task.reopen().config;
      draft.renames = [{ fieldId: 'device', name: 'asset_id' }];
      task.saveConfiguration(draft);
      draft.renames[0].name = 'unsaved_name';
      assert.deepEqual(task.reopen().config.renames,
        [{ fieldId: 'device', name: 'asset_id' }], 'reopen must read saved configuration');
      const input = { device: 'D1', weight: 8, region: 'north', freight: 99 };
      assert.deepEqual(task.mapAndCalculate(input), {
        ok: true, row: { asset_id: 'D1', weight: 8, region: 'north', freight: 99 }, freight: 16
      }, 'renaming one column must retain the others and feed the downstream calculation');
      const mappedOnly = task.reopen().config;
      mappedOnly.outputScope = 'mapped-only';
      task.saveConfiguration(mappedOnly);
      assert.deepEqual(task.mapAndCalculate(input), {
        ok: false, code: 'MISSING_WEIGHT', row: { asset_id: 'D1' }
      }, 'explicitly removing weight must reject its consumer');
      mappedOnly.outputScope = 'retain';
      task.saveConfiguration(mappedOnly);
      assert.equal(task.mapAndCalculate(input).freight, 16, 'restoring scope must restore consumption');
      delete mappedOnly.outputScope;
      task.saveConfiguration(mappedOnly);
      assert.deepEqual(task.mapAndCalculate(input), {
        ok: false, code: 'MISSING_WEIGHT', row: { asset_id: 'D1' }
      }, 'a new default must not silently migrate the legacy fixture');
    }
  },
  {
    id: 'priority',
    label: 'Different source values: priority A/B gives 16; B/A gives 40',
    run(fault) {
      const task = new DemoTask(fault);
      const sources = {
        A: [{ id: 'D1', weight: 8, rate: 2 }],
        B: [{ id: 'D1', weight: 8, rate: 5 }]
      };
      assert.deepEqual(task.combineAndCalculate(sources),
        [{ id: 'D1', weight: 8, rate: 2, freight: 16 }], 'A must win before the change');
      const draft = task.reopen().config;
      draft.priority = ['B', 'A'];
      task.saveConfiguration(draft);
      assert.deepEqual(task.reopen().config.priority, ['B', 'A']);
      assert.deepEqual(task.combineAndCalculate(sources),
        [{ id: 'D1', weight: 8, rate: 5, freight: 40 }], 'saved priority must change the actual consumer result');
    }
  },
  {
    id: 'duplicate',
    label: 'Duplicate key: reject with no write, then corrected batch is adopted',
    run(fault) {
      const task = new DemoTask(fault);
      const before = task.reopen();
      const response = task.adoptBatch([{ id: 'D1', value: 3 }, { id: 'D1', value: 4 }], 42);
      assert.deepEqual(response, { ok: false, code: 'DUPLICATE_KEY', key: 'D1',
        recovery: 'Correct the duplicate key in this batch and submit again.' });
      assert.deepEqual(task.reopen(), before, 'a rejection message must also prevent every write');
      assert.deepEqual(task.adoptBatch([{ id: 'D1', value: 3 }, { id: 'D2', value: 4 }], 42), { ok: true });
      assert.deepEqual(task.reopen().output, [{ id: 'D1', value: 3 }, { id: 'D2', value: 4 }]);
      assert.equal(task.reopen().watermark, 42);
    }
  },
  {
    id: 'failure',
    label: 'Adoption failure: existing output OLD=11 and nonzero watermark 40 survive; retry succeeds',
    run(fault) {
      const task = new DemoTask(fault);
      assert.deepEqual(task.adoptBatch([{ id: 'D1', value: 99 }], 42, true),
        { ok: false, code: 'OUTPUT_NOT_ADOPTED' });
      assert.deepEqual({ output: task.reopen().output, watermark: task.reopen().watermark }, {
        output: [{ id: 'OLD', value: 11 }], watermark: 40
      }, 'failure must neither replace existing output nor advance the established watermark');
      assert.deepEqual(task.adoptBatch([{ id: 'D1', value: 99 }], 42), { ok: true });
      assert.deepEqual(task.reopen().output, [{ id: 'D1', value: 99 }]);
      assert.equal(task.reopen().watermark, 42);
    }
  },
  {
    id: 'decided-rule',
    label: 'Decided-rule repair: total-only grant works; structure error stays 409; no grant stays 403',
    run(fault) {
      const grant = { minimumQ: 2, columns: ['total'] };
      const legal = { ok: true, status: 200, rows: [{ total: 20 }, { total: 30 }] };
      assert.deepEqual(queryApplication(grant, false, fault), legal,
        'repair must preserve the legal path without reviving the cancelled full-column restriction');
      assert.deepEqual(queryApplication(grant, true, fault),
        { ok: false, status: 409, code: 'STRUCTURE_CHANGED' }, 'final response must follow the decided error contract');
      assert.deepEqual(queryApplication(grant, false, fault), legal, 'legal query must recover after the structure is corrected');
      assert.deepEqual(queryApplication(null, false, fault),
        { ok: false, status: 403, code: 'NO_APPLICATION_GRANT' }, 'the active application grant rule still applies');
    }
  }
];

const faults = [
  ['rename', 'drop-unmapped'],
  ['rename', 'overwrite-source-name'],
  ['rename', 'reject-source-name'],
  ['priority', 'ignore-priority'],
  ['duplicate', 'warn-but-write'],
  ['failure', 'advance-on-failure'],
  ['failure', 'replace-on-failure'],
  ['decided-rule', 'wrong-error-status'],
  ['decided-rule', 'revive-cancelled-rule']
];

function runDemo() {
let failed = 0;
let passed = 0;
let detected = 0;
for (const scenario of scenarios) {
  try {
    scenario.run();
    passed++;
    console.log(`PASS ${scenario.id}: ${scenario.label}`);
  } catch (error) {
    failed++;
    console.error(`FAIL ${scenario.id}: ${error.stack}`);
  }
}
for (const [id, fault] of faults) {
  try {
    scenarios.find(scenario => scenario.id === id).run(fault);
    failed++;
    console.error(`MISSED ${fault}: the faulty implementation passed`);
  } catch (error) {
    if (!(error instanceof assert.AssertionError)) {
      failed++;
      console.error(`ERROR ${fault}: ${error.stack}`);
      continue;
    }
    detected++;
    console.log(`DETECTED ${fault}: ${error.message.split('\n')[0]}`);
    console.log(`  actual=${JSON.stringify(error.actual)} expected=${JSON.stringify(error.expected)}`);
  }
}
console.log(`Result: ${passed}/${scenarios.length} normal scenarios passed; ${detected}/${faults.length} controlled faults detected.`);
console.log('Boundary: synthetic handler/model assertions only; no browser, real API, durable storage, or user-system acceptance.');
process.exitCode = failed ? 1 : 0;

}

// This adapter calls the current artifact; unlike runDemo it does not instantiate
// DemoTask. The caller derives expected values from its own authorized requirement.
async function runActual(adapter) {
  if (!adapter || !adapter.subject || !['browser','handler'].includes(adapter.kind)
      || !Array.isArray(adapter.scenarios) || !adapter.scenarios.length) {
    throw new Error('Adapter needs subject, kind (browser/handler), and nonempty scenarios');
  }
  // Freeze all expectations before the first action, and each reading before the next action.
  const {subject,kind}=adapter;
  const work=adapter.scenarios.map(s=>{
    if (!s || !s.name || typeof s.observe!=='function' || !Object.hasOwn(s,'expected') || s.expected===undefined)
      throw new Error('Each scenario needs name, expected, and observe()');
    return {name:s.name,expected:structuredClone(s.expected),observe:s.observe.bind(s)};
  });
  let failed=0;const results=[];
  for (const {name,expected,observe} of work) {
    let actual;
    try {
      actual=structuredClone(await observe());
      if (actual===undefined) throw new Error('No observation returned');
    } catch (error) {
      failed++;results.push({name,status:'UNOBSERVED',message:error?.message||String(error)});continue;
    }
    if (same(actual,expected)) results.push({name,status:'MATCH',actual});
    else {failed++;results.push({name,status:'DIFFERENT',expected,actual});}
  }
  return {scope:'project-adapter',subject,kind,results,failed,
    boundary:'Only the observations returned by this adapter; no inferred production acceptance.'};
}
// Optional offline companion to the adapter. No code is loaded from plan or run files.
const {isDeepStrictEqual: same} = require('node:util');
const fields = o => o && typeof o==='object' && !Array.isArray(o) && Object.keys(o).length>0;
const text = s => typeof s==='string' && s.trim()!=='';
function requireValue(ok, reason) { if (!ok) throw new Error(reason); }

// Only the links supplied in the plan are known here. Never promote a suggestion to executed coverage.
function inspectSmoke(plan, covered, names) {
  if (!Object.hasOwn(plan,'smoke')) return;
  const {risks,first}=plan.smoke||{};
  for(const [list,known,label] of [[risks,covered,'风险'],[first,names,'首批用例']]) {
    requireValue(Array.isArray(list)&&new Set(list).size===list.length, label+'应为无重复的列表');
    for(const item of list) requireValue(known.has(item),label+'未在计划中定义 '+item);
  }
  requireValue(risks.length,'请列出本次不能漏的风险');
  const selected=new Set(first);
  const gaps=risks.filter(k=>!covered.get(k).some(n=>selected.has(n)));
  const remaining=new Set(gaps),suggest=[];
  // Give the first uncovered loss priority. Prefer a candidate that also checks other open losses.
  const byName=new Map(plan.cases.map(c=>[c.name,c.covers]));
  for (const id of gaps) {
    if (!remaining.has(id)) continue;
    let best;
    for (const name of covered.get(id)) {
      const adds=byName.get(name).filter(k=>remaining.has(k));
      if (!best||adds.length>best.adds.length) best={name,adds};
    }
    if (best) {
      suggest.push(best);
      for (const k of best.adds) remaining.delete(k);
    }
  }
  return {risks,first,gaps,suggest,missing:[...remaining]};
}

// Ordered checkpoints are opt-in. Do not infer chronology from JSON object member order.
function checkpoints(c, value) {
  const entries=new Map();
  requireValue(Array.isArray(value),c.name+' 需要按实际发生次序给出 [检查点, 值] 列表');
  let prev=-1;
  for(const pair of value) {
    requireValue(Array.isArray(pair)&&pair.length===2,c.name+' 应为 [检查点, 值]');
    const i=c.steps.indexOf(pair[0]);
    requireValue(i>prev,c.name+' 检查点未知、重复或乱序，请核实原记录 '+pair[0]);
    prev=i;
    entries.set(pair[0],pair[1]);
  }
  return Object.fromEntries(entries);
}
function locate(keys, actual, expected) {
  let last='',open=false;
  for(const k of keys) {
    if (!Object.hasOwn(actual,k)) { open=true;continue; }
    if (!same(actual[k],expected[k])) {
      return '最早观察到不符　'+k+'\n此前最后相符　'+(last||'未取得')+
        (open?'\n此前有缺测，无法断定从这一步开始':'')+
        '\n预期 '+JSON.stringify(expected[k])+'　实测 '+JSON.stringify(actual[k]);
    }
    last=k;
  }
  return '';
}

// Resolve each declared branch once. Hash the original plan so existing run files keep their identity.
function materialize(input) {
  const sources=new Map(), obligations=new Map();
  for (const [id,v] of Object.entries(input.scope)) {
    const source=text(v)?v:v?.source;
    requireValue(text(id)&&text(source),'每个范围条目都需定位和判据。');
    sources.set(id,source);
    if (text(v)) continue;
    requireValue(fields(v)&&Object.keys(v).length===2&&fields(v.expected)&&
      Object.keys(v.expected).every(text)&&! /^(?:待定|未决|待确认|unknown|tbd)$/i.test(source.trim()),
      id+' 需要具体 source 和非空 expected。未定分支保留待问，不能自动判定');
    obligations.set(id,v.expected);
  }
  const cases=input.cases.map(c=>{
    if (!c || !Array.isArray(c.covers)) return c;
    const inherited=c.covers.filter(k=>obligations.has(k));
    if (!inherited.length) return c;
    requireValue(!Object.hasOwn(c,'expected')||fields(c.expected),c.name+' 附加预期必须为非空对象');
    const facts=new Map(Object.entries(c.expected||{}));
    for (const id of inherited) {
      for (const [k,v] of Object.entries(obligations.get(id))) {
        requireValue(!facts.has(k)||same(facts.get(k),v),
          c.name+' 在「'+k+'」与 '+id+' 冲突，请核对适用分支与来源');
        facts.set(k,v);
      }
    }
    return {...c,expected:Object.fromEntries(facts)};
  });
  return {...input,scope:Object.fromEntries(sources),cases};
}

// Compare the original decision and the exact path separately. A match elsewhere cannot discharge a missing check.
// A check must accept a known legal observation before its rejection of a fault means anything.
// A control covers exactly one old path. Never migrate a previous execution receipt.
function inputDifference(plan,observation) {
  if (same(plan.given,observation.given)) return '';
  const before=plan.given||{}, actual=observation.given||{};
  const keys=new Set([...Object.keys(before),...Object.keys(actual)]);
  const diff=[...keys].filter(k=>!Object.hasOwn(before,k)||!Object.hasOwn(actual,k)||
    !same(before[k],actual[k]));
  return '起点未证实　'+(diff.join('、')||'given')+'。请按原样本核实实际输入，勿直接复制计划值。';
}

function replayControls(old,next,controls) {
  requireValue(fields(controls)&&controls.planHash===old.planHash&&
    Array.isArray(controls.cases)&&controls.cases.length,
    '对照需绑定旧计划 planHash，并提供非空 cases');
  const index=report=>new Map(report.rows.map(r=>[r.name,r]));
  const prior=index(old), current=index(next), seen=new Set(), results=[];
  function mismatch(row,valid) {
    const wrong=[],unknown=[];
    for (const [key,expected] of Object.entries(row.expected)) {
      if (!Object.hasOwn(valid,key)) unknown.push(key);
      else if (!same(expected,valid[key])) wrong.push(key);
    }
    return {wrong,unknown};
  }
  for (const c of controls.cases) {
    const prev=prior.get(c?.name), after=current.get(c?.name);
    requireValue(prev&&!seen.has(c.name)&&text(c.source)&&
      !/^(?:未知|未决|待定|待确认|unknown|tbd)$/i.test(c.source.trim())&&fields(c.valid)&&fields(c.faults),
      '原例缺失、重复或缺少来源 source、合法读数 valid、单项错误 faults。请核对 '+(c?.name||'原用例名'));
    seen.add(c.name);
    const before=mismatch(prev,c.valid);
    const now=after&&mismatch(after,c.valid);
    for (const [key,bad] of Object.entries(c.faults)) {
      requireValue(text(key)&&Object.hasOwn(c.valid,key)&&!same(bad,c.valid[key]),
        c.name+' 的错误必须改变一个已有读数，请核对 '+key);
      const altered={...c.valid,[key]:bad};
      const caught=row=>row && mismatch(row,altered).wrong.includes(key);
      let status='保留';
      if (before.wrong.length||before.unknown.length||!caught(prev)) status='原例未证实';
      else if (inputDifference(prev,c)) status='对照输入未证实';
      else if (prev.ready && prev.steps.indexOf(key)<=prev.steps.indexOf(prev.ready)) status='属于准备条件';
      else if (!after) status='原例未带入';
      else if (inputDifference(prev,after)) status='原输入变化';
      else if (!same(prev.steps,after.steps)||prev.ready!==after.ready||
          prev.covers.some(id=>!after.covers.includes(id)||old.scope[id]!==next.scope[id])) status='路径或依据变化';
      else if (now.wrong.length) status='误拒正常样本';
      else if (!caught(after)) status='漏掉原错误';
      else if (now.unknown.length) status='正常读数不足';
      // With the clean vector accepted, replacing just key by bad must fail precisely there.
      results.push({name:c.name,source:c.source,field:key,valid:c.valid[key],fault:bad,status,
        previous:before,current:now||null,changedFieldRejected:!!caught(after)});
    }
  }
  return {results,withoutControls:old.rows.filter(x=>!seen.has(x.name)).map(x=>x.name),
    needsReview:results.some(x=>x.status!=='保留')};
}

function comparePlans(oldPlan,newPlan,controls) {
  const old=reviewPlan(oldPlan);
  // An additive handoff inherits declarations, never prior observations or approval.
  const adding=newPlan!=null && Object.hasOwn(newPlan,'appendTo');
  if (adding) {
    requireValue(fields(newPlan)&&Object.keys(newPlan).length===2&&
      newPlan.appendTo===old.planHash&&Object.hasOwn(newPlan,'cases')&&
      Array.isArray(newPlan.cases)&&newPlan.cases.length,
      '只补用例时请核对 appendTo 与当前 planHash，只提交非空 cases。改决定或旧例请用完整计划。');
    newPlan={...oldPlan,cases:[...oldPlan.cases,...newPlan.cases]};
  }
  const next=reviewPlan(newPlan);
  const changes=[];
  function flag(item,reason,field) { changes.push({item,reason,field}); }
  for (const [id,source] of Object.entries(old.scope)) {
    if (!Object.hasOwn(next.scope,id)) {flag(id,'原判据未带入');continue;}
    if (source!==next.scope[id]) flag(id,'出处或判据有变化');
    const prev=oldPlan.scope[id].expected;
    for (const [k,v] of Object.entries(prev||{})) {
      const now=newPlan.scope[id].expected;
      if (!now || !Object.hasOwn(now,k) || !same(now[k],v)) flag(id,'原决定的共用预期缺失或变化',k);
    }
  }
  const byName=new Map(next.rows.map(r=>[r.name,r]));
  for (const row of old.rows) {
    const other=byName.get(row.name);
    if (!other) {flag(row.name,'原用例未带入或已改名');continue;}
    for (const id of row.covers) if (!other.covers.includes(id)) flag(row.name,'失去原判据关联',id);
    if (inputDifference(row,other)) flag(row.name,'原输入变化',inputDifference(row,other));
    if (!same(row.steps,other.steps)||row.ready!==other.ready) flag(row.name,'原路径或准备条件有变化');
    for (const [k,v] of Object.entries(row.expected)) {
      if (!Object.hasOwn(other.expected,k)) flag(row.name,'缺少原预期',k);
      else if (!same(v,other.expected[k])) flag(row.name,'原预期有变化',k);
    }
  }
  for (const id of old.smoke?.risks||[]) if (!next.smoke?.risks.includes(id)) flag(id,'移出首批风险');
  for (const name of old.smoke?.first||[]) if (!next.smoke?.first.includes(name)) flag(name,'原路径移出首批');
  const replay=controls===undefined?undefined:replayControls(old,next,controls);
  return {before:old.planHash,after:next.planHash,changes,replay,...(adding?{mergedPlan:newPlan}:{}),
    previousGaps:old.gaps,previousSmokeGaps:old.smoke?.gaps||[],gaps:next.gaps,smokeGaps:next.smoke?.gaps||[],
    needsReview:!!changes.length||next.needsReview||!!replay?.needsReview,
    boundary:replay?'只核给出的单项错误和正常对照。未提供的路径未验，差异回查决定，不继承运行结果。':'只比对计划声明。差异回到原决定和生效范围复核，不继承实测结果。'};
}

function reviewPlan(plan, current, prior) {
  requireValue(fields(plan) && text(plan.baseline) && fields(plan.scope) && Array.isArray(plan.cases),
    '计划需要 baseline、scope 和 cases。');
  const original=plan;
  plan=materialize(original);
  const covered=new Map();
  for (const id of Object.keys(plan.scope)) {
    covered.set(id,[]);
  }
  const names=new Set();
  for (const c of plan.cases) {
    requireValue(c && text(c.name) && !names.has(c.name) && fields(c.expected) &&
      Array.isArray(c.covers) && c.covers.length && new Set(c.covers).size===c.covers.length,
      '用例须有唯一 name、steps、非空 expected 对象和 covers 数组。请查 '+(c?.name||'空名称'));
    if (Object.hasOwn(c,'given')) {
      requireValue(fields(c.given)&&Object.keys(c.given).every(text),
        c.name+' 的 given 应列明能区分本例的输入，未启用输入核对时省略该项。');
    }
    if (Array.isArray(c.steps)) {
      requireValue(c.steps.length===Object.keys(c.expected).length&&
        new Set(c.steps).size===c.steps.length&&c.steps.every(k=>text(k)&&Object.hasOwn(c.expected,k)),
        c.name+' 每次动作应有唯一检查点，且与各项预期一一对应');
    } else requireValue(text(c.steps),c.name+' 缺操作步骤');
    if (Object.hasOwn(c,'ready')) {
      requireValue(Array.isArray(c.steps) && c.steps.includes(c.ready) && c.ready!==c.steps.at(-1),
        c.name+' 的 ready 应指向最后一个准备检查点，之后须有业务判断。');
    }
    names.add(c.name);
    for (const id of c.covers) {
      requireValue(covered.has(id),c.name+' 关联未列入范围的判据 '+id);
      covered.get(id).push(c.name);
    }
  }
  const smoke=inspectSmoke(plan,covered,names);
  const planHash=require('node:crypto').createHash('sha256').update(JSON.stringify(original)).digest('hex');
  function assess(run) {
    requireValue(fields(run) && run.planHash===planHash && text(run.build) && text(run.environment)
      && text(run.kind) && Array.isArray(run.results),
      '核对计划指纹、构建 build、环境 environment、层级 kind 和 results。预期或范围改变须另立计划。');
    const rows=new Map();
    for (const row of run.results) {
      requireValue(row && names.has(row.name) && !rows.has(row.name),'重复或未知的观测对象 '+row?.name);
      const blocked=Object.hasOwn(row,'blocked');
      requireValue(blocked ? text(row.blocked) && !Object.hasOwn(row,'actual') : Object.hasOwn(row,'actual'),
        row.name+' 需给出实际观测对象 actual 或阻塞原因 blocked，不能同时提供。');
      rows.set(row.name,row);
    }
    return plan.cases.map(c=>{
      const r=rows.get(c.name);
      if(!r) return {status:'未执行'};
      if('blocked' in r) return {status:'阻塞',reason:r.blocked};
      if (Object.hasOwn(c,'given') && inputDifference(c,r)) {
        return {status:'阻塞',reason:inputDifference(c,r),observedGiven:r.given,
          evidence:text(r.evidence)?r.evidence:''};
      }
      const ordered=Array.isArray(c.steps);
      const actual=ordered ? checkpoints(c,r.actual) : r.actual;
      requireValue(ordered||fields(actual),c.name+' 缺少观测对象');
      const missing=[],different=[];
      for (const [k,v] of Object.entries(c.expected)) {
        if(!Object.hasOwn(actual,k)) missing.push(k);
        else if(!same(v,actual[k])) different.push(k);
      }
      const evidence=text(r.evidence)?r.evidence:'';
      // A wrong starting object cannot establish a failure of the target operation.
      if (Object.hasOwn(c,'ready')) {
        const prep=c.steps.slice(0,c.steps.indexOf(c.ready)+1);
        const failed=prep.find(k=>missing.includes(k)||different.includes(k));
        if (failed) return {status:'阻塞',actual,evidence,different,missing,
          reason:'起点未证实　'+failed+'，'+(missing.includes(failed)?'缺读数':'初值不符')+'。先复核样本，后续读数不作目标业务结论。'};
      }
      return {status:different.length?'不符':missing.length||!evidence?'缺证':'相符',
        actual,evidence,different,missing,location:ordered?locate(c.steps,actual,c.expected):''};
    });
  }
  const now=current===undefined ? null : assess(current);
  const before=prior===undefined ? null : assess(prior);
  if(before) requireValue(now && current.environment===prior.environment && current.kind===prior.kind,
    '环境或执行层级不同，分别核对，不能直接给出修复对照。');
  const rows=plan.cases.map((c,i)=>{
    const r=now ? now[i] : {status:'未执行'};
    const sources=c.covers.map(k=>k+' · '+plan.scope[k]);
    if(!before) return {...c,sources,...r};
    const old=before[i];
    return {...c,sources,...r,prior:old,change:old.status+' → '+r.status};
  });
  if (smoke && now) {
    // Keep failed and unfinished first-batch checks visible even if another case matches.
    const selected=new Set(smoke.first);
    smoke.unresolved=smoke.risks.flatMap(id=>{
      const checks=rows.filter(r=>selected.has(r.name)&&r.covers.includes(id));
      if (!checks.length) return [{id,reason:'未选'}];
      return checks.filter(r=>r.status!=='相符').map(r=>({id,name:r.name,reason:r.status}));
    });
  }
  const gaps=[...covered].filter(([,xs])=>!xs.length).map(([id])=>id);
  const meta=x=>x && {build:x.build,environment:x.environment,kind:x.kind};
  const counts={};
  for(const r of rows) counts[r.status]=(counts[r.status]||0)+1;
  return {baseline:plan.baseline,scope:plan.scope,planHash,current:meta(current),prior:meta(prior),
    counts,gaps,rows,smoke,needsReview:gaps.length>0 || Boolean(smoke?.gaps.length) || Boolean(now && rows.some(r=>r.status!=='相符'))};
}

function reviewPage(report) {
  const esc=s=>String(s).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
  const val=x=>Object.entries(x).map(([k,v])=>esc(k)+'　'+
    esc(v===true?'是':v===false?'否':v===null?'空值':JSON.stringify(v))).join('\n');
  const ref=m=>esc(refPlain(m));
  function evidence(r) {
    if(r.reason) return '阻塞依据　'+esc(r.reason)+(r.observedGiven?' 实际输入<pre>'+esc(JSON.stringify(r.observedGiven))+'</pre>':'')+(r.actual?'<pre>'+val(r.actual)+'</pre>'+esc(r.evidence||'未附证据位置'):'');
    if(!r.actual) return '未取得实际结果';
    return (r.location?'<strong>'+esc(r.location)+'</strong>':'')+'<pre>'+val(r.actual)+'</pre>'+esc([r.different.length?'不符　'+r.different.join('、'):'',
      r.missing.length?'未观察　'+r.missing.join('、'):'',r.evidence||'未附证据位置'].filter(Boolean).join('\n'));
  }
  const smoke=report.smoke;
  const first=new Set(smoke?.first);
  const head=smoke?'<section><h2>首批查漏 · 按计划关联</h2>'+
    '原选 '+first.size+' 条，仍漏 '+smoke.gaps.length+' 项。'+
    (smoke.gaps.length?'<ul>'+smoke.gaps.map(k=>'<li>'+esc(k+' · '+report.scope[k])+'</li>').join('')+'</ul>':'')+
    smoke.suggest.map(x=>'<div>候选补测　'+esc(x.name+' → '+x.adds.join('、'))+'</div>').join('')+
    (smoke.missing.length?'<div>还需设计　'+esc(smoke.missing.join('、'))+'</div>':'')+
    (smoke.unresolved?'<h2>首批实测仍需复核</h2>'+
      (smoke.unresolved.length?'<ul>'+smoke.unresolved.map(x=>'<li>'+esc([x.id,report.scope[x.id],x.name,x.reason].filter(Boolean).join(' · '))+'</li>').join('')+'</ul>':
        '首批关联行均相符。仍须核对起点、断言与原证据。'):'')+
    '<small>候选未计入首批。逐项核对输入和断言确实能揭露该错误。</small></section>':'';
  const cases=report.rows.map(r=>{
    const steps=Array.isArray(r.steps)?r.steps.map(k=>k===r.ready?k+'（到此核实起点）':k).join(' → '):r.steps;
    const prompt=['依据 '+report.baseline+' '+r.sources.join(' / '),r.name,steps,r.given?'核实输入 '+JSON.stringify(r.given):'',
      '独立预期 '+JSON.stringify(r.expected),'在已授权测试环境从入口备好并读回起点，试跑原单，逐次留证。用实际卡点修订做法，保留原判据，换会话复跑。指出最后相符和最早可证偏差，缺测处给下一步。',
      r.location||'',r.prior?.location?'前轮 '+r.prior.location:'',
      report.current?'本轮 '+refPlain(report.current)+' '+r.status+' '+(r.evidence||r.reason||''):'',
      r.prior?'保留前轮 '+refPlain(report.prior)+' 的证据，复查原路径和相邻分支。':''].filter(Boolean).join('\n');
    return '<article data-first="'+(first.has(r.name)?1:0)+'" data-state="'+r.status+'"><b>'+esc(r.change||r.status)+'</b><h2>'+(first.has(r.name)?'首批 '+(smoke.first.indexOf(r.name)+1)+' · ':'')+esc(r.name)+'</h2>'+
      '<small>'+esc(r.sources.join(' / '))+'</small><p>'+esc(steps)+'</p>'+(r.given?'原定输入<pre>'+val(r.given)+'</pre>':'')+'<div class="pair"><section>验收预期<pre>'+val(r.expected)+'</pre></section>'+
      (r.prior?'<section>前轮 · '+esc(r.prior.status)+'<br>'+evidence(r.prior)+'</section>':'')+
      '<section>本轮 · '+esc(r.status)+'<br>'+evidence(r)+'</section></div>'+
      '<details><summary>交给测试助手</summary><pre>'+esc(prompt)+'</pre></details></article>';
  }).join('');
  function refPlain(m){return [m.build,m.environment,m.kind].join(' · ');}
  const gaps=report.gaps.map(k=>'<li>'+esc(k+' · '+report.scope[k])+'</li>').join('');
  return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>测试交接与复查</title>'+
    '<style>*{box-sizing:border-box}body{max-width:1050px;margin:auto;padding:1.3rem;background:#f2f6f6;color:#183638;font:16px/1.65 system-ui;overflow-wrap:anywhere}h1{font-size:1.55rem}h2{font-size:1.12rem;margin:0}small{color:#455e62}article,header{background:white;border:1px solid #d4e3df;margin:1em auto;padding:1.1em;border-radius:9px}b{float:right;color:#995117}article[data-state="相符"] b{color:#026455}article[data-state="不符"] b,strong,li{color:#ad342b}.pair{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(225px,100%),1fr))}section{white-space:pre-line;background:#eef5f2;padding:12px;min-width:0}pre{font:inherit;white-space:pre-wrap;margin:.35rem 0}input,select{padding:10px;border:1px solid #849998;font:inherit;max-width:100%}summary{color:#05645d;cursor:pointer;margin-top:10px}</style>'+
    '<header><h1>测试交接与复查</h1>'+esc(report.baseline)+'<br>'+
    (report.prior?'前轮　'+ref(report.prior)+'<br>':'')+(report.current?'本轮　'+ref(report.current):'用例设计 · 尚未执行')+
    '<p>范围 '+Object.keys(report.scope).length+' 项　用例 '+report.rows.length+' 条　未关联 '+report.gaps.length+' 项</p>'+
    (gaps?'<ul>'+gaps+'</ul>':'')+'<p>'+Object.entries(report.counts).map(([k,v])=>k+' '+v).join('　')+
    '</p><small>按输入比对，关联不证明完整，证据位置未核真。需独立判定业务是否通过。<br>计划指纹 '+report.planHash+'</small></header>'+head+
    (smoke?'<label><input type="checkbox" id="only"> 只看首批</label> ':'')+
    '<input id="q" aria-label="查找用例" placeholder="按业务词或出处查找"> <select id="state" aria-label="本轮结果"><option value="">全部结果</option>'+
    Object.keys(report.counts).map(k=>'<option>'+k+'</option>').join('')+'</select> <span id="count"></span>'+cases+
    '<script>const q=document.querySelector("#q"),s=document.querySelector("#state"),only=document.querySelector("#only");if(only)only.onchange=filter;function filter(){let n=0;for(const a of document.querySelectorAll("article")){a.hidden=!!(only&&only.checked&&a.dataset.first!=="1")||!!(s.value&&a.dataset.state!==s.value)||!a.textContent.toLowerCase().includes(q.value.trim().toLowerCase());if(!a.hidden)n++}document.querySelector("#count").textContent=n+" 条"}q.oninput=s.onchange=filter;filter()</script></html>';
}
// Forecasts are answers to a brief. Never promote a forecast to an execution receipt.
function rehearse(plan,first,revision) {
  const {planHash,rows,gaps,smoke}=reviewPlan(plan);
  const known=new Map(rows.map(r=>[r.name,r]));
  function index(reply) {
    requireValue(fields(reply)&&reply.planHash===planHash&&Array.isArray(reply.cases),
      '请核对题面的 planHash 和 cases。改过判据或输入须重新出题。');
    const byName=new Map();
    for (const answer of reply.cases) {
      requireValue(known.has(answer?.name)&&!byName.has(answer.name),
        '未知或重复的试算对象 '+answer?.name);
      requireValue(fields(answer.predict)&&!Object.hasOwn(answer,'actual')&&!Object.hasOwn(answer,'expected'),
        answer.name+' 仅提交非空 predict。实际结果请用 --review 单独核对。');
      byName.set(answer.name,answer);
    }
    return byName;
  }
  const before=index(first), after=revision===undefined?before:index(revision);
  function diff(row,answer) {
    if (!answer) return {status:'未答'};
    if (inputDifference(row,answer)) return {status:'输入不一致'};
    const keys=new Set([...Object.keys(row.expected),...Object.keys(answer.predict)]);
    const fields=[...keys].filter(k=>!Object.hasOwn(row.expected,k)||
      !Object.hasOwn(answer.predict,k)||!same(row.expected[k],answer.predict[k]));
    return {status:fields.length?'有差异':'相符',fields};
  }
  const results=rows.map(row=>{
    const start=diff(row,before.get(row.name)), end=diff(row,after.get(row.name));
    const result={name:row.name,start,end};
    if (revision!==undefined) {
      if (start.status==='相符'&&end.status!=='相符') result.change='原相符项丢失';
      else if (start.status==='有差异'&&end.status==='相符') result.change='差异消除';
      else if (start.status!=='相符'&&end.status==='相符') result.change='补齐';
    }
    return result;
  });
  const needsReview=!results.length||!!gaps.length||!!smoke?.gaps.length||
    results.some(r=>r.end.status!=='相符');
  return {planHash,results,needsReview,gaps,smokeGaps:smoke?.gaps||[],
    boundary:'只比对所给预期和试算。差异请回查有效业务决定。相符不证明预期正确、已执行或已验收。'};
}

function offline(args) {
  const fs=require('node:fs');
  const read=f=>JSON.parse(fs.readFileSync(f,'utf8').replace(/^\uFEFF/,''));
  const [mode,plan,a,b,c]=args;
  if (mode==='--brief') {
    requireValue(args.length===2,'--brief 计划.json');
    const {planHash,rows}=reviewPlan(read(plan));
    // Allow-list fields. In particular, omit scope text, arbitrary notes and expected values.
    const cases=rows.map(({name,steps,given,expected})=>({
      name,steps,given,observe:Object.keys(expected)
    }));
    console.log(JSON.stringify({planHash,cases},null,2));
    return 0;
  }
  if (mode==='--rehearse') {
    requireValue([3,4].includes(args.length),'--rehearse 计划.json 首次试算.json [复算.json]');
    const report=rehearse(read(plan),read(a),b?read(b):undefined);
    console.log(JSON.stringify(report));
    return report.needsReview?1:0;
  }
  if (mode==='--carry') {
    requireValue([3,4].includes(args.length),'--carry 旧计划.json 新计划.json [对照.json]');
    const diff=comparePlans(read(plan),read(a),b?read(b):undefined);
    console.log(JSON.stringify(diff));
    return diff.needsReview?1:0;
  }
  const design=mode==='--plan';
  requireValue(design ? args.length===3 : [4,5].includes(args.length),
    '--plan 计划.json 新页面.html 或 --review 计划.json 本轮.json 新页面.html [前轮.json]');
  const target=design?a:b;
  requireValue(/\.html?$/i.test(target),'请指定新的 .html 文件');
  const result=reviewPlan(read(plan),design?undefined:read(a),c?read(c):undefined);
  fs.writeFileSync(target,reviewPage(result),{flag:'wx'});
  console.log(JSON.stringify({planHash:result.planHash,gaps:result.gaps,counts:result.counts,smoke:result.smoke,output:target}));
  return result.needsReview?1:0;
}

module.exports={runActual,reviewPlan,comparePlans,rehearse};
if (require.main===module) {
  if (['--plan','--review','--carry','--brief','--rehearse'].includes(process.argv[2])) {
    try {process.exitCode=offline(process.argv.slice(2));}
    catch (error) { console.error(error.message); process.exitCode=2; }
  } else if (process.argv[2]==='--demo') runDemo();
  else if (process.argv[2]==='--actual' && process.argv[3]) {
    const adapter=require(require('node:path').resolve(process.argv[3]));
    runActual(adapter).then(result=>{console.log(JSON.stringify(result,null,2));process.exitCode=result.failed?1:0;})
      .catch(error=>{console.error(error.message);process.exitCode=2;});
  } else {
    console.log('Usage: node examples/configuration-to-consumption.cjs --demo | --brief plan.json | --rehearse plan.json draft.json [revision.json] | --carry old.json new.json [controls.json] | --actual <task-check.cjs> | --plan plan.json cases.html | --review plan.json now.json review.html [before.json]');
    console.log('--actual 仅用于可信且已获授权执行的适配器。Node 先执行模块顶层代码，再校验导出内容。校验失败也可能已写入文件。');
    console.log('No project artifact was tested. --demo is a synthetic model only.');
  }
}
