"""Optional isolated-context reservations. Nothing here sends inputs to a model."""

import hashlib
import os
import sqlite3
import wave
from pathlib import Path

from common import CACHE, load, now, sha


def reserve(a):
    actual = os.environ.get("CODEX_THREAD_ID", "")
    if not actual or not a.parent or actual == a.parent or not a.reason.strip():
        raise ValueError("只允许已授权的独立空白会话登记。主会话、身份不明或缺少原因时保持本地处理")
    file = Path(a.file)
    d = load(file.with_suffix(".json"))
    if sha(file) != d["sha256"]:
        raise ValueError("片段和记录不符")
    with wave.open(str(file), "rb") as w:
        dur = round(w.getnframes() * 1000 / w.getframerate())
        if (
            not 0 < dur <= 90000
            or dur != d["duration_ms"]
            or hashlib.sha256(w.readframes(w.getnframes())).hexdigest() != d["pcm_sha256"]
        ):
            raise ValueError("音频超长或内容校验失败")
    CACHE.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(CACHE / "reservations.sqlite", timeout=10)
    try:
        db.execute(
            "CREATE TABLE IF NOT EXISTS log(t,thread,parent,source,stream,start,end,dur,hash,reason,bytes)"
        )
        db.execute("BEGIN IMMEDIATE")
        used = db.execute(
            "SELECT COALESCE(SUM(dur),0) FROM log WHERE thread=?", (actual,)
        ).fetchone()[0]
        if used + dur > 300000:
            raise ValueError("超过独立会话的 300 秒内部预算，请停止追加并保存文字进度")
        repeat = db.execute(
            "SELECT 1 FROM log WHERE hash=? OR (source=? AND stream=? AND start<? AND end>?) LIMIT 1",
            (d["pcm_sha256"], d["source"], d["stream"], d["end_ms"], d["start_ms"]),
        ).fetchone()
        if repeat and not (a.relisten or "").strip():
            raise ValueError("重复音频或区间重叠，先查已有结论，必要时以 --relisten 记下新理由")
        db.execute(
            "INSERT INTO log VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                now(),
                actual,
                a.parent,
                d["source"],
                d["stream"],
                d["start_ms"],
                d["end_ms"],
                dur,
                d["pcm_sha256"],
                a.reason + " " + (a.relisten or ""),
                file.stat().st_size,
            ),
        )
        db.commit()
        return dict(
            reserved_ms=dur,
            total_ms=used + dur,
            checkpoint_now=used + dur >= 180000,
            uploaded=False,
        )
    finally:
        db.close()
