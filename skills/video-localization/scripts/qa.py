"""Separate hard parsing/data errors from timing, reading and design review prompts."""

import re
from pathlib import Path

from common import atomic, encode, ms, sha, stamp
from cues import layout_rows, mapping, parse, title_style
from layout import audit_layout
from render import coverage


def check(a):
    doc = parse(a.file)
    issues = []

    def report(code, e=None, detail="", hard=False):
        issues.append(
            dict(
                code=code,
                level="error" if hard else "review",
                id=e.i if e else None,
                at=stamp(e.start) if e else "",
                detail=str(detail),
            )
        )

    for s in doc.issues:
        report("parse", detail=s, hard=True)
    ass = Path(a.file).suffix.lower() == ".ass"
    w, h = [
        int(doc.info[k]) if doc.info.get(k, "").isdigit() else 0 for k in ("playresx", "playresy")
    ]
    if ass and (not w or not h):
        report("playres", hard=True)
    last = None
    active = []
    used = {}
    maxcps = 0
    titles = []
    reading_lanes = audit_layout(doc, report)
    for e in sorted(doc.events, key=lambda c: (c.start, c.i)):
        txt = e.text
        n = e.end - e.start
        active = [old for old in active if old.end > e.start]
        if n <= 0:
            report("duration", e, n, True)
            continue
        if a.duration is not None and e.end > ms(a.duration) + 10:
            report("past_end", e, e.end, True)
        if e.style not in doc.styles:
            report("style", e, e.style, True)
        if not txt and not re.search(r"\\p[1-9]", e.raw):
            report("empty", e, hard=True)
        if re.search("[{}\ufffd]", re.sub(r"\{[^{}]*\}", "", e.raw)):
            report("broken_text", e, e.raw, True)
        if len(re.findall(r"\\(?:pos|move)\s*\(", "".join(re.findall(r"\{([^{}]*)\}", e.raw)))) > 1:
            report("conflicting_anchors", e, "同条重复 pos/move，渲染器可能丢弃后一个定位", True)
        for tag in re.findall(r"\{([^{}]*)\}", e.raw):
            if tag.count("(") != tag.count(")"):
                report("tag", e, tag, True)
            for match in re.finditer(r"\\(pos|move|org)\(([^)]*)\)", tag):
                try:
                    values = [float(v) for v in match[2].split(",")]
                    if len(values) not in ((4, 6) if match[1] == "move" else (2,)):
                        raise ValueError()
                    for x, y in zip(values[:4:2], values[1:4:2]):
                        if (w and not 0 <= x <= w) or (h and not 0 <= y <= h):
                            report("position", e, match[0])
                except ValueError:
                    report("position_invalid", e, match[0], True)
        if ass and title_style(e.style) and txt:
            count = len(layout_rows(doc, e))
            titles.append(dict(id=e.i, style=e.style, explicit_lines=count, at=stamp(e.start)))
            if count > 1:
                report(
                    "title_line_review",
                    e,
                    f"中文题名有 {count} 行。看原画，同一层标题先试同样行数。原生多行或译文确需分行时保留依据。",
                )

            def norm(s):
                return "".join(x for x in s.casefold() if x.isalnum())

            key = norm(txt)
            if (
                last
                and len(key) >= 4
                and -500 <= e.start - last.end <= 500
                and key in norm(last.text)
            ):
                report(
                    "title_echo",
                    e,
                    f"上一条口播 #{last.i} 已出现题名。核对换镜与阅读方向，保留有依据的报幕和题卡。",
                )
        if e.kind == "line":
            maxcps = max(maxcps, e.cps)
            if n < 800:
                report("very_short" if n < 500 else "short", e, n)
            if e.cps > 10:
                report("very_fast" if e.cps > 12 else "fast", e, round(e.cps, 2))
            if len(txt.splitlines()) > 2 or any(len(line) > 18 for line in txt.splitlines()):
                report("line_wrap", e, txt)
            if re.search(r"\n[，。？、！；：]|[^\n]\n.{1}$", txt):
                report("break", e, txt)
            if re.search("[ぁ-ヿ]|[A-Za-z]{3}", txt):
                report("language", e, txt)
            if last:
                gap = e.start - last.end
                if 0 < gap <= 200:
                    report("flash_gap" if gap <= 100 else "gap", e, gap)
                if gap < 400 and last.text == txt:
                    report("repeat", e, txt)
            last = e
        elif e.kind == "note":
            if len(txt.splitlines()) > 2 or len(txt) > 30 or e.cps > 6 or n < 1800:
                report("note_read", e, round(e.cps, 2))
            key = re.sub(r"\s+", "", txt)
            if key in used:
                report("note_repeat", e, used[key])
            used[key] = e.i
        for old in active:
            if e.kind == old.kind == "line":
                split = (
                    old.name
                    and e.name
                    and old.name != e.name
                    and (
                        any(x.style.casefold() == "secondary" for x in [old, e])
                        or all(re.search(r"\\pos\(", x.raw) for x in [old, e])
                    )
                )
                report(
                    "parallel_speech" if split else "overlap",
                    e,
                    f"与 {old.i} 重叠 {min(old.end, e.end) - e.start} ms，核对原声与分区，不自动消除",
                )
            if e.kind == old.kind == "note":
                report("note_overlap", e, old.i)
            if {e.kind, old.kind} == {"note", "song"} or {e.kind, old.kind} == {"note", "sign"}:
                report("note_placement", e, old.i)
        screen = active + [e]
        if len(screen) > 1 and any(r.kind == "note" for r in screen):
            rate = sum(r.cps for r in screen)
            if rate > 12:
                report("combined_rate", e, dict(ids=[r.i for r in screen], cps=round(rate, 2)))
        active.append(e)
    cov = None
    if a.source or a.map:
        if not a.source or not a.map:
            raise ValueError("核对覆盖时同时提供 --source 和 --map")
        cov = mapping(a.source, doc, a.map)
        if not cov["complete"]:
            report("coverage", detail="检查映射表及未登记的事件", hard=True)
    fonts = coverage(a, doc) if a.font else None
    for f in fonts or []:
        if not f["provided"] or f["missing"]:
            report("font", detail=f)
    totals = {k: sum(r["code"] == k for r in issues) for k in sorted({r["code"] for r in issues})}
    summary = dict(
        events=len(doc.events),
        errors=sum(r["level"] == "error" for r in issues),
        review=sum(r["level"] == "review" for r in issues),
        codes=totals,
        max_dialogue_cps=round(maxcps, 2),
        coverage_complete=cov["complete"] if cov else None,
    )
    out = dict(
        **summary,
        sha256=sha(a.file),
        fonts=fonts,
        coverage=cov,
        issues=issues,
        reading_lanes=reading_lanes,
        titles=titles,
    )
    atomic(a.out, encode(out))
    return summary
