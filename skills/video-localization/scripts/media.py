"""Explicit stream selection, local PCM/ASR, and square-pixel libass previews."""

import importlib.util
import json
import re
import shutil
import tempfile
import wave
from pathlib import Path

from common import (
    MODEL,
    MODEL_SHA,
    atomic,
    encode,
    load,
    ms,
    run,
    sha,
)

FF = ["ffmpeg", "-nostdin", "-hide_banner", "-n"]


def doctor(_):
    from audience import VAD_PATH, VAD_SHA

    d = {
        p: shutil.which(p)
        for p in ("ffmpeg", "ffprobe", "mkvmerge", "mkvextract", "mpv", "aegisub")
    }
    d.update(
        {
            k: bool(importlib.util.find_spec(k))
            for k in ("fontTools", "PIL", "faster_whisper", "uharfbuzz", "numpy", "cv2", "pysubs2")
        }
    )
    from preflight import PARSER, PARSER_SHA

    d["local_pysubs2"] = bool(PARSER.is_file() and sha(PARSER) == PARSER_SHA)
    if d["ffmpeg"]:
        d["chromaprint"] = "chromaprint" in run(["ffmpeg", "-hide_banner", "-muxers"]).stdout
    if d["ffmpeg"]:
        s = run(["ffmpeg", "-hide_banner", "-filters"]).stdout
        d["filters"] = {
            k: bool(re.search(r"\s" + k + r"\s", s))
            for k in (
                "whisper",
                "ass",
                "subtitles",
                "silencedetect",
                "showinfo",
                "bbox",
                "alphaextract",
            )
        }
    d["offline_model"] = str(MODEL) if MODEL.is_file() and sha(MODEL) == MODEL_SHA else None
    d["local_vad"] = str(VAD_PATH) if VAD_PATH.is_file() and sha(VAD_PATH) == VAD_SHA else None
    d["vad_deps"] = all(importlib.util.find_spec(n) for n in ("numpy", "onnxruntime"))
    return d


def meta(file):
    p = Path(file).resolve(strict=True)
    data = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration,start_time,format_name:stream=index,codec_type,codec_name,start_time,duration,width,height,sample_aspect_ratio,display_aspect_ratio,r_frame_rate,avg_frame_rate,sample_rate,channels:stream_tags=language,title,filename:stream_disposition=default,forced,attached_pic:chapter=start_time,end_time:chapter_tags=title",
                "-of",
                "json",
                p,
            ]
        ).stdout
    )
    data.update(path=str(p), bytes=p.stat().st_size, mtime_ns=p.stat().st_mtime_ns)
    return data


def probe(a):
    data = meta(a.video)
    if a.out:
        data["sha256"] = sha(data["path"])
        atomic(a.out, encode(data))
    return dict(
        path=data["path"],
        format=data["format"],
        streams=data["streams"][:25],
        chapters=len(data.get("chapters", [])),
        stream_count=len(data["streams"]),
    )


def track(d, index, kind):
    for s in d["streams"]:
        if s["index"] == index and s["codec_type"] == kind and not s["disposition"]["attached_pic"]:
            return s
    raise ValueError(f"找不到指定的 {kind} 流 {index}，先运行 probe")


def extract(a):
    d = meta(a.video)
    s = track(d, a.stream, "subtitle")
    codec = s["codec_name"]
    ext = {
        "ass": ".ass",
        "ssa": ".ssa",
        "subrip": ".srt",
        "mov_text": ".srt",
        "webvtt": ".vtt",
        "hdmv_pgs_subtitle": ".sup",
    }.get(codec)
    if not ext or Path(a.out).suffix.lower() != ext:
        raise ValueError(f"{codec} 需要 {ext or '对应位图提取工具'}。图像字幕须另做 OCR")
    with tempfile.TemporaryDirectory() as t:
        dest = Path(t) / ("sub" + ext)
        run(
            FF
            + [
                "-loglevel",
                "error",
                "-i",
                d["path"],
                "-map",
                f"0:{a.stream}",
                "-c:s",
                "srt" if codec == "mov_text" else "copy",
                dest,
            ]
        )
        if not dest.stat().st_size:
            raise ValueError("无字幕数据")
        atomic(a.out, dest.read_bytes())
    return dict(file=a.out, codec=codec, sha256=sha(a.out))


def limits(a):
    d = meta(a.video)
    track(d, a.stream, "audio")
    end = round(float(d["format"].get("duration", 0)) * 1000)
    lo = ms(a.start)
    hi = ms(a.end) if a.end is not None else end
    if not 0 <= lo < hi or (end and hi > end + 1):
        raise ValueError(f"片段须在片长内，实际 {lo} 至 {hi} ms，片长 {end} ms")
    return d, lo, hi


def pcm(d, index, lo, hi, out):
    dur = (hi - lo) / 1000
    run(
        FF
        + [
            "-v",
            "error",
            "-ss",
            f"{lo / 1000:.3f}",
            "-i",
            d["path"],
            "-map",
            f"0:{index}",
            "-t",
            f"{dur:.3f}",
            "-vn",
            "-ac",
            "1",
            "-af",
            "aresample=16000:async=1:first_pts=0",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            out,
        ],
        timeout=max(120, round(dur * 3)),
    )
    with wave.open(str(out), "rb") as w:
        actual = round(1000 * w.getnframes() / w.getframerate())
        if not actual or abs(actual - (hi - lo)) > 250:
            raise ValueError(f"音轨片段长度异常 {actual} ms，核实片尾或音轨偏移")
        import hashlib

        digest = hashlib.sha256()
        for b in iter(lambda: w.readframes(65536), b""):
            digest.update(b)
    return actual, digest.hexdigest()


def clip(a):
    d, lo, hi = limits(a)
    if hi - lo > 90000:
        raise ValueError("复听片段超过 90 秒，请改用 asr 或按语意缩短")
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "clip.wav"
        dur, h = pcm(d, a.stream, lo, hi, p)
        target = Path(a.out) / f"a{a.stream}_{lo}-{hi}_{h[:16]}.wav"
        info = dict(
            source=d["path"],
            stream=a.stream,
            start_ms=lo,
            end_ms=hi,
            duration_ms=dur,
            pcm_sha256=h,
            sha256=sha(p),
            local_only=True,
        )
        if not target.exists():
            atomic(target, p.read_bytes())
        if sha(target) != info["sha256"]:
            raise ValueError("片段已改变，另选目录")
        side = target.with_suffix(".json")
        if side.exists() and load(side) != info:
            raise ValueError("相同片段来源不同，另选目录")
        if not side.exists():
            atomic(side, encode(info))
    return dict(file=str(target), **info)
