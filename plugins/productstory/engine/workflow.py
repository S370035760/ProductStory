"""Read-only local reference study and export of unsigned, unsubmitted Wan API graphs."""

from pathlib import Path
import json
import math
import subprocess

import numpy as np
from PIL import Image, ImageDraw

from .media import VIDEO_EXT, WIN_HIDE, binary, local_file, probe
from .plan import FPS, NEGATIVE


def study(path, output, seconds=300):
    video = local_file(path, VIDEO_EXT)
    info = probe(video)
    try:
        duration = float(info["format"]["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("无法确定参考片时长") from exc
    if (
        not any(t["codec_type"] == "video" for t in info["streams"])
        or duration <= 0
        or not math.isfinite(duration)
    ):
        raise ValueError("找不到视频轨道")
    limit = min(seconds, duration)
    if not 0.5 <= limit <= 1200:
        raise ValueError("抽帧范围应为 0.5 至 1200 秒")
    w, h = 256, 180
    vf = f"fps=2,scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
    cmd = [
        binary("ffmpeg"),
        "-v",
        "error",
        "-nostdin",
        "-protocol_whitelist",
        "file,pipe",
        "-threads",
        "2",
        "-i",
        str(video),
        "-t",
        str(limit),
        "-vf",
        vf,
        "-map",
        "0:v:0",
        "-an",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    folder = Path(output)
    folder.mkdir(exist_ok=True, parents=True)
    slots = set(np.linspace(0, max(0, int(limit * 2) - 1), 12).round().astype(int).tolist())
    board = Image.new("RGB", (4 * w, 3 * (h + 25)), "#132827")
    draw = ImageDraw.Draw(board)
    prev = None
    changes = []
    times = []
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=WIN_HIDE
    ) as proc:
        try:
            for i in range(math.ceil(limit * 2) + 1):
                data = proc.stdout.read(w * h * 3)
                if len(data) != w * h * 3:
                    break
                frame = Image.frombytes("RGB", (w, h), data)
                low = np.asarray(frame.convert("L").resize((32, 24)), np.float32)
                if prev is not None:
                    delta = float(np.abs(low - prev).mean())
                    if delta >= 8:
                        changes.append({"time": i / 2, "difference": round(delta, 1)})
                prev = low
                if i in slots:
                    j = len(times)
                    x, y = j % 4 * w, j // 4 * (h + 25)
                    board.paste(frame, (x, y))
                    draw.text((x + 10, y + h + 4), f"{i / 2:.1f} s", fill="#ffe6ae")
                    times.append(i / 2)
        finally:
            if proc.poll() is None and prev is None:
                proc.kill()
    if proc.returncode or not times:
        raise RuntimeError("无法抽取参考片画面")
    board.save(folder / "contact.jpg", quality=92)
    info.update(
        {
            "sampled_seconds": limit,
            "contact_seconds": times,
            "visual_changes": sorted(changes, key=lambda item: -item["difference"])[:24],
            "method": "每秒抽两帧。灰度差只提示画面变化，不代表准确切点、台词或转化数据。",
        }
    )
    (folder / "reference.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf8")
    return info


def graph(scene, image, unet, clip, vae, seed=1, width=480, height=864):
    """Generate a vanilla ComfyUI API graph for one prepared starting image."""
    if scene.kind != "scene":
        raise ValueError("商品原图镜头由排版引擎合成，无须用模型重画")
    if not image or any(c in image for c in "/\\:\x00") or image in (".", ".."):
        raise ValueError("请输入 ComfyUI input 下的首帧文件名")
    if not 0 <= seed < 2**64 or any(x < 64 or x > 4096 or x % 32 for x in (width, height)):
        raise ValueError("种子或画面尺寸不合法，宽高须为 32 的倍数")
    if not all(x.strip() for x in (unet, clip, vae)):
        raise ValueError("请指定本地扩散模型、文本编码器和 VAE 的文件名")

    def node(kind, **kwargs):
        return {"class_type": kind, "inputs": kwargs}

    nodes = {
        "1": node("LoadImage", image=image),
        "2": node("UNETLoader", unet_name=unet, weight_dtype="default"),
        "3": node("ModelSamplingSD3", model=["2", 0], shift=7),
        "4": node("CLIPLoader", clip_name=clip, type="wan", device="default"),
        "5": node("CLIPTextEncode", clip=["4", 0], text=scene.prompt),
        "6": node("CLIPTextEncode", clip=["4", 0], text=NEGATIVE),
        "7": node("VAELoader", vae_name=vae),
        "8": node(
            "Wan22ImageToVideoLatent",
            vae=["7", 0],
            width=width,
            height=height,
            length=scene.wan_frames,
            batch_size=1,
            start_image=["1", 0],
        ),
        "9": node(
            "KSampler",
            model=["3", 0],
            positive=["5", 0],
            negative=["6", 0],
            latent_image=["8", 0],
            seed=seed,
            steps=20,
            cfg=5,
            sampler_name="uni_pc",
            scheduler="simple",
            denoise=1,
        ),
        "10": node(
            "VAEDecodeTiled",
            samples=["9", 0],
            vae=["7", 0],
            tile_size=512,
            overlap=64,
            temporal_size=32,
            temporal_overlap=8,
        ),
        "11": node("CreateVideo", images=["10", 0], fps=FPS),
        "12": node(
            "SaveVideo",
            video=["11", 0],
            filename_prefix="ProductStory/" + scene.key,
            **{"format": "auto", "format.codec": "auto"},
        ),
    }
    labels = (
        "镜头首帧",
        "Wan 2.2 5B",
        "采样偏移",
        "文本编码器",
        "动作与构图",
        "负向提示词",
        "Wan 2.2 VAE",
        "首帧与镜头时长",
        "生成镜头",
        "分块解码",
        "按分镜帧率合成",
        "保存镜头 " + scene.key,
    )
    for item, label in zip(nodes.values(), labels, strict=True):
        item["_meta"] = {"title": label}
    return nodes
