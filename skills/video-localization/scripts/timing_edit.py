"""Time-only ASS and SRT revisions. Source files and non-time fields are immutable."""

import bisect
import hashlib
import re
from pathlib import Path

from common import atomic, encode, load, ms, sha, stamp
from timing_axis import lane, spoken, valid
from timing_signal import evidence


def timed(e):
    return bool(e.effect or re.search(r"\\(?:[kK]|t\s*\(|move\s*\(|fad(?:e)?\s*\()", e.raw))


def number(n):
    if type(n) != int:
        raise ValueError("所有时间和序号使用整数，时间单位毫秒")
    return n


def order(e):
    return (e.style, e.name, e.layer, e.raw, e.margins, e.effect)


def change_text(path, doc, changes):
    ext = Path(path).suffix.lower()
    data = Path(path).read_bytes()
    bom = data.startswith(b"\xef\xbb\xbf")
    body = data.decode("utf-8-sig")
    rows = body.splitlines(keepends=True)
    pattern = r"(?:\d+:)?\d{1,2}:\d\d[.,]\d{1,3}"
    if ext == ".ass":
        loc = {}
        section = ""
        for n, x in enumerate(rows):
            if x.strip().startswith("["):
                section = x.strip().lower()
            if section == "[events]" and x.strip().lower().startswith("format:"):
                fields = [z.strip().lower() for z in x.split(":", 1)[1].strip().split(",")]
                loc[n] = fields
        for e in doc.events:
            if e.i not in changes:
                continue
            i = e.line - 1
            fmt = loc[max(k for k in loc if k < i)]
            line = rows[i]
            first, rest = line.split(":", 1)
            parts = rest.split(",", len(fmt) - 1)
            if first.strip().lower() != "dialogue" or len(parts) != len(fmt):
                raise ValueError("事件列不完整")
            for field, val, before in zip(("start", "end"), changes[e.i], (e.start, e.end)):
                if val == before:
                    continue
                col = fmt.index(field)
                if ms(parts[col].strip()) != before:
                    raise ValueError("原事件字段发生变化")
                parts[col] = parts[col].replace(parts[col].strip(), stamp(val, True), 1)
            rows[i] = first + ":" + ",".join(parts)
    elif ext == ".srt":
        time = re.compile(r"^(\s*)(" + pattern + r")(\s*-->\s*)(" + pattern + r")(.*)$")
        ids = []
        for i, x in enumerate(rows):
            m = time.match(x.rstrip("\r\n"))
            if m and (
                i == 0
                or not rows[i - 1].strip()
                or (rows[i - 1].strip().isdigit() and (i == 1 or not rows[i - 2].strip()))
            ):
                ids.append((i, m))
        if len(ids) != len(doc.events):
            raise ValueError("SRT 结构不明确，不能安全替换时间")
        for e, (i, m) in zip(doc.events, ids):
            if e.i not in changes:
                continue
            if (ms(m[2]), ms(m[4])) != (e.start, e.end):
                raise ValueError("SRT 时间字段不匹配")
            x = rows[i]
            for k, val, old in ((4, changes[e.i][1], e.end), (2, changes[e.i][0], e.start)):
                if val != old:
                    x = x[: m.start(k)] + stamp(val) + x[m.end(k) :]
            rows[i] = x
    else:
        raise ValueError("仅支持 UTF-8 ASS 和 SRT")
    return (b"\xef\xbb\xbf" if bom else b"") + "".join(rows).encode("utf8")


def checkhash(plan, file):
    if plan.get("subtitle_sha256") != sha(file):
        raise ValueError("字幕基准版本不同，请重新核对计划")


