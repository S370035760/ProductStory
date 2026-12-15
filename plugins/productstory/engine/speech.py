"""Optional speech in the host Python or in a separate, owner-configured environment."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import wave

import numpy as np

from .audio import narrate
from .media import WIN_HIDE
from .plan import RATE, SAMPLES


def settings():
    """Never take Python or weight paths from a shared graph or its input data."""
    model = os.environ.get("PRODUCT_STORY_TTS_MODEL")
    interpreter = os.environ.get("PRODUCT_STORY_TTS_PYTHON")
    if not model:
        cfg = Path.home() / ".config" / "product-story" / "voice.json"
        if cfg.is_file():
            values = json.loads(cfg.read_text(encoding="utf-8-sig"))
            if not isinstance(values, dict):
                raise ValueError("配音配置需要 model 和可选的 python 字段")
            model = values.get("model")
            interpreter = interpreter or values.get("python")
    if not isinstance(model, str) or not model or not Path(model).is_absolute():
        raise ValueError("请用 PRODUCT_STORY_TTS_MODEL 或个人 voice.json 指定本地模型绝对路径")
    if interpreter and (
        not isinstance(interpreter, str)
        or not Path(interpreter).is_absolute()
        or not Path(interpreter).is_file()
    ):
        raise ValueError("配音配置的 Python 绝对路径不可用")
    return Path(model), Path(interpreter) if interpreter else None


def configured_voice(plan, speaker, roles, device, progress=None, interrupt=None):
    """Call our installed CLI only. The subprocess receives a sanitized plan, never a command."""
    model, python = settings()
    if device not in ("cpu", "cuda:0") or not isinstance(speaker, str) or not speaker.strip():
        raise ValueError("请选择配音设备并填写音色名")
    if not isinstance(roles, dict) or set(roles) - {s.role for s in plan.scenes}:
        raise ValueError("配音角色必须存在于分镜中")
    if any(not isinstance(v, str) or not v.strip() or len(v) > 64 for v in [speaker, *roles.values()]):
        raise ValueError("音色名为 1–64 个字符")
    if not python:

        def step(i, total):
            if interrupt:
                interrupt()
            if progress:
                progress(i, total)

        return narrate(plan, model, speaker, roles, device, step)

    entry = Path(__file__).resolve().parents[1] / "run.py"
    with tempfile.TemporaryDirectory(prefix="product-story-voice-") as work:
        folder = Path(work)
        paper = folder / "plan.json"
        paper.write_text(plan.dumps(), encoding="utf8")
        args = [
            str(python),
            "-E",
            "-s",
            "-B",
            "-X",
            "utf8",
            str(entry),
            "voice",
            "--model",
            str(model),
            "--plan",
            str(paper),
            "--speaker=" + speaker,
            "--device",
            device,
            "--out",
            str(folder),
        ]
        args += [f"--role={k}={v}" for k, v in roles.items()]
        env = dict(
            os.environ,
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            TOKENIZERS_PARALLELISM="false",
            OMP_NUM_THREADS="3",
            MKL_NUM_THREADS="3",
        )
        if progress:
            progress(0, len(plan.scenes))
        with (folder / "worker.log").open("w+b") as log:
            with subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log,
                cwd=folder,
                env=env,
                creationflags=WIN_HIDE,
            ) as proc:
                try:
                    while proc.poll() is None:
                        if interrupt:
                            interrupt()
                        try:
                            proc.wait(timeout=0.6)
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            if proc.returncode:
                log.seek(max(0, log.tell() - 2048))
                details = log.read().decode("utf8", "replace").strip().splitlines()
                last = details[-1][:280] if details else str(proc.returncode)
                raise RuntimeError("独立环境配音失败。" + last)
        files = list(folder.glob("voice_*/narration.wav"))
        if len(files) != 1:
            raise RuntimeError("配音程序没有返回可用的音轨")
        with wave.open(str(files[0]), "rb") as wav:
            count = plan.frames * SAMPLES
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()) != (
                1,
                2,
                RATE,
                count,
            ):
                raise ValueError("配音格式或时长与分镜不相符")
            audio = np.frombuffer(wav.readframes(count), dtype="<i2").astype("float32") / 32768
        if progress:
            progress(len(plan.scenes), len(plan.scenes))
        return audio
