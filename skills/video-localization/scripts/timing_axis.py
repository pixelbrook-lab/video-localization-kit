"""Speech occupancy diagnostics, broad timebase estimates, localized review windows."""

import bisect
import math
import re
import subprocess as sp
import tempfile
from collections import Counter
from pathlib import Path

from common import atomic, encode, sha, stamp
from cues import parse
from media import FF
from timing_signal import SYNC, evidence


def spoken(doc):
    return sorted(
        (e for e in doc.events if e.kind == "line" and e.text.strip()), key=lambda e: (e.start, e.i)
    )


def valid(path):
    d = parse(path)
    if d.issues or any(e.start < 0 or e.end <= e.start for e in d.events):
        raise ValueError("请先解决字幕解析、负时间或倒轴问题 " + str(d.issues[:3]))
    return d


def lane(e):
    return "secondary" if e.style.casefold() in ("secondary", "aside", "插话", "次对白") else "main"


def occupancy(spans, bins, step):
    import numpy as np

    data = np.zeros(bins, dtype=np.float32)
    for a, b in spans:
        i = max(0, min(bins, round(a / step)))
        j = max(0, min(bins, round(b / step)))
        if j > i:
            data[i:j] = 1
    return data


def trend(points):
    """Robust slope and step screen. No time edits are performed by this classifier."""
    import numpy as np

    pts = [x for x in points if x["reliable"]]
    n = len(pts)
    if n < 3 or n < 0.5 * len(points):
        return dict(kind="insufficient", windows=n)
    t = np.array([x["at_ms"] for x in pts], float)
    y = np.array([x["offset_ms"] for x in pts], float)
    slope = float(
        np.median(
            [
                (y[j] - y[i]) / (t[j] - t[i])
                for i in range(n)
                for j in range(i + 1, n)
                if t[j] != t[i]
            ]
        )
    )
    base = float(np.median(y - t * slope))
    constant = float(np.median(y))
    err = np.abs(y - (base + t * slope))
    delta = slope * (t[-1] - t[0])
    result = dict(
        windows=n,
        median_offset_ms=round(constant),
        span_drift_ms=round(float(delta)),
        slope_ppm=round(slope * 1e6),
        median_fit_error_ms=round(float(np.median(err))),
    )
    jumps = []
    for i in range(1, n):
        step = y[i] - y[i - 1]
        if abs(step) < 450:
            continue
        jumps.append(dict(from_ms=round(t[i - 1]), to_ms=round(t[i]), change_ms=round(float(step))))
    if n >= 4 and abs(delta) >= 350 and np.percentile(err, 85) <= 135 and abs(slope) < 0.065:
        kind = "linear_drift"
    elif jumps and abs(y.max() - y.min()) >= 450:
        kind = "local_jump_or_mismatch"
    elif np.percentile(abs(y - constant), 85) > 175:
        kind = "mixed"
    elif abs(constant) >= 230:
        kind = "constant_offset"
    else:
        kind = "no_large_shift"
    if t[-1] - t[0] < 0.5 * (points[-1]["at_ms"] - points[0]["at_ms"]):
        kind = "insufficient"
    return dict(kind=kind, **result, jumps=jumps)


