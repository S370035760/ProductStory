"""Exercise the real encoder, local inputs, timeline checks and failure cleanup."""

from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np
from PIL import Image

from plugins.productstory.engine.audio import fit_line, mix, pcm
from plugins.productstory.engine.media import binary, frames_for, probe
from plugins.productstory.engine.plan import Plan, RATE, Scene
from plugins.productstory.engine.render import render
from plugins.productstory.engine.speech import settings
from plugins.productstory.engine.workflow import study

RUN = Path(__file__).resolve().parents[1] / "plugins/productstory/run.py"


class LocalExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name) / "片段 01"
        self.base.mkdir()
        self.img = Image.new("RGB", (226, 312), "#ac8570")
        self.plan = Plan(
            "帆布袋",
            "先看提手",
            (
                Scene("hold", 16, "拎起来。", "拿起提手。"),
                Scene("show", 8, "看这里。", "原图", kind="product"),
            ),
        )
        self.wav = self.base / "voice.wav"
        pcm(self.wav, 0.2 * np.sin(2 * np.pi * 445 * np.arange(RATE) / RATE))

    def test_cli_real_mp4_and_study(self):
        self.plan.save(self.base)
        image = self.base / "原图.png"
        self.img.save(image)
        source = self.base / "blue.mp4"
        subprocess.run(
            [
                binary("ffmpeg"),
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:s=120x216:d=0.25:r=30",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                str(source),
            ],
            check=True,
            timeout=30,
        )
        args = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(RUN),
            "render",
            "--plan",
            str(self.base / "story.json"),
            "--product",
            str(image),
            "--width",
            "360",
            "--voice",
            str(self.wav),
            "--strict",
            "--clip",
            f"hold={source}",
            "--out",
            str(self.base),
        ]
        run = subprocess.run(args, capture_output=True, encoding="utf8", timeout=90)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result["product_fallback"], [])
        folder = Path(result["folder"])
        for name in (
            "cover.jpg",
            "film.mp4",
            "render.json",
            "watch.html",
            "story.json",
            "captions.srt",
            "mix.wav",
            "storyboard.txt",
            "publish.txt",
        ):
            self.assertGreater((folder / name).stat().st_size, 0)
        video, audio = probe(result["mp4"])["streams"]
        self.assertEqual((video["width"], video["height"], int(video["nb_frames"])), (360, 640, 24))
        self.assertEqual((video["codec_name"], audio["codec_name"]), ("h264", "aac"))
        subprocess.run(
            [
                binary("ffmpeg"),
                "-v",
                "error",
                "-xerror",
                "-nostdin",
                "-i",
                result["mp4"],
                "-map",
                "0",
                "-f",
                "null",
                "-",
            ],
            check=True,
            timeout=30,
        )
        with wave.open(str(folder / "mix.wav")) as track:
            self.assertEqual((track.getnframes(), track.getnchannels()), (RATE, 2))
        data = study(result["mp4"], self.base / "参考")
        self.assertTrue(data["contact_seconds"])
        self.assertTrue((self.base / "参考/contact.jpg").is_file())
        self.assertEqual(Plan.loads((folder / "story.json").read_text(encoding="utf8")), self.plan)
        frames = list(frames_for(source, 16, (90, 160)))
        self.assertEqual(len(frames), 16)
        self.assertTrue(frames[-1].getpixel((5, 5))[2] > 225)

    def test_cover_preview_is_unique_and_records_missing_footage(self):
        dest = self.base / "takes"
        for _ in range(2):
            out = render(self.plan, self.img, dest, prefix="../note", width=360, score=False)
            self.assertEqual(out.parent, dest)
            self.assertTrue(out.name.startswith("note_"))
            report = json.loads((out / "render.json").read_text(encoding="utf8"))
            self.assertEqual(report["product_fallback"], ["hold"])
            self.assertFalse(report["narration"])
            self.assertEqual(report["music"], "none")
            self.assertIn("商品图占位", (out / "watch.html").read_text(encoding="utf8"))
        self.assertEqual(len(list(dest.iterdir())), 2)

    def test_strict_missing_unknown_and_cancelled_jobs(self):
        dest = self.base / "staging"
        for opts in ({"strict": True}, {"clips": {"show": self.img}}, {"clips": {"undefined": self.img}}):
            with self.assertRaises(ValueError):
                render(self.plan, self.img, dest, **opts)
        self.assertFalse(dest.exists())

        def interrupt(i, total):
            if i > 0:
                raise RuntimeError("cancel")

        with self.assertRaisesRegex(RuntimeError, "cancel"):
            render(self.plan, self.img, dest, clips={"hold": self.img}, width=360, progress=interrupt)
        self.assertEqual(list(dest.iterdir()), [])
        self.assertTrue(self.wav.is_file())

    def test_voice_alignment_and_oversized_voice(self):
        arr = 0.2 * np.sin(2 * np.pi * 220 * np.arange(10200) / 24000)
        voice = fit_line(arr, 24000, RATE // 2)
        self.assertEqual(len(voice), RATE // 2)
        self.assertGreater(np.max(abs(voice)), 0.01)
        big = self.base / "too-long.wav"
        pcm(big, np.tile(arr, 6))
        with self.assertRaisesRegex(ValueError, "人声比成片长"):
            mix(self.base / "mix.wav", self.plan, big, score=False)

    def test_separate_voice_config_uses_local_owner_paths(self):
        with patch.dict(
            os.environ,
            {"PRODUCT_STORY_TTS_MODEL": str(self.base), "PRODUCT_STORY_TTS_PYTHON": sys.executable},
        ):
            self.assertEqual(settings(), (self.base, Path(sys.executable)))
            os.environ["PRODUCT_STORY_TTS_PYTHON"] = "relative/worker"
            with self.assertRaises(ValueError):
                settings()

    def test_qwen_is_optional(self):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(RUN), "doctor"],
            capture_output=True,
            encoding="utf8",
            timeout=45,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(Path(json.loads(result.stdout)["ffprobe"]).exists())


if __name__ == "__main__":
    unittest.main()
