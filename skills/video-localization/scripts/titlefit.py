"""Render trial layouts of one static title. Never edit the given subtitle file."""

import re
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

from common import atomic, encode, ms, run, sha
from cues import layout_rows, parse, title_style
from media import FF, meta
from render import coverage, render
from scene import alignment, bbox, require_display

# Only one static block at the start. Replacing tags buried in transforms is unsafe.
TAG = re.compile(
    r"(?:an[1-9]|pos\(\s*[-+.\d]+\s*,\s*[-+.\d]+\s*\)|q[0-3]|"
    r"(?:fs|fsp|fscx|fscy|bord|shad|blur|be|b|i|u|s|xbord|ybord|xshad|yshad)-?\d+(?:\.\d+)?|"
    r"(?:[1-4]?c|[1-4]a|alpha)&H[0-9a-fA-F]+&?)"
)


def tags_for(doc, e, spacing, scale):
    st = doc.styles[e.style]
    if e.effect:
        raise ValueError("事件有 Effect，先确认滚动、运动和其他特效，不套用静态标题试排")
    if float(st.get("angle", 0)) or st.get("fontname", "").startswith("@"):
        raise ValueError("竖排或旋转字需要按原方向单独试排")
    match = re.fullmatch(r"(?:\{([^{}]*)\})?([^{}]+)", e.raw)
    if not match:
        raise ValueError("复合样式或行内标签请保留原稿并个别复核")
    tags = match[1] or ""
    if tags and not tags.startswith("\\"):
        raise ValueError("起始样式含注释，须单独处理")
    keep = []
    for tag in tags.split("\\")[1:]:
        if not TAG.fullmatch(tag):
            raise ValueError("仅用于静态横排标题，保留无法安全试排的标签 " + tag[:28])
        if re.match(r"fs[+-]", tag):
            raise ValueError("相对字号请先另存静态样稿")
        if re.match(r"an|pos|q|fs\d", tag):
            continue
        if tag.startswith("fsp") and spacing is not None:
            continue
        if tag.startswith("fscx") and scale is not None:
            continue
        keep.append("\\" + tag)
    if spacing is not None:
        keep.append(r"\fsp" + str(spacing))
    if scale is not None:
        keep.append(r"\fscx" + str(scale))
    return "".join(keep)


def trial_text(doc, e, n, explicit):
    raw = layout_rows(doc, e)
    if explicit is not None:
        if re.search(r"[{}\r\n\t]", explicit) or "\\" in explicit.replace(r"\N", ""):
            raise ValueError(r"试排文字只允许纯文本及 \N 分行")
        lines = explicit.split(r"\N")
    elif len(raw) == n:
        lines = raw
    elif n == 1 and all(
        re.fullmatch(r"[\u3000-\u9fff\uf900-\ufaff\uff00-\uffef …—·]+", s) for s in raw
    ):
        lines = ["".join(s.strip() for s in raw)]
    else:
        raise ValueError(
            r"请用 --text 给出确定的译文及分行（用 \N 分隔），避免误拼外文、数字或多行原题"
        )
    if len(lines) != n or any(not v.strip() for v in lines):
        raise ValueError("候选文字须与原题目标行数一致，不能含空行")
    return r"\N".join(lines)


def ink(temp, base, w, h, text):
    # Position at canvas centre and measure the rendered glyphs, punctuation, outline and shadow.
    (temp / "one.ass").write_text(
        base + "Dialogue: 0,0:00:00.00,0:00:01.00,Card,,0,0,0,," + text + "\n", encoding="utf-8-sig"
    )
    vf = "format=yuva420p,lut=a=0,ass=one.ass:fontsdir=fonts:alpha=1,alphaextract,bbox=min_val=1"
    log = run(
        FF
        + [
            "-loglevel",
            "info",
            "-nostats",
            "-f",
            "lavfi",
            "-i",
            f"color=black:s={w}x{h}:r=1:d=1",
            "-vf",
            vf,
            "-frames:v",
            "1",
            "-f",
            "null",
            "-",
        ],
        cwd=temp,
    ).stderr
    m = re.search(r"x1:(\d+) x2:(\d+) y1:(\d+) y2:(\d+)", log)
    if not m:
        raise ValueError("未量到题名像素，核查字形、透明度和样式")
    bad = sorted(
        set(
            x.split("]")[-1]
            for x in log.splitlines()
            if re.search(
                r"glyph .*not found|fontselect: failed|failed to find|failed to parse|error parsing|ignoring.*tag",
                x,
                re.I,
            )
        )
    )
    return [int(m[1]), int(m[3]), int(m[2]) + 1, int(m[4]) + 1], bad


