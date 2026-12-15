"""Offline tests. All examples here are fictitious and generated at test time."""

from dataclasses import replace
import json
from pathlib import Path
import unittest

import numpy as np
from PIL import Image

from plugins.productstory.engine import __version__
from plugins.productstory.engine.audio import fit_line
from plugins.productstory.engine.cli import pairs
from plugins.productstory.engine.media import crop_product
from plugins.productstory.engine.nodes import NODES, StoryClip, StoryPlan, StoryPrompt
from plugins.productstory.engine.plan import DEFAULTS, Plan, make_plan
from plugins.productstory.engine.render import review_page, safe_prefix
from plugins.productstory.engine.workflow import graph

ROOT = Path(__file__).resolve().parents[1]


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.short = make_plan("short", **DEFAULTS)
        self.story = make_plan("story", **DEFAULTS)

    def test_durations_subtitles_and_saved_examples(self):
        for name, plan, frames in [("short", self.short, 360), ("story", self.story, 720)]:
            with self.subTest(name=name):
                self.assertEqual(plan.frames, frames)
                self.assertEqual(Plan.loads(plan.dumps()), plan)
                self.assertEqual(
                    Plan.loads((ROOT / "docs" / f"{name}.json").read_text(encoding="utf8")), plan
                )
                self.assertEqual(len(plan.scenes), plan.srt().count(" --> "))
                self.assertIn(f" --> 00:00:{frames // 24},000", plan.srt())
                timing = list(plan.timing())
                self.assertEqual(timing[0][1], 0)
                self.assertEqual(timing[-1][2], frames)
                self.assertTrue(all(a[2] == b[1] for a, b in zip(timing, timing[1:], strict=False)))

    def test_specific_facts_dont_leak_into_other_goods(self):
        plan = make_plan("story", "帆布袋", "手上拿不下？", "把书放进去。", "两根提手。", "先看尺寸。")
        self.assertNotIn("点阵", plan.dumps())
        self.assertNotIn("每句话都", plan.dumps())
        self.assertIn("两根提手。", plan.copy)
        self.assertEqual({"甲", "乙", "旁白"}, {s.role for s in plan.scenes})

    def test_invalid_plans_have_explanations(self):
        for raw in ("{}", "not json", "[]", '{"scenes":[false]}', "x" * 130001):
            with self.subTest(raw=raw[:20]), self.assertRaises(ValueError):
                Plan.loads(raw)
        for changes in (
            {"fps": 30},
            {"name": "  "},
            {"title": "x" * 49},
            {"version": True},
            {"scenes": ()},
            {"scenes": self.short.scenes[:1]},
            {"scenes": self.short.scenes + (replace(self.short.scenes[0], key="HOOK"),)},
            {"scenes": tuple(replace(s, frames=720) for s in self.short.scenes)},
        ):
            with self.assertRaises(ValueError):
                replace(self.short, **changes)

    def test_invalid_shots(self):
        for changes in (
            {"key": "../file"},
            {"frames": True},
            {"frames": 3},
            {"frames": 999},
            {"line": "a\nb\nc\nd"},
            {"kind": "unknown"},
            {"role": "a\nb"},
            {"prompt": ""},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.short.scenes[0], **changes)

    def test_html_review_escapes_user_text(self):
        snippet = '<script>alert("x")</script>'
        plan = replace(
            self.short,
            title=snippet,
            copy=snippet,
            scenes=(replace(self.short.scenes[0], line=snippet), *self.short.scenes[1:]),
        )
        page = review_page(plan, ["hook"])
        self.assertNotIn(snippet, page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("商品图占位", page)
        self.assertEqual(len(plan.scenes), page.count("<button "))

    def test_media_arguments_and_prefix(self):
        self.assertEqual(pairs(["hook=dir/a=b.png"]), {"hook": "dir/a=b.png"})
        for params in (["x"], ["key="], ["x=a", "x=b"], ["=x"]):
            with self.assertRaises(ValueError):
                pairs(params)
        self.assertEqual(safe_prefix("../../."), "story")
        self.assertEqual(safe_prefix(r"..\..\文件/成片"), "文件-成片")

    def test_select_wan_and_export_graph(self):
        for s in self.story.scenes:
            if s.kind == "product":
                with self.assertRaises(ValueError):
                    StoryPrompt().select(self.story, s.key)
                with self.assertRaises(ValueError):
                    graph(s, "first.png", "net", "text", "vae")
                continue
            prompt, _, length, key, line = StoryPrompt().select(self.story, s.key)
            self.assertEqual((prompt, key, line), (s.prompt, s.key, s.line))
            self.assertEqual(length % 4, 1)
            self.assertTrue(s.frames <= length < s.frames + 4)
            flow = graph(s, "first.png", "net", "text", "vae", seed=25)
            self.assertEqual(flow["8"]["inputs"]["length"], length)
            self.assertEqual(flow["9"]["inputs"]["seed"], 25)
            for k, v in flow.items():
                self.assertTrue(v["_meta"]["title"])
                for link in v["inputs"].values():
                    if isinstance(link, list):
                        self.assertIn(link[0], flow)
                        self.assertLess(int(link[0]), int(k))
        for path in ("../x.png", r"sub\photo.png", "http://invalid.example"):
            with self.assertRaises(ValueError):
                graph(self.short.scenes[0], path, "n", "c", "v")

    def test_cli_and_node_use_same_plan(self):
        opts = dict(DEFAULTS)
        opts["product_name"] = opts.pop("name")
        node = StoryPlan()
        plan, raw, paper, srt = node.build("story", **opts, style="自然光，生活短片")
        self.assertEqual(plan, self.story)
        self.assertEqual(paper, plan.sheet())
        self.assertEqual(raw, plan.dumps())
        self.assertEqual(srt, plan.srt())
        opts["product_name"] = "另一个商品"
        with self.assertRaises(ValueError):
            node.build("story", **opts)
        self.assertEqual(node.build("story", **opts, story_json=self.short.dumps())[0], self.short)

    def test_clip_chain_is_immutable(self):
        clip = StoryClip()
        seq = clip.append("hook", 24, frames=[1])[0]
        two = clip.append("try", 30, frames=[2], previous=seq)[0]
        self.assertEqual(list(seq), ["hook"])
        self.assertEqual(list(two), ["hook", "try"])
        for args in ({}, {"video": object(), "frames": [1]}, {"previous": seq, "frames": [1]}):
            with self.assertRaises(ValueError):
                clip.append("hook", 24, **args)


class MediaTests(unittest.TestCase):
    def test_crop_and_bad_corners(self):
        img = Image.new("RGB", (200, 100), "#ffe0a0")
        self.assertEqual(crop_product(img, "0,0 1,0 1,1 0,1").tobytes(), img.tobytes())
        self.assertEqual(crop_product(img, "0,0 0.5,0 0.5,1 0,1").size, (100, 100))
        for corners in (
            "0,0 1,1",
            "nan,0 1,0 1,1 0,1",
            "-1,0 1,0 1,1 0,1",
            "0,0 1,0 1,0 0,1",
            "0,0 1,1 1,0 0,1",
        ):
            with self.assertRaises(ValueError):
                crop_product(img, corners)

    def test_speech_checks_before_resampling(self):
        for data in (np.zeros(1200), np.array([np.nan, 1]), np.ones(240000)):
            with self.assertRaises(ValueError):
                fit_line(data, 24000, 48000)


class DistributionTests(unittest.TestCase):
    def test_marketplace_and_plugin_manifests(self):
        market = json.loads((ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf8"))
        item = market["plugins"][0]
        plugin = ROOT / item["source"]["path"]
        for rel in ("plugin.json", ".codex-plugin/plugin.json"):
            info = json.loads((plugin / rel).read_text(encoding="utf8"))
            self.assertEqual(info["name"], item["name"])
            self.assertEqual(info["version"], __version__)
        skill = (plugin / "skills" / item["name"] / "SKILL.md").read_text(encoding="utf8")
        self.assertNotIn("TODO", skill)
        self.assertTrue((plugin / "run.py").is_file())

    def test_ui_examples_and_attachments(self):
        used = set()
        files = sorted((ROOT / "example_workflows").glob("*.json"))
        self.assertGreaterEqual(len(files), 5)
        for file in files:
            obj = json.loads(file.read_text(encoding="utf8"))
            nodes = {n["id"]: n for n in obj["nodes"]}
            self.assertEqual(len(nodes), obj["last_node_id"])
            for n in nodes.values():
                if n["type"].startswith("ProductStory"):
                    self.assertIn(n["type"], NODES)
                    used.add(n["type"])
            for number, src, out_slot, dst, in_slot, kind in obj["links"]:
                source = nodes[src]["outputs"][out_slot]
                sink = nodes[dst]["inputs"][in_slot]
                self.assertIn(number, source["links"])
                self.assertEqual(number, sink["link"])
                self.assertEqual(kind, source["type"])
                self.assertEqual(kind, sink["type"])
        self.assertEqual(used, set(NODES))


if __name__ == "__main__":
    unittest.main()
