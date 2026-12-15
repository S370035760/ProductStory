"""Local inputs, text metrics and product artwork. No filesystem paths in a story."""

from functools import lru_cache
from pathlib import Path
import os
import re
import shutil
import subprocess
import json

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .plan import FPS

Resample = Image.Resampling
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".mkv", ".webm", ".avi"}
AUDIO_EXT = {".wav", ".flac", ".aac", ".mp3", ".m4a", ".ogg", ".opus"}
WIN_HIDE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WINDOWS_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
FONT_OPTIONS = (
    (str(WINDOWS_FONTS / "NotoSansSC-VF.ttf"), 0),
    (str(WINDOWS_FONTS / "msyhbd.ttc"), 0),
    ("/System/Library/Fonts/PingFang.ttc", 2),
    ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    (str(WINDOWS_FONTS / "arialbd.ttf"), 0),
)


def binary(name):
    location = shutil.which(name)
    if not location:
        raise RuntimeError(f"找不到 {name}，请安装 FFmpeg 并添加到 PATH")
    return location


def local_file(path, formats):
    path = Path(path).expanduser().resolve()
    if not path.is_file() or path.suffix.lower() not in formats:
        raise ValueError(f"请提供本地媒体文件，支持 {' '.join(sorted(formats))}。文件名为 {path.name}")
    return path


def image_file(path):
    with Image.open(local_file(path, IMAGE_EXT)) as img:
        if img.width * img.height > 45_000_000:
            raise ValueError("请把单张图片缩小到 4500 万像素以内")
        return flatten(ImageOps.exif_transpose(img))


def flatten(img):
    if img.mode == "RGB":
        return img.copy()
    if "A" in img.getbands() or "transparency" in img.info:
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, "#fffaf1")
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img.convert("RGB")


def crop_product(image, quad=""):
    """Rectify a photographed face via TL, TR, BR, BL normalized corners."""
    if not quad.strip():
        return flatten(image)
    try:
        points = np.array([float(x) for x in re.split(r"[,，;；\s]+", quad.strip())]).reshape(4, 2)
    except ValueError as exc:
        raise ValueError("需要四组 x,y 坐标。按左上、右上、右下、左下顺序填入 0 到 1 的值") from exc
    if not np.isfinite(points).all() or points.min() < 0 or points.max() > 1:
        raise ValueError("四角坐标必须在 0 到 1 之间")
    pts = points * np.array(image.size)
    d = np.roll(pts, -1, axis=0) - pts
    t = np.roll(d, -1, axis=0)
    lengths = np.linalg.norm(d, axis=1)
    if (d[:, 0] * t[:, 1] - d[:, 1] * t[:, 0] <= 0).any() or min(lengths) < 4:
        raise ValueError("四角应按左上、右上、右下、左下组成非交叉凸四边形")
    w = int(round((lengths[0] + lengths[2]) / 2))
    h = int(round((lengths[1] + lengths[3]) / 2))
    if w * h > 45_000_000:
        raise ValueError("透视校正区域过大")
    matrix = []
    for (x, y), (u, v) in zip(((0, 0), (w, 0), (w, h), (0, h)), pts, strict=True):
        matrix += [[x, y, 1, 0, 0, 0, -x * u, -y * u], [0, 0, 0, x, y, 1, -x * v, -y * v]]
    coeff = tuple(np.linalg.solve(matrix, pts.ravel()))
    return flatten(image).transform((w, h), Image.Transform.PERSPECTIVE, coeff, Resample.BICUBIC)


def font_spec(content, path=None):
    custom = path or os.environ.get("PRODUCT_STORY_FONT")
    options = [(str(Path(custom).expanduser()), 0)] if custom else FONT_OPTIONS
    for filename, index in options:
        if not Path(filename).is_file():
            continue
        try:
            probe = ImageFont.truetype(filename, 40, index=index)
        except OSError:
            continue
        if re.search(r"[\u3400-\u9fff]", content) and bytes(probe.getmask("书")) == bytes(
            probe.getmask("影")
        ):
            continue
        return filename, index
    raise ValueError("缺少可用字体。请安装思源黑体或设置 PRODUCT_STORY_FONT 为本地中文字体文件")


@lru_cache(maxsize=96)
def font(spec, size, weight=700):
    face = ImageFont.truetype(spec[0], max(int(size), 8), index=spec[1])
    try:
        axes = face.get_variation_axes()
        values = [a["default"] for a in axes]
        for i, axis in enumerate(axes):
            if b"weight" in axis["name"].lower() or axis["name"] == b"wght":
                values[i] = min(max(axis["minimum"], weight), axis["maximum"])
        face.set_variation_by_axes(values)
    except (AttributeError, ValueError, OSError):
        pass
    return face


