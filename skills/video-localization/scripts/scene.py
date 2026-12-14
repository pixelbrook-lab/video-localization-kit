"""Check evidence-bound speech points and composited ASS zones at real frame PTS."""

import re
import shutil
import tempfile
import unicodedata
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from common import atomic, encode, load, ms, run, sha
from cues import layout_rows, parse
from layout import geometry
from media import FF, meta, track


def plain(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def interval(row):
    x, y = map(ms, row)
    if x < 0 or y < x:
        raise ValueError("时间范围无效")
    return x, y


def bbox(rect, w, h):
    if len(rect) != 4 or not all(type(v) == int for v in rect):
        raise ValueError("矩形用四个整数 x0,y0,x1,y1")
    x, y, x1, y1 = rect
    if not (0 <= x < x1 <= w and 0 <= y < y1 <= h):
        raise ValueError("矩形不在脚本画布内")
    return tuple(rect)


def title_reference(spec, w, h):
    if not isinstance(spec, dict) or spec.get("side") not in ("above", "below"):
        raise ValueError("reference 需要对应原文的 box 和 side（above 或 below）")
    zone = bbox(spec["box"], w, h)
    tol = spec["center_tolerance_px"]
    gap = spec["gap_px"]
    if (
        type(tol) not in (int, float)
        or not 0 <= tol <= w
        or not isinstance(gap, list)
        or len(gap) != 2
        or any(type(n) != int for n in gap)
        or not 0 <= gap[0] <= gap[1] <= h
    ):
        raise ValueError("请给出非负中心容差和有效的原文间距范围")
    return zone, spec["side"], tol, gap


def alignment(rect, original, side):
    dx = (rect[0] + rect[2] - original[0] - original[2]) / 2
    gap = original[1] - rect[3] if side == "above" else rect[1] - original[3]
    return dx, gap


def require_display(data, stream, doc, w, h):
    """Only use a one-to-one ink grid if render would produce that same grid."""
    video = track(data, stream, "video")
    try:
        ratio = Fraction(video.get("display_aspect_ratio", "").replace(":", "/"))
        if ratio <= 0:
            raise ValueError()
    except (ZeroDivisionError, ValueError):
        ratio = Fraction(video["width"], video["height"])
    actual = max(2, round(w / float(ratio) / 2) * 2)
    if (
        w % 2
        or actual != h
        or any(
            int(doc.info.get("layoutres" + k, doc.info["playres" + k]))
            != int(doc.info["playres" + k])
            for k in ("x", "y")
        )
    ):
        raise ValueError(
            f"实际显示比例与脚本坐标不一致。当前画布 {w}×{h}，显示比例 {ratio}。先用独立副本按显示比例校准位置、样式和原文框，再核实片源。"
        )
    if abs(float(data["format"].get("start_time", 0))) > 0.002:
        raise ValueError("原文位置核验前先校准非零起点的时间基")


def observe(temp, data, stream, w, h, t0, t1, boxes):
    """A single libass instance renders the entire frame. Measure independent crops afterwards."""
    before = max(0, t0 - 220)
    pipes = "".join(f"[c{k}]" for k in range(len(boxes)))
    filt = (
        f"[0:{stream}]scale={w}:{h},setsar=1,setpts=PTS+round({before}/(1000*TB)),format=yuva420p,"
        "lut=a=0,ass=sub.ass:fontsdir=fonts:alpha=1,alphaextract,settb=AVTB,"
        f"split={len(boxes)}{pipes}"
    )
    for k, (x, y, xx, yy) in enumerate(boxes):
        out = "[f]" if not k else ",nullsink"
        filt += f";[c{k}]crop={xx - x}:{yy - y}:{x}:{y}:exact=1,bbox@r{k}=min_val=1" + out
    log = run(
        FF
        + [
            "-v",
            "info",
            "-xerror",
            "-nostats",
            "-ss",
            f"{before / 1000:.3f}",
            "-t",
            f"{(t1 + 180 - before) / 1000:.3f}",
            "-i",
            data["path"],
            "-filter_complex",
            filt,
            "-map",
            "[f]",
            "-fps_mode",
            "passthrough",
            "-f",
            "null",
            "-",
        ],
        cwd=temp,
        timeout=600,
    ).stderr
    seen = defaultdict(list)
    alerts = set()
    for line in log.splitlines():
        if re.search(
            r"glyph .*not found|failed to find|failed to parse|fontselect: failed|subtitle has a new|invalid style",
            line,
            re.I,
        ):
            alerts.add(line.split("]")[-1][:240])
        m = re.search(r"\[bbox@r(\d+) [^\]]+\]\s+n:\d+\s+pts:\s*(-?\d+)", line)
        if not m:
            continue
        k, t = int(m[1]), int(m[2]) // 1000
        rect = re.search(r"x1:(\d+) x2:(\d+) y1:(\d+) y2:(\d+)", line)
        xy = None
        if rect:
            x, y, _, _ = boxes[k]
            xy = (int(rect[1]) + x, int(rect[3]) + y, int(rect[2]) + x + 1, int(rect[4]) + y + 1)
        seen[k].append((t, xy))
    if len(seen) != len(boxes) or not all(seen.values()):
        raise ValueError("未读到所有区域的真实帧。检查 FFmpeg bbox、alphaextract 和片段起止")
    return seen, sorted(alerts)


def scene(a):
    plan = load(a.plan)
    doc = parse(a.ass)
    if not isinstance(plan, dict) or doc.issues or not doc.events:
        raise ValueError("需要可解析的 ASS 和 JSON 对象")
    data = meta(a.video)
    track(data, a.stream, "video")
    w, h = int(doc.info["playresx"]), int(doc.info["playresy"])
    if plan.get("canvas") != [w, h] or min(w, h) < 32 or max(w, h) > 8192:
        raise ValueError("给出与当前脚本一致的 canvas，变更后重新定区域")
    if Path(a.out).exists():
        raise ValueError("请使用新报告路径")
    end = round(float(data["format"].get("duration", 0)) * 1000)
    if not (plan.get("cues") or plan.get("regions")):
        raise ValueError("没有检查点")
    failures = []
    hits = {}
    keys = set()
    intervals = []
    samples = []
    pairs = []
    line_checks = []
    limits = {}
    isolate = {}
    isolated = []
    references = {}
    placements = []
    if any("reference" in row for row in plan.get("cues", [])):
        require_display(data, a.stream, doc, w, h)

    def fail(k, why, actual=None):
        failures.append(dict(key=k, issue=why, actual=actual))

    def register(r):
        if not isinstance(r, dict) or not str(r.get("reason", "")).strip():
            raise ValueError("检查点需说明听辨或画面依据 reason")
        k = r.get("key")
        if not isinstance(k, str) or not k.strip() or k in keys:
            raise ValueError("检查点需要唯一 key")
        keys.add(k)
        return k

    for r in plan.get("cues", []):
        k = register(r)
        txt = plain(r["text"])
        near = ms(r["at"])
        radius = ms(r.get("radius", 2))
        if not txt or not set(r).intersection(
            {
                "start",
                "end",
                "speaker",
                "style",
                "lane",
                "box",
                "whole",
                "source_lines",
                "reference",
            }
        ):
            raise ValueError("每条台词至少指定一个检查条件")
        if r.get("fixed") and "box" not in r:
            raise ValueError("fixed 需要给出实际检测区域 box：" + k)
        if r.get("lane", "bottom") not in ("bottom", "top", "other"):
            raise ValueError("无效的 lane：" + k)
        matches = [
            e
            for e in doc.events
            if (plain(e.text) == txt if r.get("whole") else txt in plain(e.text))
            and e.end >= near - radius
            and e.start <= near + radius
        ]
        if len(matches) > 1:
            matches = [
                c
                for c in matches
                if ("style" not in r or c.style == r["style"])
                and ("speaker" not in r or c.name == r["speaker"])
            ]
        if len(matches) != 1:
            fail(k, "missing" if not matches else "ambiguous", [e.i for e in matches])
            continue
        e = matches[0]
        hits[k] = e
        if "approved_lines" in r and "source_lines" not in r:
            raise ValueError("行数例外需要记录原题行数 source_lines")
        if "source_lines" in r:
            reference = r["source_lines"]
            want = r.get("approved_lines", reference)
            if any(type(n) != int or n < 1 for n in (reference, want)):
                raise ValueError("原画和译文行数须为正整数")
            if reference != want and not str(r.get("line_reason") or "").strip():
                raise ValueError("行数有意变化时写明 line_reason")
            rows = layout_rows(doc, e)
            line_checks.append(
                dict(
                    key=k,
                    id=e.i,
                    source_lines=reference,
                    expected_lines=want,
                    explicit_lines=len(rows),
                    exception=r.get("line_reason"),
                )
            )
            if len(rows) != want or any(not row.strip() for row in rows):
                fail(k, "line_count", dict(expected=want, actual=len(rows)))
        if "max_ink_height" in r:
            v = r["max_ink_height"]
            if "box" not in r or type(v) != int or not 0 < v <= h:
                raise ValueError("max_ink_height 需搭配 box 和有效的像素高度")
            limits[k] = v
        for name, v in [("start", e.start), ("end", e.end)]:
            if name in r:
                l, u = interval(r[name])
                if not l <= v <= u:
                    fail(k, name + "_outside_ms", v)
        if "speaker" in r and r["speaker"] != e.name:
            fail(k, "speaker", e.name)
        if "style" in r and r["style"] != e.style:
            fail(k, "style", e.style)
        if "lane" in r:
            g = geometry(doc, e)
            if not g:
                fail(k, "no_anchor")
            else:
                lane = (
                    "top"
                    if g["anchor"] == 8 and g["y"] < 0.14 * h
                    else "bottom"
                    if g["anchor"] == 2 and g["y"] > 0.84 * h
                    else "other"
                )
                if abs(g["x"] - w * 0.5) > w * 0.04 or g["motion"]:
                    lane = "other"
                if r["lane"] != lane:
                    fail(k, "lane", g)
        if "reference" in r:
            references[k] = title_reference(r["reference"], w, h)
            if e.start < 0 or e.end <= e.start or end and e.end > end + 1:
                raise ValueError("原文对应的题名时段超出片长或倒置 " + k)

            # libass can move same-layer captions when it lays out other unpositioned cues.
            def positioned(c):
                return bool(
                    re.search(r"\\(?:pos|move)\s*\(", "".join(re.findall(r"\{([^{}]*)\}", c.raw)))
                )

            if not positioned(e):
                others = [
                    c.i
                    for c in doc.events
                    if c.i != e.i
                    and int(c.layer) == int(e.layer)
                    and e.start < c.end
                    and c.start < e.end
                    and not positioned(c)
                ]
                if others:
                    fail(k, "automatic_collision_unverified", others)
            isolate[k] = (e, (0, 0, w, h), bool(r.get("fixed")))
        if "box" in r:
            intervals.append(
                (e.start, e.end, k, bbox(r["box"], w, h), "visible", bool(r.get("fixed")))
            )
            if "source_lines" in r or "max_ink_height" in r or k in references:
                isolate[k] = (e, bbox(r["box"], w, h), bool(r.get("fixed")))
    for r in plan.get("pairs", []):
        k = register(r)
        left, right = r["keys"]
        if left not in hits or right not in hits:
            fail(k, "pair_unresolved")
            continue
        x, y = hits[left], hits[right]
        if x.i == y.i:
            fail(k, "merged_turns")
            continue
        if not ("gap_ms" in r or "overlap_ms" in r):
            raise ValueError("两人交接请提供 gap_ms 或 overlap_ms 区间")
        gap = y.start - x.end
        overlap = max(0, min(x.end, y.end) - max(x.start, y.start))
        if y.start < x.start:
            fail(k, "speaker_order")
        for field, value in [("gap_ms", gap), ("overlap_ms", overlap)]:
            if field not in r:
                continue
            lo, hi = r[field]
            if type(lo) != int or type(hi) != int or lo > hi or (field == "overlap_ms" and lo < 0):
                raise ValueError(field + " 需要两个有序的毫秒整数，交叠时长不能为负")
            if not lo <= value <= hi:
                fail(k, "turn_" + field, value)
        if r.get("different_speakers") and (not x.name or not y.name or x.name == y.name):
            fail(k, "speaker_not_distinct")
        if overlap:
            for it in [left, right]:
                if not any(row[2] == it for row in intervals):
                    fail(k, "overlap_without_zone", it)
            if all(any(row[2] == it for row in intervals) for it in (left, right)):
                a1, b1 = (next(row[3] for row in intervals if row[2] == it) for it in (left, right))
                if not (a1[0] >= b1[2] or b1[0] >= a1[2] or a1[1] >= b1[3] or b1[1] >= a1[3]):
                    fail(k, "overlapping_read_zones")
        pairs.append(dict(key=k, ids=[x.i, y.i], gap_ms=gap, overlap_ms=overlap))
    for r in plan.get("regions", []):
        k = register(r)
        lo, hi = interval(r["when"])
        if r["expect"] not in ("clear", "visible"):
            raise ValueError("expect 只接受 clear 或 visible")
        intervals.append((lo, hi, k, bbox(r["box"], w, h), r["expect"], bool(r.get("fixed"))))
    batches = []
    for task in sorted(intervals):
        lo, hi = task[:2]
        if hi <= lo or end and hi > end + 1:
            raise ValueError("检查时段超出片长或倒置 " + task[2])
        if (
            not batches
            or lo > batches[-1][1] + 350
            or len(batches[-1][2]) >= 8
            or hi - batches[-1][0] > 25000
        ):
            batches.append([lo, hi, [task]])
        else:
            batches[-1][1] = max(batches[-1][1], hi)
            batches[-1][2].append(task)
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        (t / "fonts").mkdir()
        shutil.copyfile(a.ass, t / "sub.ass")
        for n, f in enumerate(a.font or []):
            p = Path(f)
            if p.suffix.lower() not in (".ttc", ".ttf", ".otc", ".otf"):
                raise ValueError("请指定字体文件")
            shutil.copyfile(p, t / "fonts" / (str(n) + p.suffix))
        for lo, hi, jobs in batches:
            frames, alerts = observe(t, data, a.stream, w, h, lo, hi, [i[3] for i in jobs])
            if alerts:
                fail("render", "font_or_tag", alerts[:10])
            for index, (s, b, k, rect, expect, stable) in enumerate(jobs):
                part = [(v, p) for v, p in frames[index] if s <= v < b]
                bad = [v for v, p in part if bool(p) != (expect == "visible")]
                boxes = {p for v, p in part if p}
                if not part:
                    fail(k, "no_frame")
                if bad:
                    fail(k, "unexpected_pixels" if expect == "clear" else "empty_zone", bad[:6])
                if stable and len(boxes) > 1:
                    fail(k, "position_varies", len(boxes))
                height = max((q[3] - q[1] for q in boxes), default=0)
                if k in limits and height > limits[k]:
                    fail(k, "ink_too_tall", dict(actual=height, maximum=limits[k]))
                if expect == "visible" and any(
                    q[0] <= rect[0] or q[1] <= rect[1] or q[2] >= rect[2] or q[3] >= rect[3]
                    for q in boxes
                ):
                    fail(k, "touches_zone_edge")
                samples.append(
                    dict(
                        key=k,
                        frames=len(part),
                        bad=len(bad),
                        first_ms=part[0][0] if part else None,
                        last_ms=part[-1][0] if part else None,
                        distinct_boxes=len(boxes),
                        max_ink_height=height,
                    )
                )
        if isolate:
            rows = Path(a.ass).read_text(encoding="utf-8-sig").splitlines(keepends=True)
            all_events = {cue.line for cue in doc.events}
        for k, (cue, zone, fixed) in isolate.items():
            if cue.start < 0 or cue.end <= cue.start or end and cue.end > end + 1:
                raise ValueError("独立渲染时段超出片长或倒置 " + k)
            # Another caption in the expected region must never stand in for the title.
            alone = "".join(
                s for i, s in enumerate(rows, 1) if i == cue.line or i not in all_events
            )
            (t / "sub.ass").write_text(alone, encoding="utf-8-sig")
            obs, alerts = observe(t, data, a.stream, w, h, cue.start, cue.end, [(0, 0, w, h)])
            if alerts:
                fail(k, "isolated_font_or_tag", alerts[:6])
            part = [(v, q) for v, q in obs[0] if cue.start <= v < cue.end]
            boxes = {q for v, q in part if q}
            missed = [
                v
                for v, q in part
                if not q
                or not (zone[0] < q[0] and zone[1] < q[1] and q[2] < zone[2] and q[3] < zone[3])
            ]
            if not part or missed:
                fail(k, "isolated_missing_or_outside", missed[:6])
            if fixed and len(boxes) > 1:
                fail(k, "isolated_position_varies", len(boxes))
            if k in references and boxes:
                original, side, tol, allowed = references[k]
                measurements = [alignment(b, original, side) for b in boxes]
                offset = max(abs(x) for x, y in measurements)
                gaps = [y for x, y in measurements]
                actual = [min(gaps), max(gaps)]
                if offset > tol:
                    fail(k, "title_center_offset", offset)
                if actual[0] < allowed[0] or actual[1] > allowed[1]:
                    fail(k, "title_side_or_gap", actual)
                placements.append(
                    dict(
                        key=k,
                        reference_box=original,
                        side=side,
                        frames=len(part),
                        max_center_error_px=offset,
                        gap_px=actual,
                    )
                )
            isolated.append(
                dict(
                    key=k,
                    id=cue.i,
                    frames=len(part),
                    bad=len(missed),
                    distinct_boxes=len(boxes),
                    bounds=sorted(boxes)[:6],
                )
            )
    result = dict(
        checks=len(keys), matches=len(hits), rendered_regions=len(samples), failures=len(failures)
    )
    atomic(
        a.out,
        encode(
            dict(
                **result,
                ass_sha256=sha(a.ass),
                plan_sha256=sha(a.plan),
                video=data["path"],
                stream=a.stream,
                events={k: e.i for k, e in hits.items()},
                pairs=pairs,
                samples=samples,
                details=failures,
                line_checks=line_checks,
                isolated=isolated,
                placements=placements,
                scope="按已核原文框检查实际墨迹中心、方向、间距和显示帧。原画的文字归属、表情、构图及阅读体验需目测。",
            )
        ),
    )
    return result
