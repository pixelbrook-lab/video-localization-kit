"""Match two local excerpts, then measure rather than inherit a proposed time offset."""

import math
import subprocess as sp

from common import atomic, encode, ms
from media import FF, meta, track


def ff(path, lo, dur, args):
    r = sp.run(
        FF
        + ["-v", "error", "-ss", f"{lo:.6f}", "-t", f"{dur:.6f}", "-i", str(path), *args, "pipe:1"],
        stdin=sp.DEVNULL,
        capture_output=True,
        timeout=360,
    )
    if r.returncode:
        raise ValueError("FFmpeg " + r.stderr.decode("utf8", "replace")[-360:])
    if not r.stdout:
        raise ValueError("取样范围没有可用数据")
    return r.stdout


def match(a):
    import numpy as np

    ref = meta(a.reference)
    src = meta(a.video)
    t = ms(a.start) / 1000
    length = ms(a.end) / 1000 - t
    radius = float(a.radius)
    guess = float(a.guess)
    if not 12 <= length <= 240 or not 0.5 <= radius <= 60 or not math.isfinite(guess):
        raise ValueError("每次比对 12–240 秒，搜索半径 0.5–60 秒，guess 以秒计")
    if t + length > float(ref["format"]["duration"]) + 0.001:
        raise ValueError("参考区间超过实际片长，不能判断同步")
    if (a.stream is None) != (a.ref_video is None):
        raise ValueError("画面对比需给出两个视频流号")
    for obj, idx in ((ref, a.ref_audio), (src, a.audio_stream)):
        track(obj, idx, "audio")
        if abs(float(obj["format"].get("start_time", 0))) > 0.002:
            raise ValueError("先确认并归一化非零的容器起始时间")
    if a.stream is not None:
        track(ref, a.ref_video, "video")
        track(src, a.stream, "video")

    def excerpt(d, idx, at):
        duration = float(d["format"]["duration"])
        left = max(0, at - radius)
        right = min(duration, at + length + radius)
        if at < 0 or at >= duration or right - left < 12:
            raise ValueError("片段未落在实际片长内，调整起点或初始差值")
        args = [
            "-map",
            f"0:{idx}",
            "-vn",
            "-sn",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-af",
            "aresample=8000:async=1:first_pts=0",
        ]
        b = ff(d["path"], left, right - left, args + ["-f", "s16le"])
        return np.frombuffer(b, dtype="<i2").astype("float32") / 32768.0, left

    x, u = excerpt(ref, a.ref_audio, t)
    y, v = excerpt(src, a.audio_stream, t + guess)
    if t + length > u + len(x) / 8000 + 0.002:
        raise ValueError("参考音频未完整解码到所选时段末尾")

    def fingerprint(d, idx, at):
        b = ff(
            d["path"],
            at,
            length,
            [
                "-map",
                f"0:{idx}",
                "-vn",
                "-sn",
                "-ac",
                "1",
                "-ar",
                "11025",
                "-f",
                "chromaprint",
                "-fp_format",
                "raw",
            ],
        )
        return np.frombuffer(b, dtype="<u4")

    def correlate(j):
        size = round(min(6, length / 5) * 8000)
        i = round((t - u + j) * 8000)
        ia = round((t + guess + j - v) * 8000)
        n = max(0, ia - round(radius * 8000))
        m = min(len(y), ia + size + round(radius * 8000))
        p = x[i : i + size]
        q = y[n:m]
        if len(p) < size or len(q) < size or np.std(p) < 0.0005:
            return None
        p = p.astype("float64")
        q = q.astype("float64")
        p -= p.mean()
        L = 1 << (len(p) + len(q) - 1).bit_length()
        prod = np.fft.irfft(np.fft.rfft(q, L) * np.conj(np.fft.rfft(p, L)), L)[: len(q) - size + 1]
        power = np.cumsum(np.r_[0.0, q**2])
        total = np.cumsum(np.r_[0.0, q])
        denom = (power[size:] - power[:-size]) - (total[size:] - total[:-size]) ** 2 / size
        cs = prod / (np.linalg.norm(p) * np.sqrt(np.maximum(denom, 1e-10)))
        k = int(np.argmax(cs))
        return dict(
            at=round(t + j, 4),
            shift=round(v - u + (n + k - i) / 8000, 6),
            score=round(float(cs[k]), 5),
        )

    evidence = [
        r for r in (correlate(z) for z in np.linspace(0, length - min(6, length / 5), 7)) if r
    ]
    strong = [r for r in evidence if r["score"] >= 0.6]
    dt = float(np.median([z["shift"] for z in strong])) if strong else None
    complete = bool(
        dt is not None
        and t + dt >= max(0, v - 0.001)
        and t + dt + length
        <= min(float(src["format"]["duration"]) + 0.001, v + len(y) / 8000 + 0.002)
    )
    consistent = bool(
        complete and len(strong) >= 5 and all(abs(z["shift"] - dt) <= 0.055 for z in strong)
    )
    fp = {"status": "not_matched"}
    if complete:
        try:
            p = fingerprint(ref, a.ref_audio, t)
            q = fingerprint(src, a.audio_stream, t + dt)
            L = min(len(p), len(q))
            if L >= 8:
                bits = np.unpackbits((p[:L] ^ q[:L]).view(np.uint8))
                fp = dict(status="checked", n=L, bit_agreement=round(1.0 - float(bits.mean()), 5))
        except ValueError as exc:
            fp = {"status": "unavailable", "message": str(exc)[:150]}
    images = []
    if complete and a.ref_video is not None and a.stream is not None:
        import cv2

        def fetch(obj, idx, lo):
            track(obj, idx, "video")
            return np.frombuffer(
                ff(
                    obj["path"],
                    max(lo, 0),
                    length,
                    [
                        "-map",
                        f"0:{idx}",
                        "-an",
                        "-sn",
                        "-vf",
                        "fps=1,scale=300:220:flags=area,format=gray",
                        "-f",
                        "rawvideo",
                    ],
                ),
                np.uint8,
            ).reshape(-1, 220, 300)

        def bits(arr):
            z = cv2.dct(cv2.resize(arr, (32, 32), interpolation=cv2.INTER_AREA).astype("float32"))[
                :8, :8
            ].flatten()[1:]
            return z > np.median(z)

        for j, (frame1, frame2) in enumerate(
            zip(fetch(ref, a.ref_video, t), fetch(src, a.stream, t + dt))
        ):
            diff = cv2.absdiff(frame1, frame2) > 40
            images.append(
                dict(
                    t=round(t + 0.5 + j, 3),
                    dct=int(np.sum(bits(frame1) != bits(frame2))),
                    upper_pct=round(100 * float(diff[:110].mean()), 2),
                    lower_pct=round(100 * float(diff[172:].mean()), 2),
                )
            )
    review_status = (
        "not_requested"
        if a.stream is None
        else "checked"
        if len(images) >= int(length)
        else "incomplete"
    )
    if review_status == "incomplete":
        consistent = False
    summary = dict(
        reference_range=[t, t + length],
        shift_seconds=None if dt is None else round(dt, 5),
        synchronized_candidate=consistent,
        confident_points=len(strong),
        fingerprint=fp,
        frames_compared=len(images),
        coverage="complete" if complete else ("incomplete" if dt is not None else "not_matched"),
        visual_status=review_status,
        visual_review_frames=sum(max(k["upper_pct"], k["lower_pct"]) > 2 for k in images),
        source_shift=a.guess,
        discrepancy_seconds=None if dt is None else round(dt - guess, 5),
    )
    atomic(
        a.out,
        encode(
            dict(
                **summary,
                ref=ref["path"],
                target=src["path"],
                anchors=evidence,
                frames=images,
                scope="目标时刻 = 参考时刻 + shift_seconds。偏移只对本片段有效。不同演唱、变速、急切镜、重配与剪辑会干扰；应再看原生字幕、演职员与实际起落。未改动字幕。",
            )
        ),
    )
    return summary
