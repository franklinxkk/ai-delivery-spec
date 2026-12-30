from pathlib import Path
import json
import subprocess
import sys
import zipfile

CLI = Path(__file__).resolve().parents[2] / 'scripts/source_anchors.py'


def run(file, *args, expected=0):
    result = subprocess.run([sys.executable, '-B', str(CLI), str(file), *map(str, args)], capture_output=True)
    assert result.returncode == expected, result.stderr
    return json.loads(result.stdout.decode('utf-8')) if expected != 2 else {}


def test_exact_file_and_duplicate_candidates(tmp_path):
    file = tmp_path / '原件 A.md'
    file.write_text('一\n甲\n乙', 'utf8')
    old = tmp_path / '查找.json'
    result = run(file, '--query', '甲')
    old.write_text(json.dumps(result), 'utf8')
    assert not run(file, '--check', old)['file_changed']
    file.write_text('甲\n乙\n甲', 'utf8')
    changed = run(file, '--check', old, expected=1)
    assert changed['review'] == [{'at': 'L2', 'same_text_at': ['L1', 'L3']}]
    file.write_text('一\n甲\n丙', 'utf8')
    assert run(file, '--check', old, expected=1)['review'] == []
    file.write_text('一\n乙', 'utf8')
    assert run(file, '--check', old, expected=1)['review'][0]['same_text_at'] == []
    result['matches'][0]['text'] = '乙'
    old.write_text(json.dumps(result), 'utf8')
    run(file, '--check', old, expected=2)
    run(file, '--query', '甲', expected=1)
    run(file, '--query', '', expected=2)
    run(tmp_path / '无.pdf', '--all', expected=2)


def test_word_order_revision_and_table(tmp_path):
    doc = tmp_path / '迭代 1.docx'
    with zipfile.ZipFile(doc, 'w') as z:
        z.writestr('word/document.xml', '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:body><w:p/><w:p><w:del><w:r><w:t>撤销</w:t></w:r></w:del><w:r><w:t>留</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc/><w:tc><w:p><w:r><w:t>0</w:t></w:r></w:p><w:p><w:r><w:t>有效</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
        <w:sdt><w:sdtContent><w:p><w:r><w:t>尾</w:t></w:r></w:p></w:sdtContent></w:sdt>
        </w:body></w:document>''')
    assert [(item['at'], item['text']) for item in run(doc, '--all')['matches']] == [
        ('P2', '留'), ('T1R1C2', '0\n有效'), ('P3', '尾')]
    run(doc, '--query', '撤销', expected=1)
    doc.write_bytes(b'broken')
    run(doc, '--all', expected=2)
