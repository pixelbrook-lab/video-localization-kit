#!/usr/bin/env python3
"""Local ASS project helper, Python 3.10+. Invocations never return audio bytes."""

import sys

sys.dont_write_bytecode = True
import argparse
import sqlite3
import subprocess
import wave

import asr
import audience
import budget
import cues
import media
import notes
import preflight
import project
import qa
import recall
import recurring
import reel
import render
import scan
import scene
import sheets
from common import encode


def main():
    if sys.argv[1:2] == ["timing"]:
        from timing import safe_main

        return safe_main(sys.argv[2:])
    parser = argparse.ArgumentParser(description="影视字幕汉化 · 本地工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, desc, params=""):
        p = sub.add_parser(name, help=desc)
        p.set_defaults(func=fn)
        for item in params.split():
            p.add_argument(item)
        return p

    def output(p):
        p.add_argument("--out", required=True, help="写入新路径，保留旧版")

    def fonts(p):
        p.add_argument("--font", action="append", help="字体文件，可以重复")

    def tr(p):
        p.add_argument("--stream", type=int, required=True, help="ffprobe 的绝对流号")

    def span(p):
        tr(p)
        output(p)
        p.add_argument("--start", default="0")
        p.add_argument("--end")

    cmd("doctor", media.doctor, "检查环境")
    sub.add_parser("timing", help="专业打轴与对轴，运行 timing --help 查看命令")
    from titlefit import trial

    p = cmd("titlefit", trial, "沿同一原题的上下两侧试排静态横排文字，保留原稿", "video ass")
    tr(p)
    fonts(p)
    output(p)
    p.add_argument("--event", type=int, required=True, help="index 导出的题名事件编号")
    p.add_argument("--source-lines", type=int, required=True, help="从原画核实的同一题名行数")
    ref = p.add_mutually_exclusive_group(required=True)
    ref.add_argument(
        "--original-box",
        nargs=4,
        type=int,
        metavar=("左", "上", "右", "下"),
        help="原画上对应的文字边界，按墨迹中心试排上下两侧",
    )
    ref.add_argument(
        "--box",
        nargs=4,
        type=int,
        metavar=("左", "上", "右", "下"),
        help="其他备选区域，按框中心试排",
    )
    p.add_argument(
        "--gaps", nargs="+", type=int, help="中文与原文墨迹的间隔，可给多档，单位为脚本像素"
    )
    p.add_argument(
        "--avoid",
        action="append",
        nargs=4,
        type=int,
        metavar=("左", "上", "右", "下"),
        help="明确不可遮挡的文字或关键信息区域，可重复",
    )
    p.add_argument("--sizes", type=int, nargs="+", required=True)
    p.add_argument("--spacing", type=float)
    p.add_argument("--scale-x", type=float)
    p.add_argument("--at")
    p.add_argument("--text", help=r"已核译文，换行用 \N")
    p.add_argument("--as-title", action="store_true", help="已确认本条自定义样式为标题")
    p = cmd("reel", reel.reel, "由内封字幕做独立 HTML 片段回看，默认静音", "video plan")
    tr(p)
    output(p)
    p.add_argument("--subtitle-stream", type=int, required=True)
    p.add_argument("--audio-stream", type=int, help="显式指定音轨才附原声")
    p = cmd("recall", recall.recall, "在指定版本中查找历史台词和相邻语境")
    p.add_argument("--entry", action="append", nargs=2, metavar=("集号", "字幕"), required=True)
    p.add_argument("--query", action="append", required=True)
    p.add_argument("--near", action="store_true", help="精确命中不足时列出相似说法")
    p.add_argument("--neighbors", type=int, default=1)
    p.add_argument("--limit", type=int, default=6)
    output(p)
    p = cmd("sheets", sheets.sheet, "逐条取实片目测图册，选外挂或已内封字幕", "video")
    tr(p)
    fonts(p)
    output(p)
    z = p.add_mutually_exclusive_group(required=True)
    z.add_argument("--subtitle-stream", type=int, help="内封 ASS/SSA 的绝对流号")
    z.add_argument("--ass", help="外挂 ASS 文件")
    p.add_argument("--width", type=int, default=330)
    p.add_argument("--columns", type=int, default=4)
    p.add_argument("--rows", type=int, default=4)
    p.add_argument("--gap", type=float, default=3.3)
    p.add_argument("--at", nargs="+", help="额外取帧，秒或时间码")
    p = cmd(
        "repeat", recurring.match, "跨集音画对齐检测，只返回本片段的候选偏移", "reference video"
    )
    p.add_argument("--ref-audio", type=int, required=True)
    p.add_argument("--audio-stream", type=int, required=True)
    p.add_argument("--ref-video", type=int)
    p.add_argument("--stream", type=int)
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--guess", type=float, default=0)
    p.add_argument("--radius", type=float, default=5)
    output(p)
    p = cmd("proof", preflight.proof, "独立解析成品和预估实际字形宽度", "file")
    output(p)
    fonts(p)
    p = cmd("blind", preflight.blind, "生成仅含中文及时间的盲审工作副本", "file")
    p.add_argument("--notes", action="store_true")
    output(p)
    cmd("init", project.init, "建档或无损补齐缺失模板", "project episode").add_argument(
        "--title", required=True
    )
    cmd("status", project.status, "复核证据并刷新进度", "project episode")
    p = cmd("mark", project.mark, "记录单集阶段及证据", "project episode")
    p.add_argument("stage", choices=list(project.STAGES))
    p.add_argument("result", choices=["ok", "partial", "na", "blocked"])
    p.add_argument("--note", required=True)
    p.add_argument("--files", nargs="+")
    cmd("probe", media.probe, "检查画幅、轨道及章节", "video").add_argument("--out")
    p = cmd("extract", media.extract, "提取字幕", "video")
    tr(p)
    output(p)
    p = cmd("clip", media.clip, "生成本地复听 WAV 和来源记录", "video")
    span(p)
    p = cmd("reserve", budget.reserve, "独立上下文预登记，不会发送音频", "file")
    p.add_argument("--parent", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--relisten")
    p = cmd("asr", asr.asr, "离线分段转写，生成全片绝对时间候选", "video")
    span(p)
    p.add_argument("--model")
    p.add_argument("--language", default="auto")
    p.add_argument("--chunk", type=int, default=120)
    p.add_argument("--queue", type=int, default=25)
    p = cmd("render", render.render, "渲染 PNG 或本地 MP4，默认静音", "video ass")
    p.add_argument("--audio-stream", type=int, help="只在本地生成带声 MP4，使用绝对音轨号")
    p.add_argument("--at", nargs="+", required=True)
    p.add_argument("--seconds", type=float, default=0)
    p.add_argument("--width", type=int, default=0)
    tr(p)
    output(p)
    fonts(p)
    p = cmd("scan", scan.scan, "逐帧对照屏幕字幕可见性和时间表", "video ass")
    p.add_argument("--width", type=int, default=0)
    tr(p)
    output(p)
    fonts(p)
    p = cmd("scene", scene.scene, "复核说话、切镜、重叠及指定的画面保护区", "video ass plan")
    tr(p)
    output(p)
    fonts(p)
    p = cmd(
        "audience",
        audience.audience,
        "按时间汇总叠话、短答、声源、切镜和字幕外的人声候选",
        "video ass",
    )
    tr(p)
    output(p)
    p.add_argument("--audio-stream", required=True, type=int)
    p.add_argument("--threshold", type=float, default=0.46)
    p.add_argument("--source", help="原语言字幕，用于单独核对头尾和长空档")
    p.add_argument("--transcript", help="可选的转写 ASS 或 SRT，标记重复和需要复听的空档")
    p.add_argument("--model", help="本地 Silero VAD v6 ONNX 模型")
    p.add_argument("--skip-speech", action="store_true")
    p.add_argument("--skip-cuts", action="store_true")
    p.add_argument(
        "--check-edges", action="store_true", help="解码真实帧时刻，找出切镜前后仅有一两帧的对白"
    )
    p = cmd("index", cues.export, "导出供对照的字幕序号表", "file")
    output(p)
    p = cmd("notes", notes.notes, "编入已查证的译注并生成使用记录", "file plan")
    output(p)
    p.add_argument("--extra", action="store_true")
    p.add_argument("--history", action="append")
    p = cmd("qa", qa.check, "检查 ASS、时间轴、译注、字形与来源映射", "file")
    fonts(p)
    output(p)
    p.add_argument("--map")
    p.add_argument("--source")
    p.add_argument("--duration")
    args = parser.parse_args()
    data = args.func(args)
    print(encode(data))
    if args.cmd == "proof" and (data["parser"] != "match" or data["width_status"] == "unmeasured"):
        print("独立解析不一致或不可用，或所指定字体未能测量任何对白。请查看报告。", file=sys.stderr)
        return 2
    if args.cmd == "titlefit" and not data["ready_for_review"]:
        print("无可供目测的候选，请检查留白、字形或试排参数。保留原稿。", file=sys.stderr)
        return 2
    if (
        (args.cmd == "qa" and data["errors"])
        or (args.cmd == "scene" and data["failures"])
        or (args.cmd == "sheets" and data["no_frame_ids"])
    ):
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        ImportError,
        sqlite3.Error,
        wave.Error,
        subprocess.TimeoutExpired,
    ) as exc:
        print("未完成 · " + str(exc)[:1600], file=sys.stderr)
        sys.exit(2)
