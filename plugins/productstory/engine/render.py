"""Portrait video composition from the shared frame timeline."""

from contextlib import suppress
from pathlib import Path
import html
import json
import re
import shutil
import subprocess
import tempfile
import uuid

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .audio import mix
from .media import Resample, WIN_HIDE, binary, font, font_spec, frames_for, verify
from .plan import FPS

PRESETS = {
    "pine": ("#102f2e", "#2b5949", "#ffde8d", "#fff9ee"),
    "dusk": ("#131937", "#414671", "#ffcb92", "#fff8ee"),
    "clay": ("#44231e", "#875242", "#ffdf9e", "#fff6e9"),
}
WIDTHS = (360, 540, 720, 1080)
PUNCT = "，。、！？：；）】》”’…,.?!)]"


def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def wrap(line, face, width):
    rows = []
    for part in line.splitlines():
        buf = ""
        for char in part.strip():
            if buf and face.getlength(buf + char) > width:
                cut = len(buf)
                if char in PUNCT or buf[-1] in "（《“‘【(":
                    cut -= 1
                elif char.isascii() and char.isalnum() and " " in buf:
                    cut = buf.rfind(" ") + 1
                cut = max(1, cut)
                rows.append(buf[:cut].strip())
                buf = buf[cut:]
            buf += char
        if buf.strip():
            rows.append(buf.strip())
    return rows


def headline(line, spec, start, width):
    """Find the largest readable layout without erasing any characters."""
    for size in range(start, 26, -2):
        face = font(spec, size, 820)
        rows = wrap(line, face, width)
        if 1 <= len(rows) <= 3 and all(face.getlength(s) <= width for s in rows):
            return face, rows
    raise ValueError(f"字幕太长，请拆成两个镜头。{line[:16]}")


def background(size, theme):
    w, h = size
    low, high = (np.array(bytes_to_rgb(c), dtype=np.float32) for c in PRESETS[theme][:2])
    yy, xx = np.ogrid[:h, :w]
    level = np.exp(-((xx / w - 0.35) ** 2 * 2.6 + (yy / h - 0.22) ** 2 * 5.8))
    light = low + (high - low) * level[..., None]
    grain = np.random.default_rng(714).normal(0, 1.28, (h, w, 1))
    return Image.fromarray(np.clip(light + grain, 0, 255).astype(np.uint8))


def bytes_to_rgb(c):
    return tuple(bytes.fromhex(c[1:]))


