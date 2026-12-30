"""Read original passages or reconcile existing business examples. No project writes."""
import argparse
from collections import Counter
import csv
from decimal import Decimal
import math
import re
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path
from xml.etree.ElementTree import ParseError

from source_anchors import passages


def canonical(value):
    """Keep JSON types distinct, including 0 vs false. Map order is immaterial."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f'重复字段 {key}，请先确认正确的一列')
        obj[key] = value
    return obj


def checked_float(token):
    result = float(token)
    if not math.isfinite(result) or Decimal(token) != Decimal(str(result)):
        raise ValueError('非有限数或小数精度会丢失，请用一致的十进制字符串后重试')
    return result


def records(path, raw):
    text = raw.decode('utf-8-sig')
    if path.suffix.lower() == '.csv':
        rows = csv.reader(io.StringIO(text, newline=''), strict=True)
        labels = next(rows, [])
        if not labels or any(not label.strip() for label in labels):
            raise ValueError('CSV 缺少列名')
        unique(zip(labels, labels))
        result = []
        for row in rows:
            if len(row) != len(labels):
                raise ValueError(f'CSV 第 {rows.line_num} 行列数不符')
            result.append(dict(zip(labels, row)))
        return result
    data = json.loads(text, object_pairs_hook=unique, parse_float=checked_float, parse_constant=checked_float)
    if not isinstance(data, list):
        raise ValueError('请提供 JSON 记录数组或带表头的 CSV')
    return data


def field(row, name):
    if isinstance(row, dict) and name in row:
        return row[name]
    if isinstance(row, list) and name.isascii() and name.isdecimal() and str(int(name)) == name and int(name) < len(row):
        return row[int(name)]
    raise ValueError(f'找不到字段或从 0 起算的列 {name}')


def markdown_rows(text, columns):
    """One plain pipe table. Do not silently merge headings or read sample code."""
    lines = text.splitlines()
    fence = ''
    comment = False
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if fence:
            if re.fullmatch(re.escape(fence) + fence[0] + r'*\s*', stripped):
                fence = ''
            lines[i] = ''
        elif comment or '<!--' in line:
            if '|' in line and not comment and not stripped.startswith('<!--'):
                raise ValueError(f'Markdown 第 {i + 1} 行混有注释，请先导出可见表格')
            comment = '-->' not in line.partition('<!--')[-1]
            lines[i] = ''
        elif match := re.match(r'^(`{3,}|~{3,})', stripped):
            fence = match[1]
            lines[i] = ''

    def cells(line):
        return [s.strip() for s in line.strip().removeprefix('|').removesuffix('|').split('|')]

    starts = []
    for i, line in enumerate(lines[:-1]):
        if '|' not in line or not set(columns).issubset(cells(line)):
            continue
        labels, divider = cells(line), cells(lines[i + 1])
        if all(re.fullmatch(r':?-{3,}:?', x) for x in divider) and len(divider) == len(labels):
            starts.append(i)
    if len(starts) != 1:
        raise ValueError(f'匹配到 {len(starts)} 张表，请只提供一张含所选列的 Markdown 表或导出 CSV')
    i, = starts
    labels = cells(lines[i])
    unique(zip(labels, labels))
    if not all(labels):
        raise ValueError('Markdown 表缺少列名')
    rows = []
    for n in range(i + 2, len(lines)):
        if '|' not in lines[n]:
            break
        values = cells(lines[n])
        if len(values) != len(labels) or r'\|' in lines[n]:
            raise ValueError(f'Markdown 第 {n + 1} 行列不明确，请导出 CSV 后核对')
        rows.append(dict(zip(labels, values)))
    return rows, i + 3


def index(path, keys, values, *, rows_at=None):
    raw = path.read_bytes()
    result = {}
    meta = {}
    if path.suffix.lower() in ('.md', '.markdown'):
        rows, meta['first_data_line'] = markdown_rows(raw.decode('utf-8-sig'), keys + values)
    elif rows_at and path.suffix.lower() == '.json' and raw.decode('utf-8-sig').lstrip().startswith('{'):
        rows = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique, parse_float=checked_float, parse_constant=checked_float)
        for part in rows_at.strip('/').split('/'):
            rows = field(rows, part.replace('~1', '/').replace('~0', '~'))
        if not isinstance(rows, list):
            raise ValueError(f'{path} 中 {rows_at} 不是记录数组')
        meta['rows_at'] = rows_at
    else:
        rows = records(path, raw)
    if not rows:
        raise ValueError(f'{path} 没有可核对的记录')
    for n, row in enumerate(rows, 1):
        try:
            inputs = {k: field(row, k) for k in keys}
            outputs = {v: field(row, v) for v in values}
            identity = canonical(inputs)
            canonical(outputs)
            if identity in result:
                first = result[identity]['row']
                raise ValueError(f'与第 {first} 笔输入重复，请区分适用场景、身份或时点，勿取最后一笔')
            result[identity] = dict(row=n, inputs=inputs, outputs=outputs)
        except ValueError as exc:
            raise ValueError(f'{path} 第 {n} 笔，{exc}') from exc
    return result, dict(file=str(path), sha256=hashlib.sha256(raw).hexdigest(), count=len(rows), **meta)


def changed(a, b, path=''):
    if canonical(a) == canonical(b):
        return []
    if type(a) is type(b) and isinstance(a, (dict, list)):
        left, right = (dict(enumerate(x)) for x in (a, b)) if isinstance(a, list) else (a, b)
        result = []
        for k in dict.fromkeys([*left, *right]):
            tag = path + '/' + str(k).replace('~', '~0').replace('/', '~1')
            if k not in left or k not in right:
                result.append(dict(field=tag, **({'before': left[k]} if k in left else {'after': right[k]})))
            else:
                result.extend(changed(left[k], right[k], tag))
        return result
    return [dict(field=path, before=a, after=b)]


def reconcile(paths, keys, values, observed=None, *, brief=False, rows_at=None):
    if not keys or len(set(keys + values)) != len(keys + values):
        raise ValueError('用 --key 指定完整业务输入。输入与结果不得重复使用同一列')
    if not values and (len(paths) != 1 or observed):
        raise ValueError('比对时请用 --value 选择要核实的结果列')
    if brief and not values:
        raise ValueError('--brief 仅用于结果比对，独立试算只需指定输入列')
    if observed and any(observed.samefile(x) for x in paths):
        raise ValueError('实测与预期指向同一文件，请使用独立读数')
    sources, tables = {}, {}
    names = ['old', 'current'] if len(paths) == 2 else ['current']
    selected = dict(zip(names, paths))
    if observed:
        selected['observed'] = observed
    for label, path in selected.items():
        tables[label], sources[label] = index(path, keys, values, rows_at=rows_at)
    if rows_at is not None and not any('rows_at' in src for src in sources.values()):
        raise ValueError('--rows-at 仅用于从 JSON 对象中选取记录数组')
    if not values:
        # A blind brief must not include outcome columns, row labels or source files.
        return {'inputs': [item['inputs'] for item in tables['current'].values()]}
    current = tables['current']
    prev = tables.get('old', current)
    findings = []
    checked = matched = 0
    for k in dict.fromkeys(k for data in tables.values() for k in data):
        a, b, obs = prev.get(k), current.get(k), tables.get('observed', {}).get(k)
        item = {'inputs': (a or b or obs)['inputs'],
                'rows': {label: data[k]['row'] for label, data in tables.items()
                         if k in data}}
        if not b:
            item['review'] = '旧输入未见，核实替代覆盖或失效依据' if a else '只有实测输入，缺本期预期'
            if a:
                item['previous'] = a['outputs']
        elif not a:
            item['review'] = '新增输入，核对适用依据'
        elif delta := changed(a['outputs'], b['outputs']):
            item.update(review='同一输入的预期改变，回查变更依据', changes=delta)
        if observed and (a or b):
            if not obs:
                item['execution'] = '缺本次读数'
            elif b:
                checked += 1
                delta = changed(b['outputs'], obs['outputs'])
                if delta:
                    item.update(execution='与本期预期不符', mismatch=delta)
                else:
                    matched += 1
                    if 'review' in item:
                        item['execution'] = '符合本期预期，变更依据仍需核实'
            else:
                item['observed'] = obs['outputs']
        if 'review' in item or 'execution' in item:
            if brief:
                # Only report sources that contain this key. A missing record
                # stays distinct from a present row with a blank or null value.
                item = dict(inputs=item['inputs'], rows=item['rows'],
                            results={tag: tables[tag][k]['outputs'] for tag in item['rows']})
            elif observed and obs and not b and not a:
                item['observed'] = obs['outputs']
            findings.append(item)
    return dict(sources=sources, findings=findings, compared_with_observations=checked,
                equal_to_current=matched, needs_review=bool(findings),
                limit='只核选定列。读数由调用方提供。相符不证明业务正确，原例未见不等于漏测。')


def lookup(path, terms):
    raw = path.read_bytes()
    blocks = [(at, text) for at, text in passages(path, raw) if text.strip()]
    hits = {i for i, (_, text) in enumerate(blocks) if any(t.casefold() in text.casefold() for t in terms)}
    selected = sorted({j for i in hits for j in (i-1, i, i+1) if 0 <= j < len(blocks)})
    return dict(file=str(path), sha256=hashlib.sha256(raw).hexdigest(), hits=len(hits),
                excerpts=[dict(at=blocks[i][0], text=blocks[i][1], hit=i in hits) for i in selected])


def comparable(value):
    """Compare JSON numbers by value, retaining boolean and literal string types."""
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        return ('number', Decimal(str(value)))
    if isinstance(value, dict):
        return ('object', tuple(sorted((k, comparable(v)) for k, v in value.items())))
    if isinstance(value, list):
        return ('array', tuple(map(comparable, value)))
    return (type(value).__name__, value)


def same_result(a, b, row_order):
    """Compare typed results. Only an outer row permutation needs an order contract."""
    if a == b:
        return True
    if (a[0] == b[0] == 'array' and row_order != 'ordered'
            and Counter(a[1]) == Counter(b[1])):
        return True if row_order == 'unordered' else None
    return False


def independent_readings(path):
    if path is None:
        return {}, None
    raw = path.read_bytes()
    items = records(path, raw)
    if path.suffix.lower() != '.json' or not items:
        raise ValueError(f'{path} 独立依据需为非空 JSON 数组')
    lookup = {}
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict) or set(item) != {'input', 'actual'}:
            raise ValueError(f'{path} 第 {i} 笔独立依据需提供 input、actual')
        key = comparable(item['input'])
        if key in lookup:
            raise ValueError(f'{path} 第 {i} 笔独立依据输入重复，请核对适用范围')
        lookup[key] = (i, item['actual'])
    return lookup, dict(source=path.name, sha256=hashlib.sha256(raw).hexdigest())


def replay_table(path, row_order=None, basis=None):
    """Report the first distinguishing input for each supplied alternative.

    Only agreement with the supplied controls is observable here.
    A missing observation is different from observing the same result.
    """
    raw = path.read_bytes()
    rows = records(path, raw)
    if not rows or path.suffix.lower() != '.json':
        raise ValueError(f'{path} 需要非空 JSON 数组，见 --replay 示例')
    independent, basis_source = independent_readings(basis)
    issues = []
    keys, readings, channels = set(), {}, {}
    found, bad, order, absent = {}, [], [], {}
    names = set()
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != {'input', 'expected', 'control', 'alternatives'}:
            raise ValueError(f'{path} 第 {n} 笔请提供 input、expected、control、alternatives')
        case = row['input']
        if case is None or (isinstance(case, str) and not case.strip()) or (
                isinstance(case, (list, dict)) and not case):
            raise ValueError(f'{path} 第 {n} 笔缺少可识别的输入。空值场景请用具名条件标明')
        key = comparable(case)
        if key in keys:
            raise ValueError(f'{path} 第 {n} 笔输入重复，补全身份、时点或状态')
        keys.add(key)
        # Count every row, including those skipped below for missing evidence.
        tags = {k: case[k] for k in ('channel', '渠道') if isinstance(case, dict) and k in case}
        channel = frozenset(map(comparable, tags.values()))
        group = channels.setdefault(channel, dict(tags=tags, row=n, count=0, detected={}, equal=Counter()))
        group['count'] += 1
        values = row['alternatives']
        if not isinstance(values, dict) or any(not k or k.strip() != k for k in values):
            raise ValueError(f'{path} 第 {n} 笔 alternatives 需为按错法名称索引的对象')
        names.update(values)
        answer = comparable(row['expected'])
        matched = same_result(answer, comparable(row['control']), row_order)
        if matched is None:
            order.append(dict(row=n, field='control'))
        elif not matched:
            bad.append(n)
        if basis is not None:
            if key not in independent:
                issues.append(dict(row=n, reason='missing_input'))
                continue
            line, actual = independent[key]
            agrees = same_result(answer, comparable(actual), row_order)
            if not agrees:
                issues.append(dict(row=n, basis_row=line, expected=row['expected'], actual=actual,
                                   reason='mismatch' if agrees is False else 'order_uncertain'))
                continue
        if not matched:
            continue
        observations = {}
        readings[key] = (n, answer, observations, channel)
        for name, value in values.items():
            observations[name] = comparable(value)
            match = same_result(answer, observations[name], row_order)
            if match is None:
                order.append(dict(row=n, field='alternatives', name=name))
            elif match:
                group['equal'][name] += 1
            else:
                group['detected'].setdefault(name, n)
                if name not in found:
                    found[name] = dict(row=n, input=row['input'], expected=row['expected'], alternative=value)
    if not names:
        raise ValueError(f'{path} 没有任何错误实现读数，请先运行要比较的版本')
    for name in sorted(names):
        missing = [n for n, _, values, _ in readings.values() if name not in values]
        if missing:
            absent[name] = missing
    unclear = set(absent) | {item['name'] for item in order if 'name' in item}
    if len(readings) < len(rows):
        unclear = names
    return dict(source=path.name, sha256=hashlib.sha256(raw).hexdigest(), count=len(rows),
                basis=basis_source, basis_issues=issues, control_mismatch=bad, order_uncertain=order, missing=absent, detected=found,
                undetected=sorted(names-found.keys()-unclear),
                uncertain=sorted(unclear-found.keys()), names=sorted(names)), readings, channels


def replay(files, row_order=None, basis=None):
    if len(files) != 2 or files[0].samefile(files[1]):
        raise ValueError('--replay 需要旧版和新版两个不同的读数文件')
    if basis and (len(basis) != 2 or any(x.samefile(y) for x in basis for y in files)):
        raise ValueError('为两期分别给出独立依据，不能用重放文件自身作证')
    (old, before, prior), (new, after, latest) = (
        replay_table(path, row_order, evidence) for path, evidence in zip(files, basis or (None, None)))
    # Require a common distinguishing input in each channel that exposed this fault.
    shared, witnessed, conflicts = set(), set(), {}
    for key, (i, answer, values, channel) in before.items():
        if key not in after:
            continue
        j, current, observations, _ = after[key]
        same_expected = same_result(answer, current, row_order)
        if same_expected is False:
            continue
        for name in sorted(values.keys() & observations.keys()):
            if same_expected is None:
                # An unordered comparison would align these expectations. Hold
                # only names for which that reading would expose a conflict.
                if not same_result(values[name], observations[name], 'unordered'):
                    conflicts.setdefault(name, dict(previous_row=i, current_row=j,
                                                    order_only=True, field='expected'))
                continue
            shared.add(name)
            match = same_result(values[name], observations[name], row_order)
            if match and same_result(answer, values[name], row_order) is False:
                witnessed.add((channel, name))
            elif not match and (name not in conflicts or match is False and conflicts[name]['order_only']):
                conflicts[name] = dict(previous_row=i, current_row=j, order_only=match is None)
    a, b = set(old['detected']), set(new['detected'])
    comparable_now = b - conflicts.keys()
    channel_issues = []
    scoped = any(prior) or any(latest)
    if scoped:
        for period, groups in (('previous', prior), ('current', latest)):
            for channel, group in groups.items():
                if len(channel) != 1 or any(v is None or v in ([], {}) or isinstance(v, str) and not v.strip()
                                            for v in group['tags'].values()):
                    channel_issues.append(dict(period=period, row=group['row'], reason='unclear_channel'))
    lost, retained = set(), a - conflicts.keys()
    if channel_issues:
        retained.clear()
    else:
        for channel, group in prior.items():
            now = latest.get(channel)
            for name, row in group['detected'].items():
                if name in conflicts or (channel, name) in witnessed:
                    continue
                retained.discard(name)
                # Only a complete set of matching reads establishes a loss.
                lost_here = now and now['equal'][name] == now['count']
                if lost_here:
                    lost.add(name)
                if scoped:
                    channel_issues.append(dict(name=name, **group['tags'], previous_row=row,
                                               reason='lost' if lost_here else 'unverified' if now else 'missing_channel'))
    unverified = sorted(a-retained-lost)
    review = any(t[k] for t in (old, new) for k in ('control_mismatch', 'missing', 'order_uncertain', 'basis_issues')) or bool(
        channel_issues or conflicts or unverified or new['undetected'] or set(old['names'])-set(new['names']))
    return dict(comparison='basis_supplied' if basis else 'readings_only',
                previous=old, current=new, row_order=row_order, conflicting_observations=conflicts,
                same_name_only=sorted(set(old['names']).intersection(new['names']) - shared - conflicts.keys()),
                retained=sorted(retained), lost=sorted(lost),
                **({'channel_issues': channel_issues} if channel_issues else {}),
                unverified=unverified, newly_detected=sorted(comparable_now.intersection(old['undetected'])),
                baseline_uncertain=sorted(b.intersection(old['uncertain'])),
                first_seen=sorted(b-set(old['names'])),
                not_supplied_again=sorted(set(old['names'])-set(new['names'])),
                needs_review=review, limit='只核读数，不证明业务正确。未给依据时，预期与对照可能一起算错。依据缺失或相冲的行不计检出。'
                + ('有 input.channel 或 input.渠道 时，retained 要求上期检出该错法的每个渠道各有一笔共同输入仍能检出。'
                   if scoped else 'retained 仅指至少一笔共同输入仍能揭穿同一错误。') +
                '只靠不同例子检出时列 unverified。新增与丢失按名称对照。同输入同预期却读数冲突时先核实实现。'
                '纯调序须确认行序约定。冲突标记 field=expected 时先核对两版预期的行序。对照不符的行不计检出，未提供不等于取消。')


def configure(p):
    p.add_argument('--replay', action='store_true', help='核对两版 JSON 的预期、对照读数和同名错误实现读数')
    p.add_argument('--basis', type=Path, nargs=2, metavar=('OLD', 'NEW'),
                   help='重放时另给两期按原单独立核算的结果，每行 input 和 actual')
    p.add_argument('--row-order', choices=('ordered', 'unordered'),
                   help='仅用于 --replay 结果的最外层行数组。按序或忽略行序，不指定时纯调序留待核实')
    p.add_argument('files', nargs='*', type=Path, help='用例原表，可再给改版表。JSON 数组、CSV 或单张 Markdown 竖线表')
    p.add_argument('--rows-at', help='指定 JSON 对象中的记录数组路径，如 /sections/metrics。其他表照常读取')
    p.add_argument('--key', action='append', default=[], help='输入列名或下标，可重复。仅给输入列可独立试算')
    p.add_argument('--value', action='append', default=[], help='输出列名或下标，可重复')
    p.add_argument('--brief', action='store_true', help='只列有差异的输入、来源行号和各表原值。缺行的来源不出现')
    p.add_argument('--observed', type=Path, help='本次独立取到的实际结果，同列名或列序号')
    p.add_argument('--source', type=Path, action='append', default=[], help='获准读取的原件，可重复')
    p.add_argument('--find', action='append', default=[], help='原话或关键词，可重复，附相邻段落')
    p.set_defaults(func=run)


def run(args):
    try:
        rows_at = getattr(args, 'rows_at', None)
        if rows_at is not None and (not args.files or getattr(args, 'replay', False) or
                                    not re.fullmatch(r'/(?:[^/~]|~[01])+(?:/(?:[^/~]|~[01])+)*', rows_at)):
            raise ValueError('--rows-at 需指定表及记录路径，如 /sections/metrics，不能用于重放')
        if getattr(args, 'replay', False):
            if args.source or args.find or args.key or args.value or args.observed or args.brief:
                raise ValueError('--replay 仅接收两份读数文件，不与其他选项混用')
            result = replay(args.files, getattr(args, 'row_order', None), getattr(args, 'basis', None))
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
            return 1 if result['needs_review'] else 0
        if getattr(args, 'basis', None):
            raise ValueError('--basis 仅随 --replay 使用')
        if getattr(args, 'row_order', None):
            raise ValueError('--row-order 仅随 --replay 使用')
        if (not args.files and not args.source) or len(args.files) > 2:
            raise ValueError('提供一至两份用例表，或用 --source 和 --find 查原件')
        if bool(args.source) != bool(args.find) or any(not t.strip() for t in args.find):
            raise ValueError('--source 与非空 --find 需一起使用')
        if not args.files and (args.key or args.value or args.observed or args.brief):
            raise ValueError('比对缺少用例表')
        if args.files and len(args.files) == 1 and args.value and not args.observed:
            raise ValueError('仅有一套预期时请提供 --observed 实测文件，或只指定 --key 取盲算输入')
        if args.files and not args.value and args.source:
            raise ValueError('独立试算只给输入。原件单独核对，不混入试算题面')
        result = reconcile(args.files, args.key, args.value, args.observed, brief=args.brief, rows_at=rows_at) if args.files else {}
        if args.source:
            result['evidence'] = [lookup(p, args.find) for p in args.source]
            result['source_limit'] = '原文命中仅帮助定位。未命中请核对叫法、权限与版本，不据此推断没有决定。'
        print(canonical(result) if args.brief else json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 1 if result.get('needs_review') else 0
    except (ValueError, OSError, csv.Error, zipfile.BadZipFile, ParseError, KeyError, RecursionError) as e:
        print(f'无法核对，{e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    configure(parser)
    raise SystemExit(run(parser.parse_args()))
