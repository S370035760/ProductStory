# ProductStory · 商品短片

把一张商品图、几句真实卖点和手里的镜头做成 **9∶16 微信视频号短片**。用 ComfyUI 拖节点，或在 Codex 里选择 `ProductStory` 描述需求。两边都能读写同一份 `story.json`。

- **先看样片**　没有显卡或模型也能试。虚构的点阵本样图由程序绘制，配乐由程序合成。
- **再换商品**　保留原图上的包装和字样，支持截图透视校正。开场、用法和细节可接 AI 生成视频、实拍素材或静帧。
- **最后验片**　每次单独保存 MP4、封面、字幕、音轨和可编辑分镜。打开 `watch.html`，点击台词跳到对应镜头。

[下载 v1.0.0 源码包](https://github.com/S370035760/ProductStory/releases/download/v1.0.0/ProductStory-1.0.0.zip) · [ComfyUI 工作流](example_workflows) · [Codex 技能](plugins/productstory/skills/product-story/SKILL.md) · [15 秒分镜](docs/short.json) · [30 秒分镜](docs/story.json) · [命令行与本地配音](docs/usage.md)

## 从这里开始

通用环境需要 Python 3.10 或更高版本、Pillow、NumPy、带 libx264 与 AAC 编码器的 FFmpeg、ffprobe 和中文字体。把 `ffmpeg` 与 `ffprobe` 加入 PATH。找不到字体时，设置环境变量 `PRODUCT_STORY_FONT` 为本地中文字体文件的绝对路径。

### ComfyUI

解压上方的 ZIP，把 `ProductStory` 文件夹放入 `custom_nodes`，或用下面的 Git 命令安装。两种方法任选一种。

使用支持 `VIDEO`、`LoadVideo` 和 `comfy_api.input_impl.VideoFromFile` 的 ComfyUI。在 **ComfyUI 根目录**执行，安装依赖时选择运行 ComfyUI 的那个 Python。已满足依赖可以跳过第二行。

```shell
git clone https://github.com/S370035760/ProductStory.git custom_nodes/ProductStory
python -m pip install -r custom_nodes/ProductStory/requirements.txt
```

正常重启 ComfyUI。在模板的扩展分类找到 **ProductStory**，也可以把下面的 JSON 拖进画布，点击「运行」。节点菜单位于 `ProductStory / 商品短片`。输出在当前 ComfyUI 的 `output/ProductStory/` 下。合成节点显示封面，`成片` 输出端口还能继续连接视频节点。

| 选哪个工作流 | 开始前准备 | 运行结果 |
| --- | --- | --- |
| [01 · 15 秒离线试片](example_workflows/01_15s_Offline.json) | 无需自备素材 | 5 段商品图、字幕和配乐 |
| [02 · 30 秒对话草稿](example_workflows/02_30s_Dialogue.json) | 无需自备素材 | 8 段商品图、对话字幕和配乐 |
| [03 · 换成自己的商品](example_workflows/03_Custom_Product.json) | 选择商品图和开场图，改写商品信息 | 保留开场，缺的镜头用商品图预览 |
| [04 · 30 秒本地配音](example_workflows/04_Qwen_Voice.json) | [配置 Qwen3-TTS CustomVoice](docs/usage.md#本地配音) | 两种音色、配乐、对话字幕及首镜提示词 |
| [05 · 15 秒完整素材](example_workflows/05_Full_15s.json) | 一张商品图、三个视频和一条对齐的 15 秒人声 | 开启严格模式，缺少镜头就提示补齐 |

首次使用 03 或 05 时，在每个加载节点选择自己的文件。示例文件名只是槽位。若先打开 ComfyUI 再放入文件，请刷新节点列表或重新打开工作流。前两套不调用语音或视频生成模型。

### Codex

使用提供 `codex plugin` 命令的 Codex CLI 安装。依赖使用本机可用的 Python 和 FFmpeg。

```shell
codex plugin marketplace add S370035760/ProductStory
codex plugin add product-story@product-story-tools
```

新开会话，输入 `$` 搜索并选择 `ProductStory`。在按插件名区分技能的客户端，完整名称为 `$product-story:product-story`。附上商品图和可以使用的素材，试试这样说。

> `$product-story:product-story` 先提炼这段参考片的开场、转折和商品露出时机。把商品换成我发的帆布袋，事实只用两根提手和袋口按扣。按 15 秒旁白和 30 秒对话各写一版。先用商品图做预览，再列出需要生成的镜头。

也可以直接给出三段镜头，请它合成并交付成片。Codex 和 ComfyUI 可以单独使用。两边同时安装时，复制 JSON 到分镜节点的 `story_json` 输入框即可复用时间线。

### 独立命令行

在仓库根目录执行以下命令。最后一行会返回实际生成的目录和 MP4 路径。

```shell
python -m pip install -r requirements.txt
python plugins/productstory/run.py doctor
python plugins/productstory/run.py demo --variant short --width 540 --out renders
```

## 一条 15 秒短片怎么接

| 时间 | 镜头 | 画面来源 | 文案用途 |
| --- | --- | --- | --- |
| 0–3 秒 | `hook` | 开场视频 | 提一个具体问题 |
| 3–5.17 秒 | `reveal` | 商品原图 | 报商品名 |
| 5.17–8.83 秒 | `try` | 演示视频 | 给出一个可照做的动作 |
| 8.83–12 秒 | `detail` | 细节视频 | 只说能核实的事实 |
| 12–15 秒 | `end` | 商品原图 | 引导查看详情或下一步 |

1. **商品分镜** 生成时间线、JSON、镜头清单与 SRT。填入 `story_json` 后以它为准。请改写所有示例文案。
2. **离线示例商品** 可直接接合成。正式使用时换成「加载图像」。
3. **商品图校正** 可选。四角按照左上、右上、右下、左下填写 0–1 坐标。留空不裁切。
4. **读取镜头提示** 给出正负提示词、Wan 帧数、镜头名和台词。连接自己的生成流程。
5. **添加镜头** 每次接一个 `VIDEO` 或一组 `IMAGE`，用 `previous` 串起来。影片只取画面，人声和配乐分别接入。
6. **本地配音** 可按角色生成对齐的 `AUDIO`。也能直接用「加载音频」替代这个节点。
7. **合成竖屏成片** 返回 `VIDEO`、封面和输出目录。先用 360 或 540 宽度预览，再切到 720 或 1080。帧率为 24 fps。

## 验收和使用范围

- 在 `render.json` 查看 `product_fallback`。非空时，所列镜头以商品图代替。严格模式检查是否接入每个表演镜头，仍需人工检查真实画面、时长和说法。短片段会定格补足，长片段从开头取用。
- 成片默认保留「AI 生成 · 剧情演绎 · 广告」角标。请按实际素材和发布场景核实标识、文案、商品及素材授权。示例里的商品卡话术只适用于已挂对应商品的场景。
- 参考片由使用者提供。命令行可抽帧和估算画面变化，解读与改写交给人或 Codex。仓库不含用户素材、模型权重或密钥。Wan 图只在本地生成 JSON，生成视频、口型和超分可另接已有工作流。工具不会自动下载模型、发起付费任务或发布到平台。
- 开发验证可运行 `python -m unittest discover -s tests -v`，会实际编码和解码短片，无需下载 AI 模型。API 用户可参考 [最小请求图](docs/demo.api.json) 和[详细用法](docs/usage.md)。

项目接入方式参见 [ComfyUI 自定义节点示例工作流](https://docs.comfy.org/custom-nodes/workflow_templates) 和 [OpenAI 插件开发文档](https://developers.openai.com/plugins/build/plugins)。
