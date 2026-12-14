"""Use synthetic text only. No network, FFmpeg, Codex, models, or third-party Python modules."""

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "skills/video-localization"
VL = MAIN / "scripts/vl.py"
TL = ROOT / "skills/subtitle-timing/scripts/timing.py"
PACK = ROOT / "tools/package.py"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class KitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name) / "练习 副本"
        self.ws.mkdir()

    def invoke(self, script, *args, expect=0):
        process = subprocess.run(
            [sys.executable, "-B", "-S", "-X", "utf8", script, *map(str, args)],
            cwd=self.ws,
            capture_output=True,
            encoding="utf8",
            timeout=45,
        )
        self.assertEqual(process.returncode, expect, process.stderr + process.stdout)
        return process

    def data(self, script, *args, expect=0):
        return json.loads(self.invoke(script, *args, expect=expect).stdout)

    def store(self, filename, data):
        f = self.ws / filename
        f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        return f

    def ass(self):
        s = (MAIN / "assets/starter.ass").read_text(encoding="utf-8-sig").rstrip()
        lines = [
            r"Dialogue: 0,0:00:01.00,0:00:02.50,Default,甲,0,0,0,,出发。",
            r"Dialogue: 0,0:00:03.00,0:00:05.00,Default,乙,0,0,0,,好，等一下。",
            r"Dialogue: 0,0:00:06.00,0:00:08.00,Title,,0,0,0,,海边",
        ]
        f = self.ws / "草稿.ass"
        f.write_bytes(
            (s + "\n" + "\n".join(lines) + "\n").replace("\n", "\r\n").encode("utf-8-sig")
        )
        return f

    def plan(self, src):
        return dict(
            subtitle_sha256=digest(src),
            duration_ms=10000,
            edits=[dict(id=1, from_ms=[1000, 2500], to_ms=[1100, 2500], reason="演示推迟开头")],
        )

    def test_status_detects_changed_evidence(self):
        root = self.ws / "工程"
        args = (root, "TV01")
        self.data(VL, "init", *args, "--title", "测试片")
        src = self.ass()
        record = self.data(VL, "mark", *args, "source", "ok", "--note", "核过来源", "--files", src)
        self.assertEqual(record["next_stage"], "context")
        src.write_bytes(src.read_bytes() + b"\n")
        review = self.data(VL, "status", *args)
        self.assertIn("source", review["changed"])
        self.assertEqual(review["next_stage"], "source")

    def test_init_preserves_edited_docs_and_checks_titles(self):
        args = ("作品", "TV01")
        self.data(VL, "init", *args, "--title", "测试片")
        f = self.ws / "作品/00-工程规范.md"
        f.write_text("手工约定", encoding="utf8")
        self.data(VL, "init", *args, "--title", "测试片")
        self.invoke(VL, "init", *args, "--title", "不同作品", expect=2)
        self.assertEqual(f.read_text(encoding="utf8"), "手工约定")
        self.invoke(VL, "init", "作品", "../wrong", "--title", "测试片", expect=2)
        self.assertFalse((self.ws / "作品/wrong").exists())

    def test_ass_dry_run_then_write_preserves_bytes(self):
        src = self.ass()
        raw = src.read_bytes()
        p = self.store("plan.json", self.plan(src))
        dry = self.data(TL, "apply", src, p, "--out", "dry.json")
        self.assertEqual((dry["edited"], dry["written"], dry["blocks"]), (1, False, 0))
        self.assertEqual(list(self.ws.glob("*.ass")), [src])
        applied = self.data(
            VL, "timing", "apply", src, p, "--out", "done.json", "--write", "new.ass"
        )
        self.assertTrue(applied["written"])
        self.assertEqual(src.read_bytes(), raw)
        self.assertEqual(
            (self.ws / "new.ass").read_bytes(), raw.replace(b"0:00:01.00", b"0:00:01.10")
        )
        self.assertEqual(dry["output_sha256"], applied["output_sha256"])

    def test_srt_preserves_text_and_line_endings(self):
        f = self.ws / "原始.srt"
        raw = "1\r\n00:00:01,000 --> 00:00:02,500\r\n一起去看海。\r\n".encode("utf-8-sig")
        f.write_bytes(raw)
        self.data(
            TL,
            "apply",
            f,
            self.store("p.json", self.plan(f)),
            "--out",
            "q.json",
            "--write",
            "new.srt",
        )
        self.assertEqual((self.ws / "new.srt").read_bytes(), raw.replace(b"01,000", b"01,100"))

    def test_bad_hash_and_existing_destination_are_rejected(self):
        src = self.ass()
        plan = self.plan(src)
        plan["subtitle_sha256"] = "0" * 64
        p = self.store("bad.json", plan)
        self.invoke(TL, "apply", src, p, "--out", "report.json", "--write", "new.ass", expect=2)
        self.assertFalse((self.ws / "new.ass").exists())
        dest = self.ws / "existing.ass"
        dest.write_bytes(b"keep")
        p = self.store("ok.json", self.plan(src))
        self.invoke(TL, "apply", src, p, "--out", "different.json", "--write", dest, expect=2)
        self.assertEqual(dest.read_bytes(), b"keep")

    def test_collision_blocks_output(self):
        f = self.ass()
        plan = self.plan(f)
        plan["edits"][0]["to_ms"] = [1000, 3400]
        p = self.store("edits.json", plan)
        res = self.data(TL, "apply", f, p, "--write", "new.ass", "--out", "block.json", expect=2)
        self.assertGreater(res["blocks"], 0)
        self.assertFalse(res["written"])
        self.assertFalse((self.ws / "new.ass").exists())

    def test_no_spoilers_or_duplicate_notes(self):
        src = self.ass()
        note = dict(
            id="demo",
            tier="core",
            start=3.1,
            end=5.0,
            reveal=3.0,
            text="示例说明",
            evidence="示例记录",
            why="解释谐音",
            verified=True,
        )
        a = self.store("note.json", [note])
        result = self.data(VL, "notes", src, a, "--out", "sub.ass")
        self.assertEqual(result["included"], ["demo"])
        history = self.store("history.json", {"seen": ["demo"]})
        again = self.data(VL, "notes", src, a, "--history", history, "--out", "other.ass")
        self.assertEqual(again["included"], [])
        note["reveal"] = 4
        self.invoke(
            VL, "notes", src, self.store("early.json", [note]), "--out", "early.ass", expect=2
        )
        self.assertFalse((self.ws / "early.ass").exists())

    def package_module(self):
        spec = importlib.util.spec_from_file_location("kit_package", PACK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_offline_materials_use_only_pinned_files(self):
        package = self.package_module()
        docs = self.ws / "docs"
        (docs / "licenses").mkdir(parents=True)
        notice = docs / "licenses/notice.txt"
        notice.write_bytes(b"example")
        (docs / "local.txt").write_bytes(b"must stay local")
        row = dict(path="licenses/notice.txt", bytes=7, sha256=digest(notice))
        package.MATERIALS = self.store("materials.json", [row])
        items = list(package.public_materials(docs))
        self.assertEqual(
            [n for n, _ in items], ["third-party/manifest.json", "third-party/licenses/notice.txt"]
        )
        notice.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            list(package.public_materials(docs))
        row["path"] = "../local.txt"
        self.store("materials.json", [row])
        with self.assertRaises(ValueError):
            list(package.public_materials(docs))

    def test_offline_archive_and_checksum_are_separate(self):
        package = self.package_module()
        out = self.ws / "out"
        files = [("data.txt", self.store("data.txt", {"example": True}))]
        package.pack(files, out, False, offline=True)
        archive = out / "VLKit-Windows-x64-Offline.zip"
        checksum = out / "SHA256SUMS-Offline.txt"
        self.assertEqual(checksum.read_text().strip(), digest(archive) + "  " + archive.name)
        self.assertFalse((out / "SHA256SUMS.txt").exists())
        with self.assertRaises(FileExistsError):
            package.pack(files, out, False, offline=True)
        with self.assertRaises(ValueError):
            package.pack(files + files, self.ws / "other", False, offline=True)

    def test_no_unreviewed_media_in_installer(self):
        produced = self.ws / "out"
        self.invoke(PACK, "--out", produced)
        archive = produced / "VLKit-Windows-x64.zip"
        self.assertEqual((produced / "SHA256SUMS.txt").read_text().split()[0], digest(archive))
        with zipfile.ZipFile(archive) as z:
            self.assertIsNone(z.testzip())
            payload = json.loads(z.read("files.json"))["files"]
            self.assertEqual(
                sorted(z.namelist()), sorted([e["path"] for e in payload] + ["files.json"])
            )
            for e in payload:
                path = e["path"]
                self.assertFalse(path.startswith(("payload/", ".git/", ".vl/")))
                self.assertEqual(hashlib.sha256(z.read(path)).hexdigest(), e["sha256"])
                self.assertNotIn(
                    Path(path).suffix.lower(),
                    {".mkv", ".srt", ".mp4", ".wav", ".ttf", ".otf", ".onnx", ".exe", ".whl"},
                )
            self.assertNotIn(b"Dialogue:", z.read("skills/video-localization/assets/starter.ass"))


if __name__ == "__main__":
    unittest.main()
