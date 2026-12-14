"""Inspect actual subtitles over sampled video frames. Never treat export as visual review."""

import bisect
import collections
import html
import json
import math
import re
import shutil
import subprocess as sp
import tempfile
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from common import atomic, encode, ms, run, sha, stamp
from cues import parse
from media import FF, extract, meta, track


def select_expr(seq):
    if len(seq) <= 10:
        return "(" + "+".join(f"eq(n,{x})" for x in seq) + ")"
    k = len(seq) // 2
    return f"if(lt(n,{seq[k]}),{select_expr(seq[:k])},{select_expr(seq[k:])})"


def frame_times(d, stream):
    z = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-threads",
                "6",
                "-select_streams",
                str(stream),
                "-show_frames",
                "-show_entries",
                "frame=best_effort_timestamp:stream=time_base",
                "-of",
                "json",
                d["path"],
            ],
            timeout=7200,
        ).stdout
    )
    start = float(d["format"].get("start_time", 0))
    if abs(start) > 0.002:
        raise ValueError("非零容器起点，请先在副本中确认音画和内封字幕时间基准并归一化")
    # Compare exact source ticks with half-open millisecond cue intervals.
    tb = Fraction(z["streams"][0]["time_base"]) * 1000
    pts = []
    for frame in z["frames"]:
        field = frame.get("best_effort_timestamp")
        if type(field) != int:
            raise ValueError("有帧缺少可用时间戳，需要先核时基")
        pts.append(field * tb.numerator // tb.denominator)
    if not pts or pts != sorted(pts):
        raise ValueError("未读到单调画面时间，请先核对视频轨")
    return pts


def plan(doc, times, gap, extra):
    chosen = {0, len(times) - 1}
    unavailable = []
    cue_members = collections.defaultdict(list)
    for e in doc.events:
        i = bisect.bisect_left(times, e.start)
        j = bisect.bisect_left(times, e.end)
        if i == j:
            unavailable.append(e.i)
            continue
        chosen.add((i + j - 1) // 2)
        if (
            e.end - e.start >= 4100
            or e.kind in ("sign", "note")
            or e.style.casefold() == "secondary"
        ):
            chosen.update((i, j - 1))
    for n in extra:
        k = bisect.bisect_left(times, ms(n))
        if k == len(times):
            raise ValueError("额外抽帧时间超出范围 " + str(n))
        chosen.add(k)
    if gap:
        order = sorted(chosen)
        for i, j in zip(order, order[1:]):
            length = times[j] - times[i]
            parts = math.ceil(length / gap)
            for k in range(1, parts):
                chosen.add(bisect.bisect_left(times, times[i] + k * length / parts))
    selected = sorted(chosen)
    pt = [times[i] for i in selected]
    for e in doc.events:
        for k in range(bisect.bisect_left(pt, e.start), bisect.bisect_left(pt, e.end)):
            cue_members[selected[k]].append(e.i)
    return [dict(frame=i, ms=times[i], ids=cue_members[i]) for i in selected], unavailable


def filtername(path):
    # Two ffmpeg filter quoting levels. Filenames never go through a shell.
    raw = Path(path).resolve().as_posix().replace(":", r"\:").replace("'", r"\'")
    return "'" + raw.replace("'", "'\\''") + "'"


def sheet(a):
    from PIL import Image, ImageDraw, ImageFont

    d = meta(a.video)
    v = track(d, a.stream, "video")
    dest = Path(a.out).resolve()
    if dest.exists():
        raise ValueError("请选择新目录，保留上一次目测记录")
    if (
        not 160 <= a.width <= 1200
        or not (1 <= a.columns <= 8 and 1 <= a.rows <= 8)
        or not 0 <= a.gap <= 120
    ):
        raise ValueError("宽 160–1200，行列各 1–8，最大间隔 0–120 秒，0 只按事件抽帧")
    try:
        dar = Fraction(v["display_aspect_ratio"].replace(":", "/"))
    except (KeyError, ValueError, ZeroDivisionError):
        dar = Fraction(v["width"], v["height"])
    if not 0.25 < float(dar) < 5:
        raise ValueError("请核实显示比例")
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td)
        if a.ass:
            if Path(a.ass).suffix.lower() != ".ass":
                raise ValueError("外挂请先转成 ASS")
            path = temp / "captions.ass"
            shutil.copyfile(a.ass, path)
            vf = "subtitles=filename=captions.ass"
        else:
            t = track(d, a.subtitle_stream, "subtitle")
            if t["codec_name"] not in ("ass", "ssa"):
                raise ValueError("内封须为 ASS/SSA")
            path = temp / ("captions." + t["codec_name"])
            extract(SimpleNamespace(video=a.video, stream=a.subtitle_stream, out=path))
            rank = [s["index"] for s in d["streams"] if s["codec_type"] == "subtitle"].index(
                a.subtitle_stream
            )
            vf = "subtitles=filename=" + filtername(d["path"]) + ":si=" + str(rank)
        if a.font:
            (temp / "fonts").mkdir()
            for j, src in enumerate(a.font):
                ext = Path(src).suffix.lower()
                if ext not in (".ttf", ".otf", ".ttc", ".otc"):
                    raise ValueError("仅接收字体文件")
                shutil.copyfile(src, temp / "fonts" / f"f{j}{ext}")
            vf += ":fontsdir=fonts"
        doc = parse(path)
        if doc.issues or any(e.start >= e.end for e in doc.events):
            raise ValueError("请先排除字幕结构与时间错误")
        w = a.width
        h = round(w / dar / 2) * 2
        rw = max(w, min(1920, max(900, int(doc.info.get("playresx", 0)))))
        rw = (rw + 1) // 2 * 2
        rh = round(rw / dar / 2) * 2
        if w * h * a.columns * a.rows > 30000000 or rw * rh > 13500000:
            raise ValueError("请减小预览尺寸或拼图行列数")
        times = frame_times(d, a.stream)
        rows, missing = plan(doc, times, round(a.gap * 1000), a.at or [])
        count = a.columns * a.rows
        graph = (
            "select='"
            + select_expr([x["frame"] for x in rows])
            + "',scale="
            + str(rw)
            + ":"
            + str(rh)
            + ":flags=lanczos,setsar=1,"
            + vf
            + f",scale={w}:{h}:flags=lanczos,format=rgb24"
        )
        (temp / "vf.txt").write_text(graph, encoding="utf-8")
        graph_arg = ["-vf", graph]
        if len(graph) > 21000:
            version = run(["ffmpeg", "-version"]).stdout.splitlines()[0]
            major = re.search(r"version n?(\d+)\.", version)
            graph_arg = [
                "-filter_script:v" if major and int(major[1]) < 7 else "-/filter:v",
                "vf.txt",
            ]
        cmd = FF + [
            "-v",
            "info",
            "-nostats",
            "-xerror",
            "-i",
            d["path"],
            "-map",
            f"0:{a.stream}",
            *graph_arg,
            "-an",
            "-sn",
            "-fps_mode",
            "passthrough",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
        try:
            font = ImageFont.truetype("consola.ttf", 14)
        except OSError:
            font = ImageFont.load_default()
        dest.mkdir(parents=True)
        with (
            (dest / "decode.log").open("wb") as log,
            sp.Popen(cmd, cwd=temp, stdout=sp.PIPE, stderr=log, stdin=sp.DEVNULL) as pr,
        ):
            try:
                for pos, item in enumerate(rows):
                    b = pr.stdout.read(w * h * 3)
                    if len(b) != w * h * 3:
                        raise ValueError("画面数不符，查看本次目录的 decode.log，整批待复查")
                    slot = pos % count
                    if slot == 0:
                        sheet = Image.new(
                            "RGB", ((w + 2) * a.columns, (h + 22) * a.rows), "#14161a"
                        )
                        draw = ImageDraw.Draw(sheet)
                    item.update(page=pos // count + 1, cell=slot + 1)
                    x = slot % a.columns * (w + 2)
                    y = slot // a.columns * (h + 22)
                    sheet.paste(Image.frombytes("RGB", (w, h), b), (x, y))
                    tag = (
                        stamp(item["ms"]).replace(",", ".")
                        + "  "
                        + "+".join("#" + str(n) for n in item["ids"])
                    )
                    draw.text(
                        (x + 5, y + h + 2), tag[: max(18, w // 8 - 1)], font=font, fill="#e5ecf2"
                    )
                    if slot == count - 1 or pos == len(rows) - 1:
                        if slot < count - 1:
                            sheet = sheet.crop(
                                (0, 0, sheet.width, (slot // a.columns + 1) * (h + 22))
                            )
                        sheet.save(dest / f"{item['page']:03d}.jpg", quality=93, subsampling=0)
                if pr.stdout.read(1) or pr.wait() != 0:
                    raise ValueError("画面数异常，请检查 decode.log")
            finally:
                if pr.poll() is None:
                    pr.kill()
        log = (dest / "decode.log").read_text(encoding="utf-8", errors="replace")
        alerts = sorted(
            {
                s.split("]")[-1].strip()
                for s in log.splitlines()
                if re.search(
                    r"glyph .*not found|fontselect: failed|failed to find any fallback|error parsing|failed to parse",
                    s,
                    re.I,
                )
            }
        )
        summary = dict(
            events=len(doc.events),
            events_sampled=len({i for r in rows for i in r["ids"]}),
            frames_scanned=len(times),
            samples=len(rows),
            pages=rows[-1]["page"],
            no_frame_ids=missing,
            font_alerts=alerts[:20],
        )
        atomic(
            dest / "index.json",
            encode(
                dict(
                    **summary,
                    video_sha256=sha(d["path"]),
                    ass_sha256=sha(path),
                    video_stream=a.stream,
                    subtitle_stream=a.subtitle_stream,
                    native_render_size=[rw, rh],
                    page_size=count,
                    entries=rows,
                    scope="只记已抽帧及预计同屏编号。抽帧覆盖不证明实际可见、节奏正确、画面已经逐页看过或声音已经听过。",
                )
            ),
        )
        sections = []
        for i in range(1, summary["pages"] + 1):
            desc = []
            for it in rows[(i - 1) * count : i * count]:
                text = " / ".join("#" + str(n) + " " + doc.events[n - 1].text for n in it["ids"])
                desc.append(f"<li><time>{stamp(it['ms'])}</time> {html.escape(text)}</li>")
            sections.append(
                f'<section id="p{i}"><h2>{i:02d} / {summary["pages"]}</h2><a href="{i:03}.jpg"><img loading="lazy" alt="第{i}页" src="{i:03}.jpg"></a><details><summary>时间和字幕列表</summary><ol>'
                + "".join(desc)
                + "</ol></details></section>"
            )
        head = '<!doctype html><html lang="zh-Hans"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>字幕目测图册</title><style>body{background:#14161a;color:#e5ecf2;font:16px/1.6 system-ui;max-width:1440px;margin:2vw auto;padding:0 12px}h2,time{color:#86d5c4}img{width:100%;height:auto}summary{cursor:pointer}section{margin:2em 0}</style><h1>字幕目测图册</h1><p>点击画面可放大。下方时间为原片时间，编号取自字幕事件顺序。图册本身不代表已验收。</p>'
        atomic(dest / "index.html", head + "".join(sections) + "</html>")
        return summary
