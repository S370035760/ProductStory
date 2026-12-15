"""Command-line access for Codex and standalone use."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from . import __version__
from .audio import narrate, pcm
from .media import binary, crop_product, demo_product, font_spec, image_file
from .plan import DEFAULTS, Plan, make_plan
from .render import PRESETS, WIDTHS, render, safe_prefix
from .speech import configured_voice, settings
from .workflow import graph, study


def parser():
    app = argparse.ArgumentParser(prog="product-story", description="ProductStory · 竖屏商品短片")
    app.add_argument("--version", action="version", version=__version__)
    commands = app.add_subparsers(required=True, dest="cmd")

    def command(name, help_text, plan=False, video=False):
        p = commands.add_parser(name, help=help_text)
        if name != "doctor":
            p.add_argument("--out", type=Path, default=Path("renders"), help="每次新建子目录")
        if plan:
            p.add_argument("--plan", type=Path, required=True, help="story.json")
        if video:
            p.add_argument("--width", type=int, choices=WIDTHS, default=720)
            p.add_argument("--theme", choices=PRESETS, default="pine")
            p.add_argument("--font", help="本地中文字体路径")
            p.add_argument("--voice", type=Path)
            p.add_argument("--music", type=Path)
            p.add_argument("--no-score", action="store_true", help="不自动添加钢琴配乐")
            p.add_argument("--no-captions", action="store_true", help="隐藏对白字幕，保留合成标识")
        return p

    command("doctor", "检查基础依赖")
    p = command("demo", "用虚构点阵本跑通离线示例", video=True)
    p.add_argument("--variant", choices=["short", "story"], default="short")
    p = command("new", "创建可改写的分镜")
    for key in DEFAULTS:
        p.add_argument("--" + key, required=True)
    p.add_argument("--audience", default="")
    p.add_argument("--style", default="自然光，生活短片")
    p.add_argument("--variant", choices=["short", "story", "both"], default="both")
    p = command("inspect", "抽取本地参考片画面，原片不会进入成片")
    p.add_argument("video", type=Path)
    p.add_argument("--seconds", type=float, default=300)
    p = command("check", "检查并重新导出 JSON、分镜和字幕", plan=True)
    p = command("wan", "导出单个镜头的 Wan 2.2 5B API 图，不自动提交", plan=True)
    for key in ("scene", "image", "unet", "clip", "vae"):
        p.add_argument("--" + key, required=True)
    p.add_argument("--seed", type=int, default=1)
    p = command("voice", "本地 Qwen3-TTS CustomVoice 分角色配音", plan=True)
    p.add_argument("--model", type=Path, help="当前 Python 内加载的模型目录。留空读取个人配音配置")
    p.add_argument("--speaker", default="Serena")
    p.add_argument("--role", action="append", default=[], metavar="角色=音色")
    p.add_argument("--device", choices=["cpu", "cuda:0"], default="cpu")
    p = command("render", "合成商品图、镜头和音频", plan=True, video=True)
    p.add_argument("--product", required=True, type=Path)
    p.add_argument("--clip", action="append", default=[], metavar="镜头=本地文件")
    p.add_argument("--quad", default="", help="按左上、右上、右下、左下的比例坐标校正商品图")
    p.add_argument("--strict", action="store_true", help="缺少任意实拍或生成镜头时停止")
    return app


def pairs(items):
    values = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key or not value or key in values:
            raise ValueError(f"参数需要唯一的 键=值。{item}")
        values[key] = value
    return values


def fresh(root, name):
    folder = root.resolve() / f"{safe_prefix(name)}_{uuid.uuid4().hex[:12]}"
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def act(a):
    if a.cmd == "doctor":
        try:
            model, host = settings()
            configured = (model / "config.json").is_file() and (
                host is not None or bool(importlib.util.find_spec("qwen_tts"))
            )
        except (OSError, ValueError):
            configured = False
        return {
            "version": __version__,
            "voice_configured": configured,
            "python": sys.version.split()[0],
            "ffmpeg": binary("ffmpeg"),
            "ffprobe": binary("ffprobe"),
            "font": font_spec("中文")[0],
            "qwen_tts_optional": bool(importlib.util.find_spec("qwen_tts")),
        }
    if a.cmd == "new":
        params = {key: getattr(a, key) for key in DEFAULTS}
        variants = ["short", "story"] if a.variant == "both" else [a.variant]
        folder = fresh(a.out, a.name)
        for variant in variants:
            make_plan(variant, **params, style=a.style, audience=a.audience).save(folder / variant)
        return {"plans": [str(folder / v / "story.json") for v in variants]}
    if a.cmd == "inspect":
        folder = fresh(a.out, "reference")
        info = study(a.video, folder, a.seconds)
        return {
            "folder": str(folder),
            "seconds": info["sampled_seconds"],
            "contact": str(folder / "contact.jpg"),
        }
    if a.cmd == "demo":
        plan = make_plan(a.variant, **DEFAULTS)
    else:
        plan = Plan.loads(a.plan.read_text(encoding="utf-8-sig"))
    if a.cmd == "check":
        folder = fresh(a.out, "checked")
        plan.save(folder)
        return {"frames": plan.frames, "slots": plan.keys, "folder": str(folder)}
    if a.cmd == "wan":
        scene = next((s for s in plan.scenes if s.key == a.scene), None)
        if scene is None:
            raise ValueError("分镜中没有这个镜头")
        workflow = graph(scene, a.image, a.unet, a.clip, a.vae, a.seed)
        file = fresh(a.out, "wan") / f"shot_{scene.key}.api.json"
        file.write_text(json.dumps(workflow, indent=2, ensure_ascii=False), encoding="utf8")
        return {"api_workflow": str(file), "frames": scene.wan_frames}
    if a.cmd == "voice":
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        actors = pairs(a.role)
        if set(actors) - {s.role for s in plan.scenes}:
            raise ValueError("请使用 story.json 中已有的角色名")
        voice = (
            narrate(plan, a.model, a.speaker, actors, a.device)
            if a.model
            else configured_voice(plan, a.speaker, actors, a.device)
        )
        file = fresh(a.out, "voice") / "narration.wav"
        pcm(file, voice)
        return {"voice": str(file)}
    demo = a.cmd == "demo"
    product = demo_product(a.font) if demo else crop_product(image_file(a.product), a.quad)
    clips = {} if demo else pairs(a.clip)
    folder = render(
        plan,
        product,
        a.out,
        clips=clips,
        voice=a.voice,
        music=a.music,
        score=not a.no_score,
        width=a.width,
        theme=a.theme,
        captions=not a.no_captions,
        strict=not demo and a.strict,
        prefix="demo" if demo else plan.name,
        font_path=a.font,
    )
    return {
        "folder": str(folder),
        "mp4": str(folder / "film.mp4"),
        "product_fallback": [k for k in plan.keys if k not in clips],
        "has_voice": bool(a.voice),
    }


def main():
    args = parser().parse_args()
    try:
        print(json.dumps(act(args), ensure_ascii=False, indent=2))
        return 0
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"ProductStory · {exc}", file=sys.stderr)
        return 2
