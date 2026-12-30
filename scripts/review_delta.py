"""Optional exact-text revisions after an independent decision review."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import sys


def apply(draft, sources, edits, *, restore=False, report=None):
    """Use original coordinates. Refuse ambiguous, overlapping or ungrounded edits."""
    if not isinstance(edits, list):
        raise ValueError("修订应为列表")
    spans = []
    for i, edit in enumerate(edits, 1):
        if not isinstance(edit, dict) or set(edit) != {"old", "new", "quote"} or not all(
                isinstance(s, str) and s.strip() for s in edit.values()):
            raise ValueError(f"第 {i} 处需要原句 old、替换句 new、原件摘录 quote")
        old, new, quote = (edit[k] for k in ("old", "new", "quote"))
        if quote not in sources:
            raise ValueError(f"第 {i} 处摘录不在原件中，请复核出处")
        start = draft.find(old)
        if start < 0 or draft.find(old, start + 1) >= 0:
            raise ValueError(f"第 {i} 处原句缺失或不唯一，请核对版本并扩大定位范围")
        spans.append((start, start + len(old), new, quote, i))
    result = []
    pos = 0
    anchors = []
    offset = 0
    for start, end, new, quote, i in sorted(spans):
        if start < pos:
            raise ValueError("修订位置重叠，请核对后合并同一处修改")
        if restore:
            anchors.append((i, start + offset, new, quote))
        offset += len(new) - (end - start)
        result.extend((draft[pos:start], new))
        pos = end
    text = "".join(result) + draft[pos:]
    for i, at, new, quote in anchors:
        context = check_restoration(sources, text, at, new, quote, i)
        if context and report:
            report(context)
    return text


# Commas and semicolons can introduce a condition. Compare the complete
# sentence at its final edit position, including text kept in the draft.
_END = re.compile(r"[。！？!?\r\n]|\.(?=\s|$)")
# Look only at explicit sentence openers. Other neighbours still need review.
_CONDITION = re.compile(
    r"前提(?:条件)?(?:是|为|[：:])|(?:必?须|需)先|仅当|仅在|仅限|仅适用于|适用范围[：:]|除非"
    r"|(?:only (?:if|when|after|for)|provided that|unless|must first|applies only to)\b",
    re.IGNORECASE,
)


def _unfold(text):
    return re.sub(r"(?<=[，,；;])[ \t]*\r?\n[ \t]*", "", text)


def _boundary(text, pos):
    before = text[:pos].lstrip("\ufeff").rstrip(" \t")
    if not before:
        return True
    if before.endswith("\n") and before.rstrip().endswith(("，", ",", "；", ";")):
        return False
    return bool(_END.match(text, len(text[:pos].rstrip(" \t")) - 1))


def check_restoration(source, text, at, new, quote, index):
    quote = quote.strip()
    start = source.find(quote)
    pos = at + len(new) - len(new.lstrip())
    label = f"第 {index} 处"
    if (source.find(quote, start + 1) >= 0 or not _unfold(quote).startswith(_unfold(new.strip()))
            or not _boundary(source, start) or not _boundary(text, pos)):
        raise ValueError(label + "替换句无法按唯一原句复原，请查完整上下文。意译可用 --draft-only 另存待复核稿。")
    original = _unfold(source[start:])
    end = _END.search(original, len(_unfold(quote)) - 1)
    sentence = original[:end.start() if end else None].rstrip(" \t")
    result = _unfold(text[pos:])
    rest = result[len(sentence):].lstrip(" \t")
    if not result.startswith(sentence) or (rest and not _END.match(rest)):
        raise ValueError(label + "改后未保留完整原句。请对照“" +
                         sentence[:100] + "”核对前后文，或用 --draft-only 另存待复核稿。")

    # Compare neighbours at the edit location after applying the entire batch.
    def adjacent(before, after):
        left = _END.split(_unfold(before).rstrip("。！？!? \t\r\n."))
        right = _END.split(after.lstrip("。！？!? \t\r\n."), maxsplit=1)
        return left[-1].strip(), right[0].strip()

    prev = adjacent(source[:start], original[len(sentence):])
    now = adjacent(text[:pos], rest)
    changed = []
    for side, old, current in zip(("原件前句", "原件后句"), prev, now):
        if not old or old == current:
            continue
        excerpt = side + "“" + (old if len(old) <= 120 else old[:119] + "…") + "”"
        if _CONDITION.match(old):
            raise ValueError(label + "改后未保留" + excerpt +
                             "。请在原位置一并保留该条件，或用 --draft-only 另存待复核稿。")
        changed.append(excerpt)
    if changed:
        return label + "只核对了摘录所在原句。请复核相邻决定是否仍适用。" + "，".join(changed)


def fingerprint(draft, sources):
    return [hashlib.sha256(s).hexdigest() for s in (draft, sources)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        'JSON example: {"sha256":["draft-hash","source-hash"],"edits":'
        '[{"old":"开关默认开启","new":"开关默认关闭，退出后不保留","quote":"开关默认关闭，退出后不保留。"}]}'))
    parser.add_argument("--draft-only", action="store_true",
                        help="Allow paraphrases only as an unverified draft. 改写或推算仅输出待复核草稿。")
    parser.add_argument("draft", type=Path)
    parser.add_argument("sources", type=Path)
    parser.add_argument("--edits", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if bool(args.edits) != bool(args.output):
        parser.error("--edits 与 --output 需一起使用")
    try:
        draft, sources = args.draft.read_bytes(), args.sources.read_bytes()
        hashes = fingerprint(draft, sources)
        if not args.edits:
            print(json.dumps({"sha256": hashes, "edits": []}))
            return 0
        data = json.loads(args.edits.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or data.get("sha256") != hashes:
            raise ValueError("稿件或原件与复核基线不符，请重新核对")
        source_text = sources.decode("utf-8-sig")
        revised = apply(draft.decode("utf-8"), source_text, data.get("edits"),
                        restore=not args.draft_only, report=lambda note: print("REVIEW: " + note, file=sys.stderr))
        if args.draft_only:
            print("DRAFT: 待复核，未验证改写与依据含义一致。", file=sys.stderr)
        with args.output.open("xb") as stream:
            stream.write(revised.encode("utf-8"))
        return 0
    except FileExistsError:
        print(f"{args.output} 已存在，请改用新文件名", file=sys.stderr)
    except (ValueError, OSError) as ex:
        print(f"{args.draft} / {args.sources} — {ex}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
