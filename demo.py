"""A synthetic, silent subtitle example. All artwork is constructed from simple ASS paths."""

import argparse
import json
import random
from pathlib import Path


def seascape(template):
    """Render a lighthouse at dusk on the same 1280 × 720 canvas as the starter script."""
    layers = []

    def shape(rgb, path, alpha=0):
        bgr = rgb[4:] + rgb[2:4] + rgb[:2]
        tag = rf"{{\an7\pos(0,0)\p1\bord0\shad0\1c&H{bgr}&\1a&H{alpha:02X}&}}"
        layers.append(f"Dialogue: 0,0:00:00.00,0:00:08.00,Default,,0,0,0,,{tag}{path}")

    def disk(x, y, r):
        s = round(0.552285 * r)
        return (
            f"m {x - r} {y} b {x - r} {y - s} {x - s} {y - r} {x} {y - r} "
            f"{x + s} {y - r} {x + r} {y - s} {x + r} {y} "
            f"{x + r} {y + s} {x + s} {y + r} {x} {y + r} "
            f"{x - s} {y + r} {x - r} {y + s} {x - r} {y}"
        )

    rng = random.Random(17)
    for _ in range(40):
        x, y = rng.randint(16, 1260), rng.randint(100, 295)
        shape("FFF2DA", disk(x, y, rng.choice((1, 1, 2))), rng.randint(75, 205))
    for r in (122, 100, 84):
        shape("FFD3A0", disk(385, 321, r), 232)
    shape("FFEDBD", disk(385, 321, 72))
    shape("F7B593", "m 0 355 b 175 320 262 356 481 347 b 543 346 628 353 676 357 l 0 364", 118)
    shape(
        "795C80",
        "m 0 381 l 160 415 262 414 401 444 510 428 588 434 714 406 885 443 1190 380 1280 393 1280 490 0 490",
    )
    shape(
        "384464",
        "m 0 412 l 86 421 146 415 277 449 325 449 407 463 625 454 810 430 1250 404 1280 445 1280 478 0 478",
    )
    shape("183B56", "m 0 467 l 1280 467 1280 720 0 720")
    for _ in range(125):
        y = rng.randint(470, 637)
        x = rng.randint(0, 1230)
        size = rng.randint(3, 56)
        color = "FFCE98" if abs(x - 375) < 150 - (y - 467) // 2 else "79A7B3"
        shape(
            color,
            f"m {x} {y} l {x + size} {y} {x + size + 5} {y + 2} {x + 2} {y + 2}",
            rng.randint(70, 215),
        )
    shape("FFE7AD", "m 969 260 l 588 300 591 354 969 271", 202)
    shape("FBE1BD", "m 943 449 l 963 281 1000 281 1020 449")
    shape("C68779", "m 982 281 l 1000 281 1020 449 983 449")
    shape("B94539", "m 952 372 l 955 344 1008 344 1011 372")
    shape("162338", "m 951 275 l 1013 275 1013 288 951 288")
    shape("152338", "m 960 275 l 960 248 950 248 981 224 1014 248 1004 248 1004 275")
    shape("FFEAA8", "m 967 255 l 997 255 997 275 967 275")
    shape("15283B", "m 968 309 l 976 309 976 327 968 327")
    shape(
        "102439",
        "m 596 553 l 757 492 835 481 884 433 960 426 1046 441 1130 400 1228 389 1280 351 1280 720 1190 720",
    )
    shape("0E2134", "m 0 510 l 144 535 196 612 560 597 756 517 922 535 1280 429 1280 720 0 720")
    return template.rstrip() + "\n" + "\n".join(layers) + "\n"


def run(argv, here, config, call, exec_local):
    p = argparse.ArgumentParser(
        description="生成一段 8 秒无声示例、外挂 ASS、两个关键帧和质检报告。"
    )
    p.add_argument("--out", type=Path, required=True, help="全新输出目录")
    folder = p.parse_args(argv).out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    template = (here / "starter.ass").read_text(encoding="utf-8-sig")
    source = folder / "sea.mkv"
    draft = folder / "dialogue.ass"
    sub = folder / "sea.ass"
    plan = folder / "notes.json"
    font = Path(config["font"])
    ff = Path(config["runtime"]) / "bin/ffmpeg.exe"
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "art.ass").write_text(seascape(template), encoding="utf-8-sig")
        sky = (
            "gradients=s=1280x720:r=1:d=1:x0=0:y0=0:x1=0:y1=470:"
            "c0=0x101c40:c1=0x81597c:c2=0xffad7b:n=3:speed=0:seed=8"
        )
        subprocess.run(
            [
                ff,
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-f",
                "lavfi",
                "-i",
                sky,
                "-vf",
                "format=yuv444p,ass=art.ass",
                "-frames:v",
                "1",
                "-update",
                "1",
                "art.png",
            ],
            cwd=tmp,
            check=True,
            timeout=90,
        )
        exec_local(
            [
                ff,
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-loop",
                "1",
                "-framerate",
                "25",
                "-i",
                Path(tmp, "art.png"),
                "-t",
                "8",
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                source,
            ]
        )
    lines = [
        "Dialogue: 0,0:00:00.30,0:00:03.50,Default,甲,0,0,0,,快看，灯塔那边有东西！",
        "Dialogue: 1,0:00:01.20,0:00:03.10,Secondary,乙,0,0,0,,等等，我还没看到！",
        "Dialogue: 0,0:00:04.00,0:00:07.80,Default,甲,0,0,0,,这里有海豚吗？",
    ]
    draft.write_text(template.rstrip() + "\n" + "\n".join(lines) + "\n", encoding="utf-8-sig")
    note = dict(
        id="pun-1",
        tier="core",
        start=4.1,
        end=7.8,
        reveal=4,
        text="日语中「海豚」和「有吗」都读 iruka",
        verified=True,
        why="直译后双关消失",
        evidence="虚构例句「イルカはいるか？」中的 イルカ 与 いるか。",
    )
    plan.write_text(json.dumps([note], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    compiled = call("notes", draft, plan, "--out", sub)
    call("index", sub, "--out", folder / "lines.tsv")
    qa = call("qa", sub, "--duration", "8", "--font", font, "--out", folder / "qa.json")
    proof = call("proof", sub, "--font", font, "--out", folder / "proof.json")
    scan = call("scan", source, sub, "--stream", "0", "--font", font, "--out", folder / "scan.json")
    frames = call(
        "render",
        source,
        sub,
        "--stream",
        "0",
        "--at",
        "2",
        "6",
        "--font",
        font,
        "--out",
        folder / "frames",
    )
    video = call(
        "render",
        source,
        sub,
        "--stream",
        "0",
        "--at",
        "0",
        "--seconds",
        "8",
        "--font",
        font,
        "--out",
        folder / "preview",
    )
    movie = folder / "preview" / video["frames"][0]
    with (folder / "preview.mp4").open("xb") as out:
        out.write(movie.read_bytes())
    if (
        compiled["included"] != ["pun-1"]
        or qa["events"] != 4
        or proof["parser"] != "match"
        or scan["frames"] != 200
        or scan["never_visible_count"]
        or scan["font_alerts"]
        or frames["warnings"]
        or video["warnings"]
    ):
        raise ValueError("示例未完全通过，检查输出目录中的报告。")
    return dict(
        preview=str(folder / "preview.mp4"),
        subtitle=str(sub),
        frames=scan["frames"],
        events=qa["events"],
        reviews=qa["review"],
        notes=compiled["included"],
        scope="纯合成背景与虚构对白，用于核对排版、译注和实际显示。此例没有音轨。",
    )
