"""Small, explicit timeline format. One frame clock for pictures, text and sound."""

from dataclasses import asdict, dataclass
from pathlib import Path
import json
import math
import re

FPS = 24
RATE = 48_000
SAMPLES = RATE // FPS
DEFAULTS = {
    "name": "点阵随记本",
    "hook": "开会记了满满一页，下一步做什么？",
    "action": "左边记想法，右边只写下一步。",
    "fact": "内页印着浅色点阵。",
    "cta": "想看内页，点开商品卡看看。",
}
NEGATIVE = "多余文字，水印，商标，身份变化，多余手指，变形，模糊，突兀切镜，画面闪烁，强烈晃动"


def text(value, label, limit, optional=False):
    if not isinstance(value, str):
        raise ValueError(f"{label} 需要文本")
    value = value.strip()
    if not optional and not value:
        raise ValueError(f"请填写{label}")
    if (
        len(value) > limit
        or re.search(r"[\x00-\x09\x0b-\x1f\x7f]", value)
        or (not optional and "\n\n" in value)
    ):
        raise ValueError(f"{label} 最多 {limit} 个字，请去掉控制字符和空行")
    return value


@dataclass(frozen=True)
class Scene:
    key: str
    frames: int
    line: str
    prompt: str
    role: str = "旁白"
    kind: str = "scene"

    def __post_init__(self):
        if not isinstance(self.key, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", self.key):
            raise ValueError("镜头名以英文字母开头，只可使用英文、数字、横线和下划线")
        if type(self.frames) is not int or not 6 <= self.frames <= 720:
            raise ValueError(f"{self.key} 的帧数应在 6 到 720 之间")
        if self.kind not in ("scene", "product"):
            raise ValueError("kind 只支持 scene 或 product")
        for key, label, limit in [("line", "台词", 56), ("prompt", "镜头描述", 1300), ("role", "角色", 12)]:
            object.__setattr__(self, key, text(getattr(self, key), label, limit))
        if self.line.count("\n") > 2 or "\n" in self.role:
            raise ValueError("每条台词最多三行，角色名仅一行")

    @property
    def wan_frames(self):
        # Wan 2.2 image-to-video accepts a frame count of 4n + 1.
        return 1 + 4 * math.ceil((self.frames - 1) / 4)


@dataclass(frozen=True)
class Plan:
    name: str
    title: str
    scenes: tuple[Scene, ...]
    copy: str = ""
    disclosure: str = "AI 生成 · 剧情演绎 · 广告"
    version: int = 1
    fps: int = FPS

    def __post_init__(self):
        if type(self.version) is not int or self.version != 1 or type(self.fps) is not int or self.fps != FPS:
            raise ValueError("仅支持版本 1，帧率固定为 24")
        for key, label, limit in [
            ("name", "商品名", 32),
            ("title", "标题", 48),
            ("copy", "发布文案", 1000),
            ("disclosure", "画面标识", 26),
        ]:
            object.__setattr__(self, key, text(getattr(self, key), label, limit, key == "copy"))
        if "\n" in self.name or "\n" in self.disclosure or self.title.count("\n") > 2:
            raise ValueError("商品名和标识仅一行，标题最多三行")
        if not 1 <= len(self.scenes) <= 48 or self.frames > FPS * 120:
            raise ValueError("每片 1 至 48 个镜头，最长 120 秒")
        if len(set(s.key.casefold() for s in self.scenes)) != len(self.scenes):
            raise ValueError("每个镜头名必须唯一")
        if not any(s.kind == "product" for s in self.scenes):
            raise ValueError("至少保留一个 kind 为 product 的原图镜头")

    @property
    def frames(self):
        return sum(s.frames for s in self.scenes)

    @property
    def keys(self):
        return [s.key for s in self.scenes if s.kind == "scene"]

    def timing(self):
        start = 0
        for scene in self.scenes:
            yield scene, start, start + scene.frames
            start += scene.frames

    def dumps(self):
        return json.dumps(asdict(self), indent=2, ensure_ascii=False) + "\n"

    @classmethod
    def loads(cls, raw):
        if not isinstance(raw, str) or len(raw) > 130_000:
            raise ValueError("分镜 JSON 过大或格式有误")
        try:
            obj = json.loads(raw)
            if not isinstance(obj, dict) or not isinstance(obj.get("scenes"), list):
                raise ValueError("分镜 JSON 需要 scenes 数组")
            obj["scenes"] = tuple(Scene(**s) for s in obj["scenes"])
            return cls(**obj)
        except (TypeError, json.JSONDecodeError, RecursionError) as exc:
            raise ValueError(f"无法读取分镜 JSON，请检查字段和引号。{exc}") from exc

    def srt(self):
        def stamp(frame):
            secs, ms = divmod(round(frame * 1000 / FPS), 1000)
            mins, sec = divmod(secs, 60)
            return f"00:{mins:02}:{sec:02},{ms:03}"

        return (
            "\n\n".join(
                f"{i}\n{stamp(a)} --> {stamp(b)}\n{s.line}" for i, (s, a, b) in enumerate(self.timing(), 1)
            )
            + "\n"
        )

    def sheet(self):
        chunks = [f"{self.name}　/　{self.frames / FPS:g} 秒　/　24 fps", self.title]
        for s, a, b in self.timing():
            kind = "保留商品原图" if s.kind == "product" else f"Wan 建议 {s.wan_frames} 帧"
            chunks.append(
                f"{s.key}　{a / FPS:.2f}–{b / FPS:.2f} 秒　{kind}\n{s.role}　{s.line}\n画面　{s.prompt}"
            )
        return "\n\n".join(chunks) + "\n"

    def save(self, folder):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        values = {
            "story.json": self.dumps(),
            "storyboard.txt": self.sheet(),
            "captions.srt": self.srt(),
            "publish.txt": (self.copy or self.title) + "\n\n" + self.name + "｜" + self.disclosure + "\n",
        }
        for name, value in values.items():
            (folder / name).write_text(value, encoding="utf-8")


def make_plan(variant, name, hook, action, fact, cta, *, audience="", style="自然光，生活短片"):
    """Create an editable draft. Verified claims always come from caller input."""
    name = text(name, "商品名", 32)
    hook = text(hook, "开场", 44)
    action = text(action, "使用方法", 48)
    fact = text(fact, "已核实的细节", 48)
    cta = text(cta, "结尾", 44)
    audience = text(audience, "受众", 50, True)
    style = text(style, "影像风格", 150)
    if variant not in ("short", "story"):
        raise ValueError("请选择 short 或 story")
    common = f"{style}。{('面向' + audience + '。') if audience else ''}同一人物和环境，竖屏，中近景，动作自然连贯，画面不生成字幕。"

    def shot(key, frames, line, action_prompt, role="旁白"):
        return Scene(key, frames, line, f"{common}{action_prompt}", role)

    def product(key, frames, line):
        return Scene(key, frames, line, "展示上传的商品原图，保留原有字样和包装。", kind="product")

    intro = f"抓拍一个日常困惑，人物停下手里的动作。情境为「{hook}」"
    demo = f"从侧后方展示具体动作「{action}」，不要虚构包装或未提供的功能。"
    detail = f"特写已经核实的细节「{fact}」，手指指向对应位置，主体清晰。"
    if variant == "short":
        scenes = (
            shot("hook", 72, hook, intro),
            product("reveal", 52, name),
            shot("try", 88, action, demo),
            shot("detail", 76, fact, detail),
            product("end", 72, cta),
        )
    else:
        demo_book = all(
            v == DEFAULTS[k] for k, v in [("name", name), ("hook", hook), ("action", action), ("fact", fact)]
        )
        a = "我把每句话都记下来了。" if demo_book else "我能换个办法试试吗？"
        b = "那你明天先做哪一件？" if demo_book else "可以。先看这个细节。"
        c = "那我把要做的第一件事圈出来。" if demo_book else "现在轮到我自己试一次了。"
        scenes = (
            shot("hook", 84, hook, intro, "甲"),
            shot("answer", 80, a, "反打另一人，抬眼回答。", "乙"),
            product("reveal", 72, name),
            shot("turn", 88, b, "第一人停顿，示意另一人自己动手。", "甲"),
            shot("try", 120, action, demo, "甲"),
            shot("detail", 92, fact, detail),
            shot("reply", 100, c, "镜头回到另一人，低头尝试刚才的动作。", "乙"),
            product("end", 84, cta),
        )
    return Plan(name, hook, scenes, f"{hook}\n{action}\n{fact}\n{cta}")
