"""Locate source passages. A matching hash checks text identity, never authority."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
TEXT = {'.txt', '.md', '.csv', '.html', '.htm', '.js', '.ts', '.yaml', '.yml', '.json', '.py'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def visible(node):
    if node.tag in {W+'del', W+'moveFrom', W+'drawing', W+'pict', W+'object'}:
        return ''
    if node.tag == W+'t':
        return node.text or ''
    if node.tag in {W+'br', W+'cr', W+'tab'}:
        return ' '
    return ''.join(visible(c) for c in node) + ('\n' if node.tag == W+'p' else '')


def blocks(node):
    for child in node:
        if child.tag in {W+'p', W+'tbl', W+'tr', W+'tc'}:
            yield child
        elif child.tag in {W+'sdt', W+'sdtContent', W+'ins', W+'moveTo', W+'customXml'}:
            yield from blocks(child)


def passages(file, data):
    if file.suffix.lower() in TEXT:
        for n, line in enumerate(data.decode('utf-8-sig').splitlines(), 1):
            yield f'L{n}', line
        return
    if file.suffix.lower() != '.docx':
        raise ValueError('仅支持标准 DOCX 正文和已列出的 UTF-8 文本类型')
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        body = ET.fromstring(book.read('word/document.xml')).find(W+'body')
    if body is None:
        raise ValueError('无法定位 Word 正文，请打开原件核查')
    paragraph = table = 0
    for block in blocks(body):
        if block.tag == W+'p':
            paragraph += 1
            yield f'P{paragraph}', visible(block).rstrip('\n')
        elif block.tag == W+'tbl':
            table += 1
            for r, row in enumerate(blocks(block), 1):
                for c, cell in enumerate(blocks(row), 1):
                    yield f'T{table}R{r}C{c}', visible(cell).rstrip('\n')


def locate(file, query=''):
    file = Path(file)
    data = file.read_bytes()
    matches = [{'at': at, 'text': text, 'sha256': digest(text.encode('utf-8'))}
               for at, text in passages(file, data)
               if text.strip() and query.casefold() in text.casefold()]
    return {'file': file.name, 'sha256': digest(data), 'matches': matches}


def compare(old, current):
    if not isinstance(old, dict) or old.get('file') != current['file']:
        raise ValueError('文件名与原定位结果不同，请确认原件')
    refs = old.get('matches')
    if not isinstance(refs, list) or not refs:
        raise ValueError('原定位结果没有可核对的引用')
    by_position = {x['at']: x for x in current['matches']}
    by_hash = {}
    for x in current['matches']:
        by_hash.setdefault(x['sha256'], []).append(x['at'])
    changes = []
    for item in refs:
        if not isinstance(item, dict) or not isinstance(item.get('text'), str) or not isinstance(item.get('at'), str):
            raise ValueError('原引用格式有误，请重新定位')
        h = digest(item['text'].encode('utf-8'))
        if item.get('sha256') != h:
            raise ValueError('旧摘录与指纹不一致，请检查原定位结果')
        if by_position.get(item['at'], {}).get('sha256') != h:
            changes.append({'at': item['at'], 'same_text_at': by_hash.get(h, [])})
    return {'file': current['file'], 'sha256': current['sha256'],
            'file_changed': current['sha256'] != old.get('sha256'), 'review': changes}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--query', help='要定位的正文片段')
    group.add_argument('--check', type=Path, help='上次定位的 JSON')
    group.add_argument('--all', action='store_true', help='列出支持范围内的全部非空正文')
    args = parser.parse_args(argv)
    try:
        if args.query is not None and not args.query.strip():
            raise ValueError('请输入非空片段，导出正文可用 --all')
        result = locate(args.source, args.query or '')
        if args.check:
            result = compare(json.loads(args.check.read_text(encoding='utf-8-sig')), result)
            needs_review = result['file_changed'] or bool(result['review'])
        else:
            needs_review = not result['matches']
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(needs_review)
    except (OSError, ValueError, KeyError, ET.ParseError, zipfile.BadZipFile, RuntimeError) as err:
        print(f'{args.source}: {err}。请核对文件格式和路径后重试。', file=sys.stderr)
        return 2


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
