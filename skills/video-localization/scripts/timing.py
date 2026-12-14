"""Timing-only CLI, shared with the companion subtitle-timing skill."""

import sys

sys.dont_write_bytecode = True
import argparse
import json
import math
import subprocess
from pathlib import Path

from common import atomic, encode, load, sha
from timing_axis import audit
from timing_edit import curve, prepare
from timing_signal import (
    JA_DIR,
    JA_MODEL,
    JA_VOCAB,
    SYNC,
    VAD_PATH,
    VAD_SHA,
    align,
    evidence,
    extract,
)


def doctor(a):
    import importlib.util
    import shutil

    def ok(f, h):
        return f.is_file() and sha(f) == h

    return dict(
        ffmpeg=shutil.which("ffmpeg"),
        ffprobe=shutil.which("ffprobe"),
        vad_ok=ok(VAD_PATH, VAD_SHA),
        ja_ctc_ok=ok(JA_DIR / "model_q4.onnx", JA_MODEL) and ok(JA_DIR / "vocab.json", JA_VOCAB),
        numpy=importlib.util.find_spec("numpy") is not None,
        onnxruntime=importlib.util.find_spec("onnxruntime") is not None,
        ffsubsync=str(SYNC) if SYNC.is_file() else None,
    )


def review(a):
    z, n = evidence(a.evidence, True)
    audit = load(a.audit)
    if (
        audit.get("media_sha256") != z["video_sha256"]
        or audit.get("audio_stream") != z["audio_stream"]
        or audit.get("evidence_sha256") != sha(Path(a.evidence) / "evidence.json")
    ):
        raise ValueError("原声特征与检查报告不同源")
    source = audit["rows"]
    diff = {}
    if a.edits:
        info = load(a.edits)
        if (
            info["subtitle_sha256"] != audit["subtitle_sha256"]
            or info.get("media_sha256") != z["video_sha256"]
            or info.get("audio_stream") != z["audio_stream"]
        ):
            raise ValueError("修订单、基准字幕、音轨必须一致")
        diff = {r["id"]: r for r in info["rows"]}
    rows = []
    for i, c in enumerate(source):
        start, end = c["start_ms"], c["end_ms"]
        patch = diff.get(c["id"])
        if a.edits and not patch:
            continue
        left, right = patch["to_ms"] if patch else [start, end]
        lo = max(0, min(start, left) - 1000) // 10 * 10
        hi = min(z["duration_ms"], max(end, right) + 1000)
        if hi <= lo:
            continue
        rows.append(
            dict(
                id=c["id"],
                text=c["text"],
                old=[start, end],
                now=[left, right],
                lo=lo,
                hi=hi,
                flags=c["flags"],
                reason=patch.get("reason", "") if patch else "",
                prior=source[i - 1]["text"] if i else "",
                next=source[i + 1]["text"] if i + 1 < len(source) else "",
                wave=n["rms_db"][lo // 10 : math.ceil(hi / 10)].round(0).astype(int).tolist(),
                voices=[[max(x, lo), min(y, hi)] for x, y in z["spans_ms"] if x < hi and y > lo],
                phones=[q for q in z["phones"] if lo <= q[0] < hi and q[2] >= 0.60],
                cuts=[q for q in z["cut_ms"] if lo <= q < hi],
            )
        )
    if not rows or (diff and len(rows) != len(diff)):
        raise ValueError("没有可显示的对应条目，检查时间范围")
    src = Path(__file__).resolve().parents[1] / "assets" / "timing.html"
    payload = (
        json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    atomic(a.out, src.read_text(encoding="utf8").replace("__CUES__", payload))
    return dict(rows=len(rows), comparisons=bool(a.edits))


def main(argv=None):
    p = argparse.ArgumentParser(
        description="字幕打轴 · 只读诊断，按明确证据修改 ASS/SRT 的时间字段"
    )
    sub = p.add_subparsers(dest="action", required=True)

    def add(k, func, desc, *names):
        x = sub.add_parser(k, help=desc)
        for name in names:
            x.add_argument(name)
        x.set_defaults(func=func)
        if k != "doctor":
            x.add_argument("--out", required=True, help="全新路径，避免覆盖")
        return x

    add("doctor", doctor, "核实依赖及缓存的模型")
    x = add("extract", extract, "按所选原声提取波形、人声、可选日语音素和实际镜头时间", "video")
    x.add_argument("--audio-stream", type=int, required=True)
    x.add_argument("--stream", type=int)
    x.add_argument("--ja", action="store_true", help="用已校验的日语 CTC 模型提取音素分布")
    x.add_argument("--threads", type=int, default=4)
    x.add_argument("--threshold", type=float, default=0.46)
    x = add("audit", audit, "区分固定偏移、漂移、跳变和局部用时风险", "file")
    g = x.add_mutually_exclusive_group(required=True)
    g.add_argument("--evidence")
    g.add_argument("--reference")
    x.add_argument("--window", type=float, default=60)
    x.add_argument("--radius", type=float, default=5)
    x.add_argument(
        "--crosscheck", metavar="原片", help="独立用 ffsubsync 看整体偏移，不写入正式字幕"
    )
    add("align", align, "在核过的短窗内将日语原句的音素与原声强制对齐", "evidence", "plan")
    add("curve", curve, "基于复核过的区间和偏移生成逐句计划，不改字幕", "file", "segments")
    x = add(
        "apply", prepare, "检查时间改动，默认仅预演，显式指定 --write 才输出副本", "file", "plan"
    )
    x.add_argument("--evidence")
    x.add_argument("--write", metavar="新的字幕文件")
    x = add("review", review, "生成可检索的本地声音时间轴与变更图", "evidence", "audit")
    x.add_argument("--edits", metavar="apply 的报告")
    a = p.parse_args(argv)
    if hasattr(a, "out") and Path(a.out).exists():
        raise ValueError("目标已存在，保留旧版并另取文件名")
    result = a.func(a)
    print(encode(result))
    return 2 if result.get("blocks") else 0


def safe_main(argv=None):
    try:
        return main(argv)
    except (
        OSError,
        ImportError,
        ValueError,
        KeyError,
        IndexError,
        OverflowError,
        TypeError,
        subprocess.TimeoutExpired,
    ) as exc:
        print("打轴未完成 · " + str(exc)[:1200], file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(safe_main())