def prepare(a):
    doc = valid(a.file)
    plan = load(a.plan)
    checkhash(plan, a.file)
    z = evidence(a.evidence) if a.evidence else None
    if z:
        duration = z["duration_ms"]
        if (
            plan.get("media_sha256") != z["video_sha256"]
            or type(plan.get("audio_stream")) != int
            or plan["audio_stream"] != z["audio_stream"]
        ):
            raise ValueError("计划绑定的视频或音轨不符")
        if "evidence_sha256" in plan and plan["evidence_sha256"] != sha(
            Path(a.evidence) / "evidence.json"
        ):
            raise ValueError("计划绑定的特征版本不符")
    elif plan.get("media_sha256") or "audio_stream" in plan:
        raise ValueError("计划绑定了媒体，请同时给出 --evidence")
    else:
        duration = number(plan["duration_ms"])
    if duration <= 0:
        raise ValueError("缺少片长")
    if a.write and Path(a.write).suffix.lower() != Path(a.file).suffix.lower():
        raise ValueError("保持源字幕扩展名")
    dests = [Path(f).resolve() for f in [a.out, a.write] if f]
    if len(set(dests)) != len(dests) or any(f.exists() for f in dests):
        raise ValueError("为新字幕和记录分别选择未占用的路径")
    if any(x in y.parents for x in dests for y in dests):
        raise ValueError("输出文件不得作为另一输出的目录")
    for dst in dests:
        if any(p.exists() and not p.is_dir() for p in dst.parents):
            raise ValueError("输出目录与现有文件冲突")
    req = {}
    rows = []
    alerts = []
    block = []
    ass = Path(a.file).suffix.lower() == ".ass"
    pts = z["frame_ms"] if z else []
    for item in plan.get("edits", []):
        i = number(item["id"])
        if not 1 <= i <= len(doc.events) or i in req:
            raise ValueError("事件编号越界或重复")
        e = doc.events[i - 1]
        if list(map(number, item["from_ms"])) != [e.start, e.end]:
            raise ValueError("字幕原时间不符 " + str(i))
        new = tuple(map(number, item["to_ms"]))
        if not 0 <= new[0] < new[1] <= duration or len(new) != 2:
            raise ValueError("越过片长、负时刻或倒轴 " + str(i))
        if ass and any(x % 10 for x in new):
            raise ValueError("ASS 时间请对齐至 10 毫秒")
        if not str(item.get("reason") or "").strip():
            raise ValueError("须记录改轴依据")
        if e.kind != "line" or timed(e):
            raise ValueError("画面字、歌词、译注、动画或效果事件应单独校时 " + str(i))
        if list(new) == [e.start, e.end]:
            raise ValueError("无需修改的事件请移出计划")
        req[i] = new
        if pts and bisect.bisect_left(pts, new[0]) == bisect.bisect_left(pts, new[1]):
            block.append([i, "no_frame"])
        if pts and [bisect.bisect_left(pts, t) for t in new] == [
            bisect.bisect_left(pts, t) for t in (e.start, e.end)
        ]:
            block.append([i, "unchanged_display_frames"])
        if new[1] - new[0] < 500:
            block.append([i, "under_500_ms"])
        elif new[1] - new[0] < 800:
            alerts.append([i, "short"])
        rate = 1000 * len("".join(e.text.split())) / (new[1] - new[0])
        if rate > 12 and rate > e.cps:
            block.append([i, "too_fast"])
        elif rate > 9:
            alerts.append([i, "check_rate"])
        rows.append(
            dict(
                **item,
                text=e.text,
                style=e.style,
                start_delta=new[0] - e.start,
                end_delta=new[1] - e.end,
                cps=round(rate, 2),
                first_frame=bisect.bisect_left(pts, new[0]) if pts else None,
                frame_count=bisect.bisect_left(pts, new[1]) - bisect.bisect_left(pts, new[0])
                if pts
                else None,
            )
        )
    if not req:
        raise ValueError("空计划不另写字幕")
    lines = spoken(doc)

    def when(e):
        return req.get(e.i, (e.start, e.end))

    for side in ("main", "secondary"):
        group = [e for e in lines if lane(e) == side]
        for left, right in zip(group, group[1:]):
            if left.i not in req and right.i not in req:
                continue
            a1, b1 = when(left)
            a2, b2 = when(right)
            if a2 < a1:
                block.append([left.i, right.i, "inversion"])
            if 0 < a2 - b1 <= 100 and a2 - b1 != right.start - left.end:
                block.append([left.i, right.i, "new_flash"])
            elif 0 < a2 - b1 < 220:
                alerts.append([left.i, right.i, "short_gap"])
    for e in lines:
        if e.i not in req:
            continue
        x, y = when(e)
        for f in lines:
            if e.i == f.i or f.i in req and e.i > f.i:
                continue
            a1, b1 = when(f)
            overlap = max(0, min(y, b1) - max(x, a1))
            old = max(0, min(e.end, f.end) - max(e.start, f.start))

            def relation(u, v):
                return (u > v) - (u < v)

            reorder = (
                old > 0
                and overlap > 0
                and (relation(e.start, f.start), relation(e.end, f.end))
                != (relation(x, a1), relation(y, b1))
            )
            if old == overlap and not reorder:
                continue
            if lane(e) == lane(f) and overlap > old:
                block.append([e.i, f.i, "new_same_lane_collision"])
            elif (reorder or bool(old) != bool(overlap)) and not any(
                set(row.get("ids", [])) == {e.i, f.i} and str(row.get("reason") or "").strip()
                for row in plan.get("reviewed_pairs", [])
            ):
                block.append([e.i, f.i, "changed_overlap_relation"])
            else:
                alerts.append([e.i, f.i, "overlap_ms", old, overlap])
    newbytes = change_text(a.file, doc, req)
    import tempfile

    with tempfile.TemporaryDirectory() as temp:
        f = Path(temp) / ("trial" + Path(a.file).suffix)
        f.write_bytes(newbytes)
        check = valid(f)
        if (
            check.info != doc.info
            or check.styles != doc.styles
            or len(check.events) != len(doc.events)
        ):
            raise ValueError("时间以外的结构出现变化")
        for u, v in zip(doc.events, check.events):
            if order(u) != order(v) or (v.start, v.end) != when(u):
                raise ValueError("非时间字段变化或新时码读回错误")
    result = dict(
        edited=len(req),
        blocks=len(block),
        reviews=len(alerts),
        written=bool(a.write and not block),
        output_sha256=hashlib.sha256(newbytes).hexdigest(),
    )
    report = encode(
        dict(
            **result,
            subtitle_sha256=sha(a.file),
            plan_sha256=sha(a.plan),
            media_sha256=plan.get("media_sha256"),
            audio_stream=plan.get("audio_stream"),
            duration_ms=duration,
            rows=rows,
            blocking=block,
            review=alerts,
            scope="只更改计划中对白的时间。标题、动效、歌词、口播揭晓和背景声仍需核实画面及原声。",
        )
    )
    checkhash(plan, a.file)
    if a.write and not block:
        import os

        tasks = [(Path(a.write), newbytes), (Path(a.out), report.encode("utf8"))]
        created = []
        staged = []
        try:
            for path, b in tasks:
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fh:
                    staged.append((path, Path(fh.name)))
                    fh.write(b)
                    fh.flush()
                    os.fsync(fh.fileno())
            for path, tmp in staged:
                os.link(tmp, path)
                created.append((path, tmp))
        except BaseException:
            for path, tmp in created:
                if path.exists() and path.samefile(tmp):
                    path.unlink()
            raise
        finally:
            for path, tmp in staged:
                tmp.unlink(missing_ok=True)
    else:
        atomic(a.out, report)
    return result


