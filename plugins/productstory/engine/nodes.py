"""ComfyUI nodes. They accept connected tensors, never arbitrary media paths or shell commands."""

from pathlib import Path
import json

from .media import crop_product, demo_product, from_tensor
from .plan import DEFAULTS, NEGATIVE, Plan, make_plan
from .render import PRESETS, WIDTHS, render

GROUP = "ProductStory/商品短片"


def string(default="", multiline=False, tip=""):
    return ("STRING", {"default": default, "multiline": multiline, "tooltip": tip})


def tensor(image):
    import torch
    import numpy as np

    return torch.from_numpy(np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0).unsqueeze(0)


class StoryPlan:
    CATEGORY = GROUP
    RETURN_TYPES = ("PRODUCTSTORY_PLAN", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("分镜", "story_json", "镜头清单", "SRT")
    FUNCTION = "build"
    DESCRIPTION = "按给定事实创建基础分镜。填写自定义 JSON 后使用 JSON 中的完整时间线。"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "variant": (["short", "story"], {"tooltip": "short 为 15 秒旁白，story 为 30 秒对话"}),
                "product_name": string(DEFAULTS["name"], tip="商品名"),
                "hook": string(DEFAULTS["hook"], True, "开场问题"),
                "action": string(DEFAULTS["action"], True, "具体用法"),
                "fact": string(DEFAULTS["fact"], True, "来自商品资料的事实"),
                "cta": string(DEFAULTS["cta"], True, "结尾，仅在挂了同款商品时使用商品卡话术"),
                "audience": string(tip="目标受众"),
                "style": string("暖色台灯，自然的家庭短片", True, "生成画面提示词使用的影像风格"),
                "story_json": string("", True, "可选。粘贴完整分镜 JSON，覆盖前面各项"),
            }
        }

    def build(
        self, variant, product_name, hook, action, fact, cta, audience="", style="自然光", story_json=""
    ):
        if story_json.strip():
            plan = Plan.loads(story_json)
        else:
            if product_name != DEFAULTS["name"] and all(
                val == DEFAULTS[k] for k, val in (("hook", hook), ("action", action), ("fact", fact))
            ):
                raise ValueError("更换商品后请同时更新开场、用法和事实，避免误用示例内容")
            plan = make_plan(variant, product_name, hook, action, fact, cta, audience=audience, style=style)
        return plan, plan.dumps(), plan.sheet(), plan.srt()


class StorySample:
    CATEGORY = GROUP
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("示例商品图",)
    FUNCTION = "sample"
    DESCRIPTION = "生成虚构的点阵本样图。正式出片请换成 Load Image 并修改分镜。"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}}

    def sample(self):
        return (tensor(demo_product()),)


class ProductFace:
    CATEGORY = GROUP
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("商品正面",)
    FUNCTION = "rectify"
    DESCRIPTION = "透视校正商品截图，按照左上、右上、右下、左下填写比例坐标。留空保留原图。"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "quad": string("", False, "例 0.10,0.05 0.92,0.10 0.92,0.90 0.10,0.95"),
            }
        }

    def rectify(self, image, quad=""):
        if len(image) != 1:
            raise ValueError("商品图需要单张 IMAGE")
        return (tensor(crop_product(from_tensor(image[0]), quad)),)


class StoryPrompt:
    CATEGORY = GROUP
    RETURN_TYPES = ("STRING", "STRING", "INT", "STRING", "STRING")
    RETURN_NAMES = ("正向提示词", "负向提示词", "Wan 帧数", "镜头名", "台词")
    FUNCTION = "select"
    DESCRIPTION = "按镜头名读取生成提示。商品正面会在合成时直接使用商品原图。"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "plan": ("PRODUCTSTORY_PLAN",),
                "key": string("hook", tip="使用分镜里 kind=scene 的 key"),
            }
        }

    def select(self, plan, key):
        scene = next((s for s in plan.scenes if s.key == key and s.kind == "scene"), None)
        if not scene:
            raise ValueError("可生成的镜头名为 " + ", ".join(plan.keys))
        return scene.prompt, NEGATIVE, scene.wan_frames, scene.key, scene.line


class StoryClip:
    CATEGORY = GROUP
    RETURN_TYPES = ("PRODUCTSTORY_CLIPS",)
    RETURN_NAMES = ("镜头组",)
    FUNCTION = "append"
    DESCRIPTION = "每次接入一组 IMAGE 帧或一个 VIDEO。将上一个镜头组接到 previous 可继续追加。"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "key": string("hook", tip="与分镜 key 对应，可连接上一节点的镜头名"),
                "fps": ("FLOAT", {"default": 24.0, "min": 1.0, "max": 240.0, "step": 0.1}),
            },
            "optional": {"frames": ("IMAGE",), "video": ("VIDEO",), "previous": ("PRODUCTSTORY_CLIPS",)},
        }

    def append(self, key, fps, frames=None, video=None, previous=None):
        clips = dict(previous or {})
        if not key or key in clips:
            raise ValueError("镜头名不能为空或重复")
        if (frames is None) == (video is None):
            raise ValueError("请只接入一种镜头，IMAGE 帧或 VIDEO")
        if video is not None:
            components = video.get_components()
            frames, fps = components.images, float(components.frame_rate)
        if not len(frames):
            raise ValueError("缺少镜头帧")
        clips[key] = frames, fps
        return (clips,)