def demo_product(font_path=None):
    """A fictitious stationery cover for the offline smoke test, drawn at run time."""
    spec = font_spec("点阵随记本", font_path)
    img = Image.new("RGB", (672, 940), "#17433e")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 27, 940), fill="#103932")
    draw.line((36, 0, 36, 940), fill="#548374", width=2)
    for x in range(81, 620, 24):
        for y in range(85, 822, 24):
            draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill="#608478")
    draw.rounded_rectangle((70, 120, 607, 413), radius=4, fill="#f6edd7")
    draw.text((104, 167), "点阵随记本", font=font(spec, 79, 860), fill="#163c36")
    draw.line((106, 304, 564, 304), width=2, fill="#9b8975")
    draw.text((107, 327), "D O T   G R I D", font=font(spec, 32), fill="#755c35")
    draw.arc((298, 535, 562, 799), 0, 360, fill="#f7d08a", width=7)
    draw.line((197, 796, 558, 579), fill="#f7d08a", width=7)
    draw.text((84, 841), "示例样品", font=font(spec, 28), fill="#ead5a8")
    return img


def probe(path):
    args = [
        binary("ffprobe"),
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-show_entries",
        "stream=codec_type,codec_name,width,height,nb_frames,avg_frame_rate,duration,sample_rate:format=duration,size",
        "-of",
        "json",
        str(Path(path).resolve()),
    ]
    run = subprocess.run(args, capture_output=True, timeout=45, creationflags=WIN_HIDE)
    if run.returncode:
        raise ValueError(f"媒体信息不可读。{run.stderr.decode('utf8', 'replace')[-350:]}")
    return json.loads(run.stdout)


def verify(path, width, frames):
    data = probe(path)
    tracks = {s["codec_type"]: s for s in data["streams"]}
    v, a = tracks.get("video", {}), tracks.get("audio", {})
    good = (
        v.get("width") == width
        and v.get("height") == width * 16 // 9
        and int(v.get("nb_frames", 0)) == frames
        and v.get("codec_name") == "h264"
        and v.get("avg_frame_rate") == f"{FPS}/1"
        and a.get("codec_name") == "aac"
        and int(a.get("sample_rate", 0)) == 48000
        and abs(float(a.get("duration", 0)) - frames / FPS) < 0.04
    )
    if not good:
        raise RuntimeError("输出的尺寸、帧数或音频时长与分镜不匹配")
    return data


def from_tensor(frame):
    arr = frame.detach().float().cpu().numpy()
    if arr.ndim != 3 or arr.shape[-1] not in (3, 4):
        raise ValueError("需要形状为 [帧数, 高, 宽, 3 或 4] 的 IMAGE")
    return flatten(Image.fromarray(np.clip(np.rint(arr * 255), 0, 255).astype("uint8")))


def frames_for(source, count, size):
    """Full bleed shots. Stills hold, videos run at original speed and hold their last frame."""
    if isinstance(source, Image.Image):
        frame = ImageOps.fit(flatten(source), size, Resample.LANCZOS)
        for _ in range(count):
            yield frame.copy()
        return
    if isinstance(source, (str, Path)):
        file = local_file(source, IMAGE_EXT | VIDEO_EXT)
        if file.suffix.lower() in IMAGE_EXT:
            yield from frames_for(image_file(file), count, size)
            return
        w, h = size
        vf = (
            f"fps={FPS},scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},setsar=1,tpad=stop_mode=clone:stop_duration={count / FPS:.4f}"
        )
        args = [
            binary("ffmpeg"),
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file,pipe",
            "-threads",
            "2",
            "-i",
            str(file),
            "-map",
            "0:v:0",
            "-vf",
            vf,
            "-an",
            "-frames:v",
            str(count),
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
        with subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=WIN_HIDE
        ) as proc:
            try:
                for _ in range(count):
                    buf = proc.stdout.read(w * h * 3)
                    if len(buf) != w * h * 3:
                        raise ValueError(f"镜头解码不完整。{file.name}")
                    yield Image.frombytes("RGB", size, buf)
            finally:
                proc.stdout.close()
                if proc.poll() is None:
                    proc.terminate()
        return
    batch, fps = source
    if not len(batch) or not 1 <= fps <= 240:
        raise ValueError("镜头批次为空或帧率无效")
    for i in range(count):
        frame = from_tensor(batch[min(round(i * fps / FPS), len(batch) - 1)])
        yield ImageOps.fit(frame, size, Resample.BICUBIC)
