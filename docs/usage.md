# 命令行与素材准备

从仓库根目录运行。每个输出目录都带独立后缀，下文的 `PLAN.json` 等名称请替换成实际返回的路径。命令含空格时给路径加引号。Codex 插件内部使用同一入口。

## 先做一次小样

```shell
python plugins/productstory/run.py doctor
python plugins/productstory/run.py demo --width 360 --variant story --theme dusk --out renders
python plugins/productstory/run.py check --plan docs/short.json --out renders
```

`doctor` 检查 FFmpeg、ffprobe、中文字体和语音环境的基本配置。第一次执行 `demo` 可以验证视频编码器是否可用。若没有中文字体，可指定 `--font` 或设置 `PRODUCT_STORY_FONT`。支持 `pine`、`dusk`、`clay` 三种配色。宽度可选 360、540、720 和 1080，均为 9∶16。

## 从参考片到分镜

```shell
python plugins/productstory/run.py inspect reference.mp4 --seconds 60 --out renders
python plugins/productstory/run.py new --name "随行帆布袋" --hook "腾不出手拿书？" --action "装好书，再扣上袋口。" --fact "袋口有一枚按扣。" --cta "先看看尺寸是否合适。" --audience "日常通勤的人" --style "自然窗光，写实近景" --variant both --out renders
```

`inspect` 每秒采样两帧，默认看前 300 秒。在 `contact.jpg` 查看最多 12 个时刻，`reference.json` 包含媒体参数和候选画面变化点。结合原片声音判断问题、转折、商品出现和收尾的时机。参考片素材不会自动进入成片。

`new` 创建两套可改写的时间线。上面是虚构例子。使用自己的商品时，逐一检查实物图、动作、细节和文案。编辑 `story.json` 的副本，再用 `check` 输出镜头名清单、SRT、文案和分镜表。

| 字段 | 约定 |
| --- | --- |
| `version` / `fps` | 版本 1，24 fps。时间由整数帧累计 |
| `name` / `title` / `copy` / `disclosure` | 商品名、封面标题、发布文案、画面标识 |
| `scenes` | 1–48 段，总时长最多 120 秒，按数组顺序播放 |
| `key` | 唯一镜头名。英文字母开头，允许字母、数字、下划线和短横线 |
| `frames` | 每段 6–720 帧。例如 72 帧是 3 秒 |
| `kind` | `scene` 接外部帧，`product` 用商品正面图。至少保留一次商品图 |
| `role` / `line` / `prompt` | 角色、字幕与配音文本、供画面生成使用的提示词 |

## 生成或接入镜头

```shell
python plugins/productstory/run.py wan --plan PLAN.json --scene hook --image start.png --unet VIDEO_MODEL.safetensors --clip TEXT_ENCODER.safetensors --vae VAE.safetensors --seed 7 --out renders
```

为指定的 `scene` 生成 ComfyUI API 图。换成服务器里实际存在的 **Wan 2.2 TI2V 5B** 扩散模型、匹配的文本编码器与 VAE。请使用单幅竖屏首帧。若素材是四格分镜表，先单独导出要生成的那一格，否则视频会保留整张拼图。首帧要放在该 ComfyUI 的 `input` 根目录，只传文件名。图默认使用 480×864，帧数向上对齐到 4n+1。将 API 图交给匹配的 ComfyUI 验证后再执行。生成完成后检查一致性，取出所需镜头。也可以用手里的原始视频直接合成。

在 ComfyUI 里，`ProductStoryPrompt` 的输出可以接入现有视频工作流。按镜头生成，分批保存有助于节省内存。长视频建议先剪出需要的几秒，尤其是经过 `VIDEO` 端口时。

## 本地配音

有现成人声时直接传 `--voice`，不需要安装 Qwen。要按分镜合成语音，准备可信的本地 **Qwen3-TTS CustomVoice** 模型目录、匹配的 PyTorch 和 `qwen-tts`。建议使用已有的独立虚拟环境，当前 Python 方式也可用。模型和音色的使用范围以提供方的说明为准。

**方法一　直接从语音环境运行**

```shell
python plugins/productstory/run.py voice --plan docs/story.json --model "/absolute/path/to/CustomVoice" --speaker Serena --role "甲=Vivian" --role "乙=Serena" --device cpu --out renders
```

**方法二　给 ComfyUI 和 Codex 共用一个语音环境**

在运行这两个程序的用户主目录下创建 `~/.config/product-story/voice.json`。Windows 可使用正斜杠书写路径。下面只展示字段格式，填入自己的绝对路径。不要提交这个文件。

```json
{
  "model": "/absolute/path/to/CustomVoice",
  "python": "/absolute/path/to/voice-environment/bin/python"
}
```

- `python` 是可选的独立解释器。Windows 虚拟环境通常以 `Scripts/python.exe` 结尾。省略它时使用当前 Python。只填写自己信任的程序。
- 也可以在启动前设置 `PRODUCT_STORY_TTS_MODEL` 和可选的 `PRODUCT_STORY_TTS_PYTHON`。设置模型环境变量后，以该组环境变量为准。解释器和权重路径不从共享工作流读取。
- 运行 `python plugins/productstory/run.py voice --plan docs/story.json --role "甲=Vivian" --role "乙=Serena" --out renders` 或直接加载工作流 04。CPU 为默认设备，显存足够且模型支持时可选 `cuda:0`。人声输出是单声道、48 kHz 的 `narration.wav`。
- 逐镜配音最多压缩到 1.5 倍速。若某句过长，按报错里的镜头名缩短文案或调整帧数。检查多音字、商品名、停顿和最后一个字是否清楚。

## 合成与交付

```shell
python plugins/productstory/run.py render --plan PLAN.json --product product.png --clip hook=opening.mp4 --clip try=action.mp4 --clip detail=detail.mp4 --voice narration.wav --strict --width 1080 --out renders
```

以上对应 15 秒分镜。30 秒对话还需要 `answer`、`turn`、`reply`。自定义分镜以 `check` 的 `slots` 为准。图片也可作单个镜头。以 `--quad "0.10,0.05 0.92,0.10 0.92,0.90 0.10,0.95"` 传入商品图的四角比例坐标。它会做透视校正，不能恢复被遮挡的细节。

- 未提供人声则没有对白音轨。人声超过成片时长会提示调整。背景音乐不足时循环，提供 `--music TRACK.wav` 可替换配乐。用 `--no-score` 关闭内置配乐，用 `--no-captions` 关闭对白字幕。画面标识仍保留。
- 首先查看 `render.json` 里的 `scene_inputs`、`product_fallback`、`narration`，然后在 `watch.html` 检查成片。检查商品名称、镜头边界、对白和字幕，并按实际信息更新 `publish.txt`。
- `film.mp4` 为 H.264 视频和 AAC 音频。`cover.jpg`、`captions.srt`、`mix.wav`、`story.json`、`storyboard.txt` 便于后续修改。移动预览时请保留同一目录下的这些文件。

## 本地 API 测试

[demo.api.json](demo.api.json) 是可提交的 prompt 对象。将内容放入本机 ComfyUI 的 `POST /prompt` 请求的 `prompt` 字段。用返回的 `prompt_id` 查询 `GET /history/{prompt_id}`。节点 3 的 `images[0].subfolder` 指向输出子目录，完整视频名为 `film.mp4`。只向自己管理的实例提交检查过的图。