class StoryVoice:
    CATEGORY = GROUP
    RETURN_TYPES = ("AUDIO",)
    RETURN_NAMES = ("配音",)
    FUNCTION = "speak"
    DESCRIPTION = "可选的离线 Qwen3-TTS CustomVoice 节点。可从个人配音配置调用独立 Python 环境。"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "plan": ("PRODUCTSTORY_PLAN",),
                "speaker": string("Serena"),
                "roles": string("{}", True, '可选角色分配，例如 {"甲":"Vivian","乙":"Serena"}'),
                "device": (["cpu", "cuda:0"],),
            }
        }

    def speak(self, plan, speaker, roles, device):
        import torch
        from comfy.utils import ProgressBar
        from comfy.model_management import throw_exception_if_processing_interrupted
        from .speech import configured_voice
        from .plan import RATE

        mapping = json.loads(roles or "{}")
        bar = ProgressBar(len(plan.scenes))
        y = configured_voice(
            plan, speaker, mapping, device, bar.update_absolute, throw_exception_if_processing_interrupted
        )
        return ({"sample_rate": RATE, "waveform": torch.from_numpy(y)[None, None, :]},)


class StoryExport:
    CATEGORY = GROUP
    RETURN_TYPES = ("VIDEO", "IMAGE", "STRING")
    RETURN_NAMES = ("成片", "发布封面", "成片目录")
    FUNCTION = "save"
    OUTPUT_NODE = True
    DESCRIPTION = (
        "输出到 ComfyUI 的 output/ProductStory。严格模式检查所有表演镜头，否则缺少的镜头以商品图预览。"
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "plan": ("PRODUCTSTORY_PLAN",),
                "product": ("IMAGE",),
                "width": ([str(w) for w in WIDTHS], {"default": "720", "tooltip": "9∶16 竖屏，选择画面宽度"}),
                "theme": (list(PRESETS),),
                "captions": ("BOOLEAN", {"default": True, "tooltip": "对白字幕开关，保留角标"}),
                "piano": ("BOOLEAN", {"default": True, "tooltip": "如已连接外部配乐则使用外部音轨"}),
                "strict": ("BOOLEAN", {"default": False, "tooltip": "所有表演镜头均已接入时才输出"}),
                "prefix": string("story", tip="目录前缀，仅用作名称"),
            },
            "optional": {"clips": ("PRODUCTSTORY_CLIPS",), "voice": ("AUDIO",), "music": ("AUDIO",)},
        }

    def save(
        self, plan, product, width, theme, captions, piano, strict, prefix, clips=None, voice=None, music=None
    ):
        from comfy.utils import ProgressBar
        from comfy.model_management import throw_exception_if_processing_interrupted
        from comfy_api.input_impl import VideoFromFile
        import folder_paths
        from PIL import Image

        if len(product) != 1:
            raise ValueError("商品图只接入一张。视频请通过镜头组接入")
        bar = ProgressBar(plan.frames)

        def advance(current, total):
            throw_exception_if_processing_interrupted()
            bar.update_absolute(current, total)

        root = Path(folder_paths.get_output_directory()).resolve()
        output = (root / "ProductStory").resolve()
        if output.parent != root:
            raise ValueError("请检查 ProductStory 输出目录的链接")
        dest = render(
            plan,
            from_tensor(product[0]),
            output,
            clips=clips,
            voice=voice,
            music=music,
            score=piano,
            width=int(width),
            theme=theme,
            captions=captions,
            strict=strict,
            prefix=prefix,
            progress=advance,
        )
        with Image.open(dest / "cover.jpg") as img:
            thumb = tensor(img)
        ui = {
            "images": [
                {"filename": "cover.jpg", "subfolder": dest.relative_to(root).as_posix(), "type": "output"}
            ]
        }
        return {"ui": ui, "result": (VideoFromFile(str(dest / "film.mp4")), thumb, str(dest))}


NODES = {
    "ProductStoryPlan": (StoryPlan, "01 · 商品分镜 / Plan"),
    "ProductStorySample": (StorySample, "02 · 离线示例商品 / Sample"),
    "ProductStoryFace": (ProductFace, "03 · 商品图校正 / Product Face"),
    "ProductStoryPrompt": (StoryPrompt, "04 · 读取镜头提示 / Wan Prompt"),
    "ProductStoryClip": (StoryClip, "05 · 添加镜头 / Add Clip"),
    "ProductStoryVoice": (StoryVoice, "06 · 本地配音 / Qwen3-TTS"),
    "ProductStoryExport": (StoryExport, "07 · 合成竖屏成片 / Export"),
}
NODE_CLASS_MAPPINGS = {key: pair[0] for key, pair in NODES.items()}
NODE_DISPLAY_NAME_MAPPINGS = {key: "ProductStory " + pair[1] for key, pair in NODES.items()}
