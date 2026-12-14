"""Independent parser, measured ink widths, and a text-only review copy."""

import re
import sys
from pathlib import Path

from common import CACHE, atomic, encode, sha, stamp
from cues import parse, tsv_text

PARSER = CACHE / "packages" / "pysubs2-1.9.1-py3-none-any.whl"


def double(path, doc):
    try:
        import pysubs2
    except ImportError:
        if not PARSER.is_file() or sha(PARSER) != PARSER_SHA:
            return dict(status="unavailable")
        sys.path.append(str(PARSER))
        try:
            import pysubs2
        finally:
            sys.path.pop()
    py = pysubs2.load(str(path), encoding="utf-8-sig")
    rows = [a for a in py if not a.is_comment]
    diffs = []
    for x, y in zip(doc.events, rows):
        if (x.start, x.end, x.style, x.name, x.raw, int(x.layer)) != (
            y.start,
            y.end,
            y.style,
            y.name,
            y.text,
            y.layer,
        ):
            diffs.append(x.i)
    return dict(
        status="match" if not diffs and len(rows) == len(doc.events) else "different",
        events=len(rows),
        differences=diffs,
        parser_version=pysubs2.__version__,
    )


def measure(doc, files):
    import uharfbuzz as hb
    from fontTools.ttLib import TTCollection, TTFont

    fonts = {}
    for fp in files:
        p = Path(fp)
        fts = TTCollection(fp).fonts if p.suffix.lower() in (".ttc", ".otc") else [TTFont(fp)]
        b = p.read_bytes()
        for i, ft in enumerate(fts):
            h = ft["hhea"].ascent - ft["hhea"].descent
            face = hb.Face(b, i)
            f = hb.Font(face)
            names = [r for r in ft["name"].names if r.nameID in (1, 4, 6, 16)]
            for n in names:
                try:
                    nm = n.toUnicode().casefold()
                except UnicodeError:
                    continue
                fonts.setdefault(nm, (f, h))
            ft.close()
    if "playresx" not in doc.info:
        raise ValueError("字宽核验需要 PlayResX")
    w = int(doc.info["playresx"])
    result = []
    excluded = []
    for e in doc.events:
        if e.kind != "line":
            continue
        st = doc.styles[e.style]
        face = st["fontname"].casefold()
        if (
            face not in fonts
            or re.search(r"\\(?:fn|fs|p\d|r|b[01]|move|clip|fr|fax|t\()", e.raw)
            or float(st.get("angle", "0"))
        ):
            excluded.append(e.i)
            continue
        f, h = fonts[face]
        size = float(st["fontsize"])
        spacing = float(st["spacing"])
        ratio = float(st["scalex"]) / 100

        def line_width(text):
            buf = hb.Buffer()
            buf.add_str(text)
            buf.guess_segment_properties()
            hb.shape(f, buf)
            left = 1e20
            right = -1e20
            cursor = 0
            missing = False
            for g, p in zip(buf.glyph_infos, buf.glyph_positions):
                if not g.codepoint:
                    missing = True
                rect = f.get_glyph_extents(g.codepoint)
                if rect and rect.width:
                    x = cursor + p.x_offset + rect.x_bearing
                    left = min(left, x, x + rect.width)
                    right = max(right, x, x + rect.width)
                cursor += p.x_advance + spacing * h / size
            if left > right:
                return 0, 0, missing
            return (
                (left - cursor / 2) * size / h * ratio,
                (right - cursor / 2) * size / h * ratio,
                missing,
            )

        ext = [line_width(t) for t in e.text.splitlines()]
        if not ext:
            continue
        ink = (
            max(x[1] for x in ext)
            - min(x[0] for x in ext)
            + 2 * float(st["outline"])
            + abs(float(st["shadow"]))
        )
        available = w - sum(e.margins.get(k) or int(st[k]) for k in ("marginl", "marginr"))
        one = line_width(e.text.replace("\n", ""))
        single = one[1] - one[0] + 2 * float(st["outline"]) + abs(float(st["shadow"]))
        result.append(
            dict(
                id=e.i,
                px=round(ink, 1),
                usable=available,
                single_px=round(single, 1),
                test_single=len(ext) > 1 and single <= 0.87 * available,
                check=any(x[2] for x in ext) or ink >= 0.94 * available,
            )
        )
    return result, excluded


def proof(a):
    doc = parse(a.file)
    if doc.issues or Path(a.file).suffix.lower() != ".ass":
        raise ValueError("先修复 ASS 结构并确认编码")
    ext = double(a.file, doc)
    if a.font:
        lines, omitted = measure(doc, a.font)
    else:
        lines = []
        omitted = []
    width_status = (
        "not_requested"
        if not a.font
        else (
            "no_dialogue"
            if not lines and not omitted
            else ("unmeasured" if not lines else "partial" if omitted else "checked")
        )
    )
    summary = dict(
        events=len(doc.events),
        parser=ext["status"],
        width_status=width_status,
        measured=len(lines),
        excluded=len(omitted),
        possible_single=sum(row["test_single"] for row in lines),
        width_alerts=sum(row["check"] for row in lines) if lines else None,
    )
    atomic(
        a.out,
        encode(
            dict(
                **summary,
                ass_sha256=sha(a.file),
                parser_detail=ext,
                ink=lines,
                unmeasured=omitted,
                scope="实际字体字形预估，受复杂标签与播放器影响。单行候选还要核语义、停顿、遮挡与实际 libass 渲染。",
            )
        ),
    )
    return summary


def blind(a):
    doc = parse(a.file)
    if doc.issues:
        raise ValueError(doc.issues[0])
    rows = ["序号\t起点\t终点\t观众看到的文字\t类别\t同屏序号"]
    screen = {}
    active = []
    for e in sorted(doc.events, key=lambda t: (t.start, t.i)):
        if e.kind == "note" and not a.notes:
            continue
        txt = e.text.replace("\t", " ").replace("\n", " ／ ")
        if not txt:
            continue
        active = [c for c in active if c.end > e.start]
        ids = [c.i for c in active]
        for c in active:
            screen[c.i][2].append(e.i)
        screen[e.i] = (e, txt, ids)
        active.append(e)
    for e, txt, ids in screen.values():
        kind = {"line": "对白", "note": "译注", "sign": "画面字", "song": "歌词"}[e.kind]
        rows.append(
            f"{e.i}\t{stamp(e.start)}\t{stamp(e.end)}\t{tsv_text(txt)}\t{kind}\t"
            + ",".join(map(str, ids))
        )
    atomic(a.out, "\n".join(rows) + "\n", bom=True)
    return dict(
        rows=len(rows) - 1,
        concurrent=sum(bool(v[2]) for v in screen.values()),
        includes_notes=a.notes,
        file=str(a.out),
    )


PARSER_SHA = "4210ebedc54e8272e741fc5888a1721f74056bbd91b7aac7cc90b6559cd055b4"
