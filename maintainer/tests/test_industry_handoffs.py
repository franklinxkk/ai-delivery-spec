"""Fixture integrity only. A passing handoff here makes no claim about prose quality."""
import json
from pathlib import Path
import subprocess
import sys
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / 'maintainer/evals/industry-handoffs'


def load(name):
    return json.loads((CASES / (name + '.json')).read_text(encoding='utf8'))


PLAN = load('plan')
SECTORS = PLAN['sectors']
FLOW = load('handoffs')


def gaps(rows, supplied):
    return [(row['role'], key) for row in rows for key, content in row['inputs'].items()
            if key != 'source' and supplied.get(key) != content]


@pytest.mark.parametrize('name', SECTORS)
def test_sector_handoff_and_missing_evidence(name):
    case = load(name)
    rows = FLOW[name]
    assert len(rows) == len(PLAN['roles']) == len(case['io']) == 10
    assert len(case['core']) == len(case['extra']) == 5
    assert case['first'] and case['second']
    delivered = {}
    for i, row in enumerate(rows):
        assert row['role'] == PLAN['roles'][i] and row['output'] == case['io'][i]
        assert row['check'] and row['inputs']['source']
        assert not gaps([row], delivered)
        delivered[str(i)] = row['output']
    for i in range(len(rows) - 1):
        cut = dict(delivered)
        del cut[str(i)]
        assert gaps(rows, cut) == [(role, str(i)) for role in rows[i]['consumers']]
        cut[str(i)] = FLOW[SECTORS[(SECTORS.index(name) + 1) % len(SECTORS)]][i]['output']
        assert gaps(rows, cut) == [(role, str(i)) for role in rows[i]['consumers']]


@pytest.mark.parametrize('name', SECTORS)
def test_sector_source_and_location(name):
    domain = 'data-product' if name == 'data-mart' else name
    command = [sys.executable, '-B', str(ROOT / 'scripts/query_domain.py'),
               '--domain', domain, '--search', load(name)['topic'], '--format', 'yaml', '--limit', '2']
    result = yaml.safe_load(subprocess.check_output(command, cwd=ROOT).decode('utf8'))
    assert result['searched_domains'] == [domain] and result['hits']
    for row in result['hits']:
        assert row['knowledge_file'] == f'references/domains/domain-{name}.md'
        content = (ROOT / row['knowledge_file']).read_text(encoding='utf8').splitlines()
        assert content[row['line'] - 1].strip() and row['status'] == 'candidate'