def header(doc, style):
    st = doc.styles[style]
    fields = "Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding"
    data = ",".join(["Card"] + [st[k.lower()] for k in fields.split(",")[1:]])
    return (
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 2\n"
        + f"PlayResX: {doc.info['playresx']}\nPlayResY: {doc.info['playresy']}\n"
        + "ScaledBorderAndShadow: "
        + doc.info.get("scaledborderandshadow", "no")
        + "\n[V4+ Styles]\nFormat: "
        + fields
        + "\nStyle: "
        + data
        + "\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    )


def trial(a):
    doc = parse(a.ass)
    if doc.issues or Path(a.ass).suffix.lower() != ".ass" or not 1 <= a.event <= len(doc.events):
        raise ValueError("需要完整 ASS 和实际事件编号")
    e = doc.events[a.event - 1]
    if not title_style(e.style) and not (a.as_title and e.kind not in ("song", "note")):
        raise ValueError("目标不是已知题名样式。确属自定义题名才显式加 --as-title")
    if not e.text or e.start >= e.end:
        raise ValueError("需要有可见文字和有效时间的题名")
    w = int(doc.info["playresx"])
    h = int(doc.info["playresy"])
    if not (32 <= w <= 7680 and 32 <= h <= 8192) or w * h > 35000000 or w % 2 or h % 2:
        raise ValueError("测量需要合理的偶数 PlayRes，特殊画布请改用 render 复核")
    original = bbox(a.original_box, w, h) if getattr(a, "original_box", None) is not None else None
    zone = (0, 0, w, h) if original else bbox(a.box, w, h)
    left, top, right, bottom = zone
    avoid = [bbox(b, w, h) for b in (getattr(a, "avoid", None) or [])]
    requested = getattr(a, "gaps", None)
    if requested and not original:
        raise ValueError("--gaps 必须与 --original-box 搭配")
    if original:
        distances = list(
            dict.fromkeys(requested or [max(1, round((original[3] - original[1]) * 0.25))])
        )
        if any(not 1 <= g <= h for g in distances):
            raise ValueError("间距须为 1 至画布高度之间的像素值")
        placements = [(side, g) for g in distances for side in ("above", "below")]
    else:
        placements = [("box", None)]
    if a.source_lines < 1 or any(not 1 <= n <= h for n in a.sizes):
        raise ValueError("请提供正整数行数和有效字号")
    if (
        a.spacing is not None
        and not -w <= a.spacing <= w
        or a.scale_x is not None
        and not 1 <= a.scale_x <= 1000
    ):
        raise ValueError("字距或水平缩放参数超出范围")
    at = (e.start + e.end) // 2 if a.at is None else ms(a.at)
    if not e.start <= at < e.end:
        raise ValueError("取帧点应在目标题名内")
    d = meta(a.video)
    require_display(d, a.stream, doc, w, h)
    if e.start < 0 or e.end > round(float(d["format"]["duration"]) * 1000) + 1:
        raise ValueError("题名时段超出片长")
    dest = Path(a.out).resolve()
    if dest.exists():
        raise ValueError("请为本次试排指定新目录")
    keep = tags_for(doc, e, a.spacing, a.scale_x)
    words = trial_text(doc, e, a.source_lines, a.text)
    if a.font:
        from dataclasses import replace

        report = coverage(a, replace(doc, events=[replace(e, raw=words)]))
        if any(not x["provided"] or x["missing"] for x in report):
            raise ValueError("提供的字体不匹配或缺少标题字形，请复核 " + str(report)[:280])
    base = header(doc, e.style)
    source = Path(a.ass).read_text(encoding="utf-8-sig").splitlines(keepends=True)
    prefix = source[e.line - 1].rstrip("\r\n").rstrip()
    if not prefix.endswith(e.raw):
        raise ValueError("原文件的文字字段无法安全定位")
    choices = []
    dest.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "fonts").mkdir()
        for j, f in enumerate(a.font or []):
            p = Path(f).resolve(strict=True)
            if p.suffix.lower() not in (".ttf", ".otf", ".otc", ".ttc"):
                raise ValueError("只接受本机字体")
            shutil.copyfile(p, td / "fonts" / f"{j}{p.suffix.lower()}")
        for size in dict.fromkeys(a.sizes):

            def line(x, y):
                return r"{\an5\q2\pos(%d,%d)\fs%d" % (x, y, size) + keep + "}" + words

            box, issues = ink(td, base, w, h, line(w // 2, h // 2))
            for side, distance in placements:
                row = {"size": size, "side": side, "requested_gap_px": distance}
                choices.append(row)
                if box[0] <= 0 or box[1] <= 0 or box[2] >= w or box[3] >= h:
                    row.update(status="clipped", bounds=box)
                    continue
                target = original or zone
                dx = round((target[0] + target[2] - box[0] - box[2]) / 2)
                if side == "above":
                    dy = original[1] - distance - box[3]
                elif side == "below":
                    dy = original[3] + distance - box[1]
                else:
                    dy = round((top + bottom - box[1] - box[3]) / 2)
                predict = [box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy]
                x = w // 2 + dx
                y = h // 2 + dy
                row.update(anchor=[x, y])
                if predict[0] <= 0 or predict[1] <= 0 or predict[2] >= w or predict[3] >= h:
                    row.update(status="outside", estimated_bounds=predict)
                    continue
                string = line(x, y)
                rect, warnings = ink(td, base, w, h, string)
                margins = [rect[0] - left, rect[1] - top, right - rect[2], bottom - rect[3]]
                row.update(bounds=rect, clearance=margins)
                if (
                    min(margins) <= 0
                    or rect[2] - rect[0] != box[2] - box[0]
                    or rect[3] - rect[1] != box[3] - box[1]
                ):
                    row.update(status="outside")
                    continue
                if original:
                    off, gap = alignment(rect, original, side)
                    row.update(offset_px=off, gap_px=gap)
                    if abs(off) > 1 or abs(distance - gap) > 1 or gap < 1:
                        row.update(status="misaligned")
                        continue
                hits = [
                    i + 1
                    for i, b in enumerate(avoid)
                    if rect[0] < b[2] and rect[2] > b[0] and rect[1] < b[3] and rect[3] > b[1]
                ]
                if hits:
                    row.update(status="protected", avoid_ids=hits)
                    continue
                rows = source.copy()
                rows[e.line - 1] = prefix[: -len(e.raw)] + string + rows[e.line - 1][len(prefix) :]
                suffix = f"{side}-{distance}-{size}" if original else str(size)
                filename = dest / f"size-{suffix}.ass"
                atomic(filename, "".join(rows), bom=True)
                shot = render(
                    SimpleNamespace(
                        video=a.video,
                        stream=a.stream,
                        ass=filename,
                        out=dest / f"frame-{suffix}",
                        font=a.font,
                        at=[at / 1000],
                        width=w,
                        seconds=0,
                    )
                )
                instant = shot["timestamps"][0]["first_frame_us"]
                if instant is None or not e.start * 1000 <= instant < e.end * 1000:
                    raise ValueError("所取帧不在题名的显示时间内，请换用稳定段内的 --at")
                notices = sorted(set(warnings + issues + shot["warnings"]))
                row.update(
                    status="inspect" if not notices else "font_or_tag_warning",
                    file=filename.name,
                    preview=f"frame-{suffix}/" + shot["frames"][0],
                    first_frame_us=instant,
                    warnings=notices,
                    fonts=shot["fonts"],
                )
    ready = [x for x in choices if x["status"] == "inspect"]
    summary = dict(
        id=e.i,
        source_lines=a.source_lines,
        previous_lines=len(layout_rows(doc, e)),
        trials=len(choices),
        ready_for_review=[x["file"] if original else x["size"] for x in ready],
    )
    if original and ready:
        tiles(dest, ready, summary)
    atomic(
        dest / "report.json",
        encode(
            dict(
                **summary,
                ass_sha256=sha(a.ass),
                at_ms=at,
                box=a.box,
                original_box=original,
                avoid=avoid,
                options=choices,
                scope="从已核原画框试排。仅检查指定的真实禁区，不自动把脸当禁区。正常观看尺寸下复核原字、层级、同屏字幕和表情。未改写原稿。",
            )
        ),
    )
    return summary


def tiles(dest, items, summary):
    """Two columns in stable order. Unavailable sides never shift to the opposite column."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        summary["comparisons"] = []
        return
    groups = {}
    for a in items:
        groups.setdefault((a["size"], a["requested_gap_px"]), {})[a["side"]] = a
    groups = list(groups.values())
    pages = []
    with Image.open(dest / items[0]["preview"]) as pic:
        w = min(pic.width, 700)
        h = round(pic.height * w / pic.width)
        if h > 1000:
            w = max(1, round(w * 1000 / h))
            h = 1000
    try:
        font = ImageFont.truetype("consola.ttf", 16)
    except OSError:
        font = ImageFont.load_default()
    for start in range(0, len(groups), 3):
        batch = groups[start : start + 3]
        out = Image.new("RGB", ((w + 8) * 2, (h + 36) * len(batch)), "#151922")
        pen = ImageDraw.Draw(out)
        for i, pair in enumerate(batch):
            for j, side in enumerate(("above", "below")):
                x = j * (w + 8) + 4
                y = i * (h + 36)
                if side not in pair:
                    pen.text((x + 6, y + 6), side + " - see report", font=font, fill="#c3c7ce")
                    continue
                a = pair[side]
                with Image.open(dest / a["preview"]) as pic:
                    out.paste(pic.resize((w, h), Image.Resampling.LANCZOS), (x, y + 30))
                pen.text(
                    (x + 6, y + 5),
                    f"{side}  /  fs {a['size']}   gap {a['gap_px']} px",
                    font=font,
                    fill="#c7efdf",
                )
        path = "compare-%02d.jpg" % (1 + len(pages))
        out.save(dest / path, quality=94, subsampling=0)
        pages.append(path)
    summary["comparisons"] = pages