def curve(a):
    doc = valid(a.file)
    source = load(a.segments)
    checkhash(source, a.file)
    spans = source["sections"]
    tail = -1
    changes = []
    cross = []
    if not spans:
        raise ValueError("需要已经核过的区间和起止偏移")
    ass = Path(a.file).suffix.lower() == ".ass"
    q = 10 if ass else 1
    for row in spans:
        x, y = map(number, row["interval_ms"])
        u, v = map(number, row["offset_ms"])
        if (
            x < tail
            or x < 0
            or x >= y
            or y - x + v - u <= 0
            or not str(row.get("reason") or "").strip()
        ):
            raise ValueError("区间重叠、倒置或缺少实测依据")
        tail = y

        def project(t):
            return round((t + u + (t - x) * (v - u) / (y - x)) / q) * q

        for e in spoken(doc):
            if e.start >= y or e.end <= x:
                continue
            if not x <= e.start < e.end <= y or timed(e):
                cross.append(e.i)
                continue
            dest = [project(e.start), project(e.end)]
            if dest != [e.start, e.end]:
                changes.append(
                    dict(id=e.i, from_ms=[e.start, e.end], to_ms=dest, reason=row["reason"])
                )
    values = {
        k: source[k]
        for k in (
            "subtitle_sha256",
            "media_sha256",
            "audio_stream",
            "duration_ms",
            "evidence_sha256",
        )
        if k in source
    }
    atomic(
        a.out,
        encode(
            dict(
                **values,
                edits=changes,
                review_ids=sorted(set(cross)),
                segment_sha256=sha(a.segments),
            )
        ),
    )
    return dict(proposed=len(changes), boundary_or_animated=sorted(set(cross)))