def offset_map(lines, reference, duration, window_ms=60000, radius_ms=5000):
    import numpy as np

    step = 20
    if not 400 <= radius_ms <= 30000 or not 4000 <= window_ms <= 600000:
        raise ValueError("窗口 4–600 秒，半径 0.4–30 秒")
    if not 1000 <= duration <= 86400000:
        raise ValueError("请按集处理，时长须在 1 秒至 24 小时之间")
    m = math.ceil(duration / step)
    r = round(radius_ms / step)
    w = round(window_ms / step)
    x = occupancy([(e.start, e.end) for e in lines], m, step)
    y = np.pad(occupancy(reference, m, step), (r, r))

    def corr(i, j):
        u = x[i:j].astype(np.float64)
        n = len(u)
        q = y[i : j + 2 * r].astype(np.float64)
        if (
            n < 60
            or min(float(u.sum()), float(n - u.sum())) < 20
            or np.count_nonzero(np.diff(u)) < 4
        ):
            return None
        u -= u.mean()
        sums = np.cumsum(np.r_[0.0, q])
        a = sums[n:] - sums[:-n]
        v = a - a * a / n
        L = 1 << (len(q) + n - 1).bit_length()
        score = np.fft.irfft(np.fft.rfft(q, L) * np.conj(np.fft.rfft(u, L)), L)[: 2 * r + 1]
        score = score / (np.linalg.norm(u) * np.sqrt(np.maximum(v, 1e-6)))
        score[v < 15] = -1
        k = int(np.argmax(score))
        peak = float(score[k])
        dist = np.abs(np.arange(len(score)) - k)
        margin = peak - float(score[dist >= max(10, min(32, r // 2))].max())
        return dict(
            at_ms=(i + j) * step // 2,
            offset_ms=(k - r) * step,
            score=round(peak, 4),
            margin=round(margin, 4),
            reliable=bool(peak >= 0.30 and margin >= 0.045 and 1 < k < len(score) - 2),
        )

    points = []
    for i in range(0, m, w):
        row = corr(i, min(i + w, m))
        if row:
            points.append(row)
    conclusion = trend(points)
    if (
        len(points) < 3
        or not points
        or points[-1]["at_ms"] - points[0]["at_ms"] < min(0.45 * duration, 2 * window_ms - 0.1)
    ):
        conclusion["kind"] = "insufficient"
    return dict(
        diagnosis=conclusion,
        windows=points,
        window_ms=window_ms,
        radius_ms=radius_ms,
        method="20 ms normalized speech occupancy",
    )


def propose(z, lines):
    # VAD runs may include applause or music. Group short dips; never infer speakers from loudness.
    voices = []
    for a, b in z["spans_ms"]:
        if voices and a - voices[-1][1] <= 192:
            voices[-1][1] = b
        else:
            voices.append([a, b])
    pts = z["frame_ms"]
    cuts = z["cut_ms"]
    phones = z["phones"]
    dots = [q[0] for q in phones if q[2] >= 0.65]
    rows = []
    prev = {}
    for i, e in enumerate(lines):
        a, b = e.start, e.end
        flags = []
        side = lane(e)
        p = prev.get(side)
        prev[side] = e
        overlaps = [f.i for f in lines if f.i != e.i and f.end > a and f.start < b]
        if p and 0 < a - p.end < 220:
            flags.append("brief_gap")
        if overlaps:
            flags.append("overlap_review")
        if b - a < 800:
            flags.append("short")
        if e.cps > 9:
            flags.append("fast")
        if b > z["duration_ms"] + 10:
            flags.append("past_end")
        if re.search(r"…+.+\w", e.text):
            flags.append("pause")
        relevant = [(x, y) for x, y in voices if min(b, y) - max(a, x) >= min(140, (b - a) * 0.18)]
        lead = tail = None
        if relevant:
            lead = relevant[0][0] - a
            tail = relevant[-1][1] - b
            if 260 <= lead <= 1800:
                flags.append("text_leads_voice")
            if -1600 <= lead <= -240 and (not p or p.end < relevant[0][0] + 120):
                flags.append("text_late")
            if -1800 <= tail <= -480:
                flags.append("long_hold")
            if 220 <= tail <= 1300 and not any(
                f.i != e.i and b - 60 <= f.start < b + tail for f in lines
            ):
                flags.append("early_exit")
        else:
            flags.append("weak_or_unvoiced")
        c = []
        if pts:
            left = bisect.bisect_left(pts, a)
            right = bisect.bisect_left(pts, b)
            if right == left:
                flags.append("no_frame")
            for k in range(bisect.bisect_right(cuts, a), bisect.bisect_left(cuts, b)):
                cut = cuts[k]
                at = bisect.bisect_left(pts, cut)
                if left < at < right and min(at - left, right - at) <= 2:
                    c.append(cut)
            if c:
                flags.append("cut_sliver")
        ph = dots[bisect.bisect_left(dots, a - 30) : bisect.bisect_left(dots, b + 30)]
        row = dict(
            id=e.i,
            start_ms=a,
            end_ms=b,
            style=e.style,
            name=e.name,
            text=e.text,
            flags=flags,
            voice_start_delta_ms=lead,
            voice_end_delta_ms=tail,
            overlaps=overlaps,
            cuts_ms=c,
            phone_first_ms=ph[0] if ph else None,
            phone_last_ms=ph[-1] if ph else None,
        )
        rows.append(row)
    return rows


def ffcheck(a, z, lines):
    if not a.crosscheck:
        return {"status": "not_requested"}
    if not SYNC.is_file():
        raise ValueError("请先在可选的 timing-tools 环境安装 ffsubsync")
    if sha(a.crosscheck) != z["video_sha256"]:
        raise ValueError("独立同步检查的原片与特征不符")
    import statistics

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        idx = z["audio_stream"]
        from common import run

        run(
            FF
            + [
                "-v",
                "error",
                "-i",
                str(Path(a.crosscheck).resolve()),
                "-map",
                f"0:{idx}",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-af",
                "aresample=16000:async=1:first_pts=0",
                "-c:a",
                "pcm_s16le",
                tmp / "voice.wav",
            ],
            timeout=3600,
        )
        data = "".join(
            f"{i}\n{stamp(x.start)} --> {stamp(x.end)}\nline {i}\n\n"
            for i, x in enumerate(lines, 1)
        )
        (tmp / "in.srt").write_text(data, encoding="utf8")
        args = [
            SYNC,
            "voice.wav",
            "-i",
            "in.srt",
            "-o",
            "out.srt",
            "--no-fix-framerate",
            "--max-offset-seconds",
            str(max(1, math.ceil(a.radius))),
        ]
        ans = sp.run(args, cwd=tmp, stdin=sp.DEVNULL, capture_output=True, timeout=600)
        if ans.returncode or not (tmp / "out.srt").is_file():
            return dict(status="unavailable", message=ans.stderr.decode("utf8", "replace")[-400:])
        data = parse(tmp / "out.srt")
        if (
            data.issues
            or len(lines) != len(data.events)
            or any(x.text != f"line {i}" for i, x in enumerate(data.events, 1))
        ):
            return dict(status="inconsistent_return")
        deltas = [x.start - y.start for x, y in zip(data.events, lines)]
        return dict(
            status="checked",
            offset_ms=round(statistics.median(deltas)),
            min_ms=min(deltas),
            max_ms=max(deltas),
            rows=len(lines),
        )


def audit(a):
    doc = valid(a.file)
    lines = spoken(doc)
    if not lines:
        raise ValueError("没有识别到对白，请核对样式")
    if a.evidence:
        z = evidence(a.evidence)
        meta_info = dict(
            media_sha256=z["video_sha256"],
            source="speech",
            audio_stream=z["audio_stream"],
            evidence_sha256=sha(Path(a.evidence) / "evidence.json"),
        )
    else:
        ref = spoken(valid(a.reference))
        if not ref or a.crosscheck:
            raise ValueError("参考轴需含对白，交叉听检需原片特征")
        if sha(a.reference) == sha(a.file):
            raise ValueError("不能以同一份字幕作为独立同步证据")
        z = dict(
            voice_ms=0,
            spans_ms=[[e.start, e.end] for e in ref],
            frame_ms=[],
            cut_ms=[],
            phones=[],
            duration_ms=max(e.end for e in lines + ref),
        )
        meta_info = dict(source="reference_only", reference_sha256=sha(a.reference))
    curve = offset_map(
        lines, z["spans_ms"], z["duration_ms"], round(a.window * 1000), round(a.radius * 1000)
    )
    comparisons = []
    if z["duration_ms"] >= 90000:
        for ratio in (0.75, 1.5):
            width = min(600000, max(4000, round(a.window * 1000 * ratio)))
            if width == curve["window_ms"]:
                continue
            alt = offset_map(lines, z["spans_ms"], z["duration_ms"], width, round(a.radius * 1000))
            comparisons.append(dict(window_ms=width, **alt["diagnosis"]))
    labels = [curve["diagnosis"]["kind"]] + [q["kind"] for q in comparisons]
    decision = "window_disagreement" if len(set(labels)) > 1 else labels[0]
    checks = ffcheck(a, z, lines)
    rows = propose(z, lines)
    counts = Counter(flag for r in rows for flag in r["flags"])
    stats = dict(
        events=len(doc.events),
        dialogue=len(lines),
        review=sum(bool(r["flags"]) for r in rows),
        diagnosis=curve["diagnosis"],
        window_verdict=decision,
        flags=dict(counts),
        crosscheck=checks,
    )
    result = {
        **stats,
        **meta_info,
        "curve": curve,
        "alternate_windows": comparisons,
        "subtitle_sha256": sha(a.file),
        "duration_ms": z["duration_ms"],
        "rows": rows,
        "scope": "正值表示语音相对字幕更晚。全局与局部估计是复核候选，跨度长、刻意留字、音乐和多人同时说话可能干扰。绝不据此自动平移。",
    }
    atomic(a.out, encode(result))
    return stats
