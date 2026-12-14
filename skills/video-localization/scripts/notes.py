"""Compile verified notes separately from the untouched dialogue master."""

import re
from pathlib import Path

from common import atomic, encode, load, ms, stamp
from cues import parse


def notes(a):
    src = Path(a.file)
    doc = parse(src)
    raw = src.read_text(encoding="utf-8-sig")
    if doc.issues or src.suffix.lower() != ".ass" or any(e.kind == "note" for e in doc.events):
        raise ValueError("需要无译注且可解析的 ASS 母版")
    rows = load(a.plan)
    used = set()
    added = []
    skipped = []
    prior = set()
    for p in a.history or []:
        h = load(p)
        prior.update(h["seen"] if "seen" in h else h["included"])
    last = -1
    if "Note" not in doc.styles:
        raise ValueError("先按本片试排 Note 样式")
    split = re.split(r"(?im)^(\[Events\]\s*?\n)", raw)
    if len(split) != 3:
        raise ValueError("需要一个 Events 节")
    body = split[-1]
    m = re.search(r"(?im)^Format:\s*(.*)$", body)
    if (
        not m
        or re.sub(r"\s", "", "".join(m[1])).casefold()
        != "layer,start,end,style,name,marginl,marginr,marginv,effect,text"
    ):
        raise ValueError("仅支持标准 ASS v4+ 事件列")
    for r in sorted(rows, key=lambda r: ms(r["start"])):
        key = r["id"]
        if not re.fullmatch("[A-Za-z0-9_.-]{1,60}", key) or key in used:
            raise ValueError("译注 ID 无效或重复 " + str(key))
        used.add(key)
        if r["tier"] not in ("core", "extra", "archive"):
            raise ValueError("译注等级应为 core / extra / archive")
        if r["tier"] == "archive" or (r["tier"] == "extra" and not a.extra):
            skipped.append([key, "未选层级"])
            continue
        if (
            r.get("verified") is not True
            or not r.get("evidence", "").strip()
            or not r.get("why", "").strip()
        ):
            skipped.append([key, "依据或必要性待核"])
            continue
        if key in prior and not r.get("repeat_reason", "").strip():
            skipped.append([key, "前集已解释"])
            continue
        x, y = ms(stamp(ms(r["start"]), True)), ms(stamp(ms(r["end"]), True))
        if x < ms(r["reveal"]) or x < last or y <= x:
            raise ValueError("译注提前揭底、重叠或倒轴 " + key)
        text = r["text"].replace("\n", r"\N").strip()
        if not text or re.search(r"[{}\r]|\\(?!N)", text):
            raise ValueError("译注请用纯文本或换行 " + key)
        pos = ""
        if "pos" in r:
            px, py = r["pos"]
            if not all(type(v) is int for v in (px, py)) or not (
                0 <= px <= int(doc.info["playresx"]) and 0 <= py <= int(doc.info["playresy"])
            ):
                raise ValueError("位置越界 " + key)
            pos = r"{\pos(" + str(px) + "," + str(py) + ")}"
        last = y
        added.append(
            (key, f"Dialogue: 5,{stamp(x, True)},{stamp(y, True)},Note,{key},0,0,0,,{pos}{text}")
        )
    idx = re.search(r"(?m)^\[", body)
    point = idx.start() if idx else len(body)
    split[-1] = (
        body[:point].rstrip()
        + "\n"
        + "".join(line + "\n" for _, line in added)
        + "\n"
        + body[point:]
    )
    included = [k for k, _ in added]
    summary = dict(included=included, skipped=skipped, seen=sorted(prior.union(included)))
    report = Path(str(a.out) + ".notes.json")
    if report.exists():
        raise ValueError("译注报告文件已存在")
    atomic(a.out, "".join(split), bom=True)
    atomic(report, encode(summary))
    return summary
