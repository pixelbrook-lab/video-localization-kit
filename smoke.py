"""Local end-to-end test. Uses only generated media, returns no audio or private content."""

import tempfile
from pathlib import Path


def require(condition, reason):
    if not condition:
        raise ValueError("自检未通过。" + reason)


def test(here, config, call, exec_local):
    with tempfile.TemporaryDirectory(prefix="VL-test-") as folder:
        root = Path(folder)
        raw = root / "测试 原片.mkv"
        ass = root / "样式 测试.ass"
        font = Path(config["font"])
        ffmpeg = Path(config["runtime"]) / "bin/ffmpeg.exe"
        project = root / "演示 工程"
        # Four separated utterances. English TTS tests the Japanese model's execution only.
        text = "Hello there. This is a local speech test. The subtitles are ready."
        voice = (
            "flite=text="
            + text
            + ":voice=slt,aresample=16000,apad=whole_dur=6,atrim=duration=6,aloop=loop=3:size=96000"
        )
        exec_local(
            [
                ffmpeg,
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-f",
                "lavfi",
                "-i",
                "color=c=0x183042:s=640x360:r=25:d=24",
                "-f",
                "lavfi",
                "-i",
                voice,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-c:a",
                "pcm_s16le",
                "-t",
                "24",
                "-metadata:s:a:0",
                "language=eng",
                raw,
            ]
        )
        text = (here / "starter.ass").read_text(encoding="utf-8-sig").rstrip() + "\n"
        for i in (0, 6, 12, 18):
            text += f"Dialogue: 0,0:00:{i:02}.10,0:00:{i + 3:02}.00,Default,,0,0,0,,你好，字幕测试开始了。\n"
        ass.write_text(text, encoding="utf-8-sig")
        a = call("intake", raw)
        b = call("intake", raw, ass, "--intent", "timing")
        c = call("intake", raw, "--intent", "analyze")
        d = call("intake", raw, ass)
        e = call("intake", raw, "--intent", "other")
        require(
            (a["primary"], a["secondary"], a["intent"])
            == ("video-localization", "subtitle-timing", "localize")
            and b["primary"] == "subtitle-timing"
            and not c["may_create_work_copy"]
            and d["intent"] == "review"
            and e["primary"] is None,
            "任务用途分流",
        )
        require(a["tracks"][0]["total"] == 2, "视频和声音轨道识别")
        call("init", project, "TV01", "--title", "合成测试")
        call("mark", project, "TV01", "source", "ok", "--note", "合成片源核查", "--files", raw)
        st = call("status", project, "TV01")
        require(not st["changed"] and st["next_stage"] == "context", "已登记阶段和文件校验")
        previous = call(
            "intake", raw, "--project", project, "--episode", "TV01", "--intent", "continue"
        )
        sequel = call(
            "intake", raw, "--project", project, "--episode", "TV02", "--intent", "continue"
        )
        require(
            previous["next"] == "status" and sequel["next"] == "inherit_then_init", "续做原集与续集"
        )
        opts = (
            "asr",
            raw,
            "--stream",
            "1",
            "--language",
            "en",
            "--chunk",
            "12",
            "--queue",
            "10",
            "--out",
            root / "asr",
        )
        first = call(*opts)
        second = call(*opts)
        require(
            first["candidates"] > 0 and first["chunks"] == 2 and second["reused"] == 2,
            "离线识别和断点复用",
        )
        feat = root / "features"
        measures = call(
            "timing", "extract", raw, "--stream", "0", "--audio-stream", "1", "--ja", "--out", feat
        )
        # An English test may have no Japanese argmax peaks. Check actual inference and normalization.
        import numpy as np

        with np.load(feat / "measurements.npz", allow_pickle=False) as arr:
            scores = arr["ja_logp"].astype("float32")
        require(
            measures["frames"] == 600
            and measures["spans"]
            and scores.shape == (1200, 48)
            and np.isfinite(scores).all()
            and np.allclose(np.exp(scores).sum(axis=1), 1, atol=0.005)
            and float(scores.std(axis=0).max()) > 0.01,
            "人声、音素推理和逐帧时间",
        )
        audit = call(
            "timing",
            "audit",
            ass,
            "--evidence",
            feat,
            "--crosscheck",
            raw,
            "--out",
            root / "audit.json",
        )
        require(
            audit["crosscheck"]["status"] == "checked", "独立校轴工具 " + str(audit["crosscheck"])
        )
        report = call("timing", "review", feat, root / "audit.json", "--out", root / "review.html")
        require(report["rows"] == 4, "波形页")
        qa = call("qa", ass, "--font", font, "--out", root / "qa.json")
        proof = call("proof", ass, "--font", font, "--out", root / "proof.json")
        require(
            qa["errors"] == 0
            and not qa["codes"].get("font")
            and proof["parser"] == "match"
            and proof["measured"] == 4,
            "ASS、字形与双解析",
        )
        rendered = call(
            "render",
            raw,
            ass,
            "--stream",
            "0",
            "--font",
            font,
            "--at",
            "1",
            "--out",
            root / "frames",
        )
        require(
            rendered["fonts"] and not rendered["warnings"],
            "中文字体实际渲染 " + str(rendered["warnings"]),
        )
        scan = call("scan", raw, ass, "--stream", "0", "--font", font, "--out", root / "scan.json")
        require(
            scan["frames"] == 600
            and not scan["never_visible_count"]
            and scan["visible_frames"] > 0
            and not scan["font_alerts"],
            "整段字幕可见性",
        )
        mux = root / "内封 测试.mkv"
        exec_local(
            [
                ffmpeg,
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-i",
                raw,
                "-i",
                ass,
                "-map",
                "0:v",
                "-map",
                "0:a",
                "-map",
                "1:s",
                "-metadata:s:s:0",
                "language=chi",
                "-disposition:s:0",
                "default",
                "-c",
                "copy",
                mux,
            ]
        )
        call("extract", mux, "--stream", "2", "--out", root / "back.ass")
        readback = call("qa", root / "back.ass", "--font", font, "--out", root / "back.json")
        require(readback["events"] == 4 and not readback["errors"], "封装后字幕读回")
        return dict(
            passed=True,
            routes=[
                "video_only",
                "timing",
                "analyze",
                "video_and_subtitle",
                "other",
                "resume",
                "sequel",
            ],
            synthetic_seconds=24,
            frames=scan["frames"],
            visible_frames=scan["visible_frames"],
            asr_chunks=first["chunks"],
            reused=second["reused"],
            speech_spans=measures["spans"],
            phoneme_matrix=list(scores.shape),
            independent_sync=audit["crosscheck"]["status"],
            font=rendered["fonts"],
            mux_events=readback["events"],
            scope="本地合成英文语音和中文字幕。日语模型仅验证能运行。未测试真实剧集翻译或人工听感。",
        )