def _sprite(product, size, angle, zoom):
    """Render the exact supplied face with a shaded paper edge and cast shadow."""
    w, h = size
    face = ImageOps.contain(product, (round(0.76 * w * zoom), round(0.53 * h * zoom)), Resample.LANCZOS)
    pad = max(9, int(w * 0.064))
    plate = Image.new("RGBA", (face.width + pad * 2, face.height + pad * 2))
    shadow = Image.new("L", plate.size)
    ImageDraw.Draw(shadow).rectangle(
        (pad * 1.18, pad * 1.38, pad * 1.18 + face.width, pad * 1.38 + face.height), fill=150
    )
    plate.putalpha(shadow.filter(ImageFilter.GaussianBlur(0.27 * pad)))
    draw = ImageDraw.Draw(plate)
    for k in range(max(2, round(w * 0.009)), 0, -1):
        draw.rectangle(
            (pad + k // 3, pad + k, pad + face.width - 1 + k // 3, pad + face.height - 1 + k),
            fill=("#b2a390", "#cfc2b0")[k % 2],
        )
    plate.paste(face, (pad, pad))
    return plate.rotate(angle, Resample.BICUBIC, expand=True)


class Layout:
    def __init__(self, plan, product, width, theme, font_path=None):
        if width not in WIDTHS or theme not in PRESETS:
            raise ValueError("不支持的尺寸或配色")
        self.plan, self.product = plan, product
        self.size = width, width * 16 // 9
        self.scale = width / 1080
        self.palette = PRESETS[theme]
        self.bg = background(self.size, theme)
        self.spec = font_spec(plan.dumps(), font_path)
        self.labels = {}
        self.disclosure = self.disclosure_layer()
        self.shade = Image.new("RGBA", (1, 1920), (6, 10, 16, 0))
        self.shade.putalpha(
            Image.fromarray(
                np.array([int(169 * smooth((i - 945) / 755)) for i in range(1920)], np.uint8)[:, None]
            )
        )
        self.shade = self.shade.resize(self.size)
        self.last_art = None
        self.last_key = None

    def disclosure_layer(self):
        label = self.plan.disclosure
        face = font(self.spec, 29, 620)
        while face.getlength(label) > 910:
            face = font(self.spec, face.size - 1, 620)
        w = int(face.getlength(label)) + 44
        layer = Image.new("RGBA", (w, 62))
        d = ImageDraw.Draw(layer)
        d.rounded_rectangle((0, 0, w - 1, 61), radius=13, fill=(7, 14, 18, 166))
        d.text((w / 2, 31), label, anchor="mm", font=face, fill="#fffaf0")
        return layer.resize((round(w * self.scale), round(62 * self.scale)), Resample.LANCZOS)

    def artwork(self, pos, idx, poster=False):
        # Keep the title in focus even when the user uploads a low-resolution product card.
        t = smooth(pos)
        direction = 1 if idx % 2 == 0 else -1
        angle = 2.7 if poster else direction * (2.5 - 1.35 * t)
        zoom = 0.94 if poster else 0.945 + 0.05 * t
        key = (round(angle, 2), round(zoom, 3))
        if self.last_key != key:
            self.last_art = _sprite(self.product, self.size, *key)
            self.last_key = key
        item = self.last_art
        base = self.bg.copy()
        x = round(self.size[0] * 0.487 - item.width / 2)
        y = round(self.size[1] * (0.344 if poster else 0.362) - item.height / 2)
        base.paste(item, (x, y), item)
        return base

    def heading(self, line, big, poster, role):
        key = (line, big, poster, role)
        if key in self.labels:
            return self.labels[key]
        layer = Image.new("RGBA", (1080, 600))
        draw = ImageDraw.Draw(layer)
        face, rows = headline(line, self.spec, 94 if big else 76, 866)
        step = int(face.size * 1.26)
        y = (246 if poster else 277) - int((len(rows) - 1) * step / 2)
        extra = self.plan.name if poster else role
        if extra and extra not in ("旁白", "甲", "乙"):
            small = font(self.spec, min(42, int(852 / max(len(extra), 1))), 680)
            draw.text(
                (520, y - step * 0.85),
                extra,
                font=small,
                fill=self.palette[2],
                anchor="mm",
                stroke_width=2,
                stroke_fill="#101c1b",
            )
        for i, row in enumerate(rows):
            color = self.palette[2] if big and i == len(rows) - 1 else self.palette[3]
            draw.text(
                (520, y + i * step + 5),
                row,
                anchor="mm",
                font=face,
                stroke_width=5,
                stroke_fill=(12, 18, 18, 165),
                fill=(12, 18, 18, 165),
            )
            draw.text(
                (520, y + i * step),
                row,
                anchor="mm",
                font=face,
                fill=color,
                stroke_width=3,
                stroke_fill=(16, 22, 23, 235),
            )
        final = layer.resize((self.size[0], round(600 * self.scale)), Resample.LANCZOS)
        self.labels[key] = final
        return final

    def finish(self, image, scene, idx, is_card, captions=True, poster=False):
        if not is_card and captions:
            image.paste(self.shade, (0, 0), self.shade)
        if captions:
            line = self.plan.title if poster else scene.line
            label = self.heading(
                line, poster or idx in (0, len(self.plan.scenes) - 1), poster, "" if is_card else scene.role
            )
            image.paste(label, (0, round((1130 if is_card else 1085) * self.scale)), label)
        image.paste(self.disclosure, (round(49 * self.scale), round(96 * self.scale)), self.disclosure)
        return image

    def cover(self):
        return self.finish(self.artwork(0, 0, True), self.plan.scenes[0], 0, True, True, True)


def safe_prefix(value):
    name = re.sub(r"[^A-Za-z0-9_\-\u3400-\u9fff]+", "-", str(value)).strip("-_")[:42]
    return name or "story"


def review_page(plan, missing):
    marks = []
    for s, start, _end in plan.timing():
        tag = "商品图" if s.kind == "product" else "商品图占位" if s.key in missing else html.escape(s.role)
        marks.append(
            f'<button data-t="{start / FPS:.6f}"><b>{start / FPS:.2f}s · {tag}</b>'
            f"<span>{html.escape(s.line)}</span></button>"
        )
    title = html.escape(plan.title)
    return f"""<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>
body{{background:#faf6ed;color:#193f38;font:16px/1.6 system-ui;margin:5% auto;width:min(92vw,940px)}}
h1{{font-size:clamp(22px,4vw,36px)}}main{{display:grid;grid-template-columns:38% 1fr;gap:5%}}
video{{position:sticky;top:14px;width:100%;border-radius:13px;background:#172926;aspect-ratio:9/16}}
button{{display:block;text-align:left;padding:14px;width:100%;background:none;color:inherit;border:0;
border-left:3px solid transparent;border-bottom:1px solid #d8d5cb;cursor:pointer;font:inherit}}
button:hover,.on{{background:#f6eac9;border-left-color:#976c12}}b{{display:block;font-size:13px;color:#805313}}
a{{color:#24645b;margin-right:14px}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}}
@media(max-width:650px){{main{{display:block}}video{{display:block;width:min(70vw,37vh);position:static;margin:0 auto 14px}}}}
</style><h1>{title}</h1><main><video id="movie" controls preload="metadata" playsinline poster="cover.jpg" src="film.mp4"></video>
<div>{"".join(marks)}<p><a href="film.mp4">成片</a><a href="cover.jpg">封面</a><a href="captions.srt">字幕</a><a href="story.json">分镜</a></p>
<h2>发布文案</h2><pre>{html.escape(plan.copy or plan.title)}\n\n{html.escape(plan.name)}｜{html.escape(plan.disclosure)}</pre></div></main>
<script>
const v=document.querySelector("video"),bs=Array.from(document.querySelectorAll("button"));
bs.forEach(b=>b.onclick=()=>{{v.currentTime=Number(b.dataset.t)+.001;v.play()}});
v.ontimeupdate=()=>bs.forEach((b,i)=>b.classList.toggle("on",
  +b.dataset.t<=v.currentTime && (!bs[i+1] || +bs[i+1].dataset.t>v.currentTime)));
</script></html>"""


def _encode(plan, work, layout, clips, captions, progress):
    w, h = layout.size
    vf = "scale=out_color_matrix=bt709:in_range=full:out_range=tv,format=yuv420p"
    args = [
        binary("ffmpeg"),
        "-nostdin",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{w}x{h}",
        "-r",
        str(FPS),
        "-i",
        "pipe:0",
        "-i",
        str(work / "mix.wav"),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-threads",
        "4",
        "-preset",
        "veryfast",
        "-crf",
        "17",
        "-g",
        "48",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-colorspace",
        "bt709",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        str(work / "film.mp4"),
    ]
    with tempfile.TemporaryFile(dir=work) as log:
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stderr=log, creationflags=WIN_HIDE)
        try:
            for idx, (scene, start, _end) in enumerate(plan.timing()):
                source = clips.get(scene.key)
                frames = None if source is None else frames_for(source, scene.frames, layout.size)
                try:
                    for j in range(scene.frames):
                        if progress and j % 8 == 0:
                            progress(start + j, plan.frames)
                        if frames is None:
                            image = layout.artwork(j / (scene.frames - 1), idx)
                        else:
                            image = next(frames)
                        layout.finish(image, scene, idx, source is None, captions)
                        proc.stdin.write(image.tobytes())
                finally:
                    if frames is not None:
                        frames.close()
            proc.stdin.close()
            if proc.wait(timeout=120):
                raise BrokenPipeError("FFmpeg")
        except BrokenPipeError as exc:
            proc.wait(timeout=15)
            log.seek(0)
            raise RuntimeError("视频编码失败。" + log.read().decode("utf8", "replace")[-500:]) from exc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if not proc.stdin.closed:
                with suppress(OSError):
                    proc.stdin.close()


