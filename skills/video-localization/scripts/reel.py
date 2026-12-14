"""Single local HTML review page made from verified embedded ASS and optional source audio."""

import base64
import html
import json
import re
import tempfile
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from common import ROOT, atomic, load, ms, run, sha, stamp
from cues import parse
from media import FF, extract, meta, track
from sheets import filtername


def js(obj):
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("&", r"\u0026")
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
    )


def reel(a):
    plan = load(a.plan)
    d = meta(a.video)
    v = track(d, a.stream, "video")
    s = track(d, a.subtitle_stream, "subtitle")
    audio = a.audio_stream
    if audio is not None:
        track(d, audio, "audio")
    if (
        s["codec_name"] not in ("ass", "ssa")
        or abs(float(d["format"].get("start_time", 0))) > 0.002
    ):
        raise ValueError("回看页请用原点归零且内封 ASS/SSA 的成片")
    if not isinstance(plan, dict) or not isinstance(plan.get("cases"), list) or not plan["cases"]:
        raise ValueError("请提供含非空 cases 数组的 JSON 方案")
    if not str(plan.get("title", "")).strip():
        raise ValueError("需填写页面标题 title")
    dest = Path(a.out)
    if dest.suffix.lower() != ".html" or dest.exists():
        raise ValueError("请给出新的 .html 文件名")
    rank = [x["index"] for x in d["streams"] if x["codec_type"] == "subtitle"].index(
        a.subtitle_stream
    )
    try:
        dar = Fraction(v["display_aspect_ratio"].replace(":", "/"))
    except (KeyError, ValueError, ZeroDivisionError):
        dar = Fraction(v["width"], v["height"])
    if not 0.3 < float(dar) < 4.9:
        raise ValueError("请确认显示比例")
    width = round(min(750, 960 * dar) / 2) * 2
    height = round(width / dar / 2) * 2
    w = round(min(900, 1200 * dar) / 2) * 2
    h = round(w / dar / 2) * 2
    rows = []
    groups = []
    blobs = []
    size = 0
    alerts = set()
    durations = []
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        sub = td / ("track." + s["codec_name"])
        extract(SimpleNamespace(video=d["path"], stream=a.subtitle_stream, out=sub))
        doc = parse(sub)
        if doc.issues:
            raise ValueError("内封字幕损坏，先处理解析问题")
        for n, item in enumerate(plan["cases"]):
            if not isinstance(item, dict):
                raise ValueError("请逐条填写回看方案")
            lo, hi, focus = (ms(item[k]) for k in ("start", "end", "at"))
            if (
                not lo <= focus < hi <= round(float(d["format"]["duration"]) * 1000)
                or hi - lo < 300
            ):
                raise ValueError("回看时间越界，或短于 300 毫秒，第 " + str(n + 1) + " 条")
            g = str(item.get("group", "复核"))
            if g not in groups:
                groups.append(g)
            ids = [e.i for e in doc.events if e.start < hi and e.end > lo]
            active = [e.i for e in doc.events if e.start <= focus < e.end]
            label = "、".join(str(i) for i in active) or "空拍"
            key = f"clip{n:04d}"
            rows.append(
                dict(
                    key=key,
                    g=groups.index(g),
                    title=str(item["title"]),
                    lo=lo / 1000,
                    hi=hi / 1000,
                    focus=focus / 1000,
                    ids=label,
                    tag=f"{(hi - lo) / 1000:g} 秒",
                    note=str(item["detail"]),
                    edit="本段字幕 "
                    + ("、".join("#" + str(i) for i in ids) or "无")
                    + "　·　"
                    + stamp(lo)[3:8]
                    + " 至 "
                    + stamp(hi)[3:8],
                )
            )
        for r in rows:
            dst = td / (r["key"] + ".mp4")
            vf = (
                f"scale={w}:{h}:flags=lanczos,setsar=1,setpts=PTS+round({r['lo']}/TB),"
                f"subtitles=filename={filtername(d['path'])}:si={rank},setpts=PTS-round({r['lo']}/TB),"
                f"scale={width}:{height}:flags=lanczos,setsar=1"
            )
            cmd = FF + [
                "-v",
                "warning",
                "-xerror",
                "-ss",
                str(r["lo"]),
                "-t",
                f"{r['hi'] - r['lo']:.3f}",
                "-i",
                d["path"],
                "-map",
                f"0:{a.stream}",
            ]
            cmd += (
                ["-an"]
                if audio is None
                else ["-map", f"0:{audio}", "-c:a", "aac", "-ac", "2", "-b:a", "128k"]
            )
            log = run(
                cmd
                + [
                    "-map_metadata",
                    "-1",
                    "-map_chapters",
                    "-1",
                    "-sn",
                    "-vf",
                    vf,
                    "-pix_fmt",
                    "yuv420p",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-threads:v",
                    "4",
                    "-crf",
                    "19",
                    "-enc_time_base:v",
                    "filter",
                    "-video_track_timescale",
                    "1000",
                    "-fps_mode",
                    "passthrough",
                    "-movflags",
                    "+faststart",
                    dst,
                ],
                cwd=td,
                timeout=1200,
            ).stderr
            alerts.update(
                x.split("]")[-1].strip()
                for x in log.splitlines()
                if re.search("glyph .*not found|fontselect: failed|failed to parse", x, re.I)
            )
            md = meta(dst)
            if [x["codec_type"] for x in md["streams"]] != (
                ["video"] if audio is None else ["video", "audio"]
            ) or abs(float(md["format"]["duration"]) - (r["hi"] - r["lo"])) > 0.16:
                raise ValueError("片段流或时长异常 " + r["key"])
            check = {}
            for st in md["streams"]:
                actual_start = float(st["start_time"])
                actual_end = actual_start + float(st["duration"])
                if abs(actual_start) > 0.11 or abs(actual_end - (r["hi"] - r["lo"])) > 0.12:
                    raise ValueError(
                        f"{r['key']} {st['codec_type']} 轨起止异常 {actual_start:.3f}–{actual_end:.3f}，请核查是否缺头少尾"
                    )
                check[st["codec_type"]] = [round(actual_start, 5), round(actual_end, 5)]
            durations.append(check)
            b = dst.read_bytes()
            size += len(b)
            blobs.append(
                f'<script id="mp4_{r["key"]}" type="application/octet-stream">'
                + base64.b64encode(b).decode("ascii")
                + "</script>"
            )
        poster = td / "start.jpg"
        run(
            FF
            + [
                "-v",
                "error",
                "-i",
                td / (rows[0]["key"] + ".mp4"),
                "-frames:v",
                "1",
                "-update",
                "1",
                "-q:v",
                "2",
                poster,
            ]
        )
        bag = dict(
            TITLE=html.escape(str(plan["title"])),
            SUB=html.escape(str(plan.get("subtitle", "字幕回看"))),
            SOUND="含原声" if audio is not None else "静音",
            COUNT=str(len(rows)),
            GROUPS=js(groups),
            ROWS=js(rows),
            MEDIA="\n".join(blobs),
            COVER="data:image/jpeg;base64," + base64.b64encode(poster.read_bytes()).decode("ascii"),
        )
        template = (ROOT / "assets" / "reel.html").read_text(encoding="utf-8")
        page = re.sub(r"__([A-Z]+)__", lambda m: bag[m[1]], template)
        atomic(dest, page)
    return dict(
        clips=len(rows),
        audio_stream=audio,
        subtitle_stream=a.subtitle_stream,
        width=width,
        height=height,
        font_alerts=sorted(alerts)[:12],
        media_bytes=size,
        html_sha256=sha(dest),
        clip_spans=durations,
    )