def render(
    plan,
    product,
    output,
    *,
    clips=None,
    voice=None,
    music=None,
    score=True,
    width=720,
    theme="pine",
    captions=True,
    strict=False,
    prefix="story",
    font_path=None,
    progress=None,
):
    """Publish a new folder only after a successful, verified mux."""
    clips = dict(clips or {})
    unknown = set(clips) - set(plan.keys)
    if unknown:
        raise ValueError("无此镜头或试图替换原图镜头。" + ", ".join(sorted(unknown)))
    missing = [k for k in plan.keys if k not in clips]
    if strict and missing:
        raise ValueError("缺少镜头。" + ", ".join(missing))
    binary("ffmpeg")
    binary("ffprobe")
    layout = Layout(plan, product, width, theme, font_path)
    root = Path(output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    folder = root / (safe_prefix(prefix) + "_" + uuid.uuid4().hex[:12])
    temp = Path(tempfile.mkdtemp(prefix=".product-story-", dir=root))
    try:
        plan.save(temp)
        layout.cover().save(temp / "cover.jpg", quality=96, subsampling=0)
        mix(temp / "mix.wav", plan, voice, music, score)
        _encode(plan, temp, layout, clips, captions, progress)
        info = verify(temp / "film.mp4", width, plan.frames)
        info.update(
            {
                "scene_inputs": sorted(clips),
                "product_fallback": missing,
                "narration": voice is not None,
                "captions": captions,
                "music": "provided" if music is not None else "piano" if score else "none",
            }
        )
        (temp / "render.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf8")
        (temp / "watch.html").write_text(review_page(plan, missing), encoding="utf8")
        if progress:
            progress(plan.frames, plan.frames)
        temp.rename(folder)
    finally:
        if temp.exists() and temp.parent == root and temp.name.startswith(".product-story-"):
            shutil.rmtree(temp)
    return folder
