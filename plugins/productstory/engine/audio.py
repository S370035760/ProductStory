"""Deterministic stereo score and optional user tracks. No cloud voices."""

from pathlib import Path
import math
import subprocess
import wave

import numpy as np

from .media import AUDIO_EXT, VIDEO_EXT, WIN_HIDE, binary, local_file
from .plan import RATE, SAMPLES


def fade(x, start=0.008, end=0.035):
    for part, length in ((x, start), (x[::-1], end)):
        n = min(round(length * RATE), len(part))
        if n:
            part[:n] *= np.linspace(0, 1, n, dtype=np.float32).reshape((-1,) + (1,) * (part.ndim - 1))
    return x


def pcm(path, data):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1 if data.ndim == 1 else data.shape[1])
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(data, -1, 1) * 32767).round().astype("<i2").tobytes())


def _decode(raw, n):
    if isinstance(raw, dict):
        t = raw["waveform"]
        sample_rate = int(raw["sample_rate"])
        if t.ndim != 3 or t.shape[0] != 1 or not 1 <= t.shape[1] <= 8 or not 8000 <= sample_rate <= 192000:
            raise ValueError("AUDIO 需要单个批次，采样率 8–192 kHz")
        x = t[0, :, : math.ceil(n * sample_rate / RATE)].detach().float().cpu().numpy().T
        if len(x) == 0 or not np.isfinite(x).all():
            raise ValueError("音轨为空或含无效采样")
        pos = np.arange(round(len(x) * RATE / sample_rate)) * sample_rate / RATE
        return np.stack(
            [np.interp(pos, np.arange(len(x)), x[:, i % x.shape[1]]) for i in range(2)], 1
        ).astype("float32")
    fp = local_file(raw, AUDIO_EXT | VIDEO_EXT)
    run = subprocess.run(
        [
            binary("ffmpeg"),
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(fp),
            "-map",
            "0:a:0",
            "-t",
            f"{n / RATE:.6f}",
            "-ac",
            "2",
            "-ar",
            str(RATE),
            "-f",
            "f32le",
            "pipe:1",
        ],
        capture_output=True,
        timeout=120,
        creationflags=WIN_HIDE,
    )
    if run.returncode or not run.stdout:
        raise ValueError(f"无法解码音轨。{fp.name}")
    return np.frombuffer(run.stdout, dtype="<f4").reshape(-1, 2).copy()


def level(x, target):
    if not np.isfinite(x).all() or not len(x):
        raise ValueError("音轨缺少有效采样")
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))
    if rms < 1e-6:
        raise ValueError("音轨全程静音，请检查音源")
    return x * min(target / rms, 0.92 / max(float(abs(x).max()), 1e-6))


def track(source, n, target, repeat=False):
    # Allow one AAC padding frame, but never silently discard a spoken phrase.
    x = _decode(source, n + RATE)
    if not repeat and len(x) > n + RATE // 25:
        raise ValueError("人声比成片长，请先调整音频或增加分镜时长")
    x = level(fade(x), target)
    out = np.zeros((n, 2), np.float32)
    for start in range(0, n, len(x)):
        length = min(n - start, len(x))
        out[start : start + length] = x[:length]
        if not repeat:
            break
    return fade(out, 0.005, 0.12 if repeat else 0.02)


def piano(n):
    """An original arpeggio rendered from partials. No sampled recordings."""
    song = np.zeros((n, 2), dtype=np.float32)
    chords = [(50, 57, 64, 69), (43, 55, 62, 71), (47, 54, 62, 66), (45, 57, 62, 64)]
    length = n / RATE
    notes = max(2, round(length / 2.8))
    for i in range(notes):
        group = chords[0 if i == notes - 1 else i % len(chords)]
        anchor = max(0, length - 1.52) * i / (notes - 1)
        for j, key in enumerate(group):
            start = round((anchor + 0.04 + 0.14 * j) * RATE)
            count = min(n - start, RATE * 4)
            if count <= 0:
                continue
            t = np.arange(count) / RATE
            phase = t * (440 * 2 ** ((key - 69) / 12) * 2 * np.pi)
            tone = (
                np.sin(phase)
                + 0.95 * np.sin(phase * 1.001)
                + 0.45 * np.sin(phase * 2.0003) * np.exp(-t)
                + 0.28 * np.sin(phase * 3.001) * np.exp(-2 * t)
            )
            tone *= (1 - np.exp(-t * 115)) * np.exp(-t / 1.3)
            tone = fade(tone, 0.003, 0.35)
            song[start : start + count] += tone[:, None] * np.array((1.14 - 0.09 * j, 0.86 + 0.09 * j))
    return fade(song, 0.003, 0.56)


def mix(path, plan, voice=None, music=None, score=True):
    n = plan.frames * SAMPLES
    target = 0.013 if voice is not None else 0.044
    if music is not None:
        bed = track(music, n, target, repeat=True)
    elif score:
        bed = level(piano(n), target)
    else:
        bed = np.zeros((n, 2), dtype=np.float32)
    if voice is not None:
        bed += track(voice, n, 0.091)
    peak = float(np.max(np.abs(bed)))
    pcm(path, bed * min(1, 0.84 / max(peak, 0.001)))


def fit_line(data, sample_rate, n):
    """Fit a line to its scene. Limit time compression to preserve intelligibility."""
    x = np.asarray(data, dtype=np.float32).flatten()
    if not len(x) or not np.isfinite(x).all() or not 8000 <= sample_rate <= 192000:
        raise ValueError("语音模型返回了无效音频")
    active = np.flatnonzero(abs(x) > max(0.001, float(np.max(abs(x))) * 0.013))
    if not active.size:
        raise ValueError("语音模型返回了静音")
    x = x[max(0, active[0] - int(0.025 * sample_rate)) : active[-1] + 1 + int(0.045 * sample_rate)]
    head = min(2400, n // 15)
    allowed = n - head * 2
    speed = max(1.0, len(x) / sample_rate / (allowed / RATE) * 1.025)
    if speed > 1.5:
        raise ValueError(f"台词太长，需要 {speed:.2f} 倍速。请缩短台词或增加镜头帧数")
    run = subprocess.run(
        [
            binary("ffmpeg"),
            "-v",
            "error",
            "-f",
            "f32le",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-i",
            "pipe:0",
            "-af",
            f"atempo={speed:.6f}",
            "-ar",
            str(RATE),
            "-f",
            "f32le",
            "pipe:1",
        ],
        input=x.astype("<f4").tobytes(),
        capture_output=True,
        timeout=45,
        creationflags=WIN_HIDE,
        check=True,
    )
    voice = np.frombuffer(run.stdout, dtype="<f4").copy()
    if len(voice) > n - head:
        raise ValueError("分句配音超长，请增加该段帧数")
    y = np.zeros(n, dtype=np.float32)
    y[head : head + len(voice)] = fade(level(voice, 0.095), 0.004, 0.024)
    return y


def narrate(plan, model_path, speaker, voices, device="cpu", progress=None):
    """Opt-in Qwen3-TTS custom voices, local trusted weights only."""
    folder = Path(model_path).resolve()
    if not (folder / "config.json").is_file() or not list(folder.glob("*.safetensors")):
        raise ValueError("需要本地 Qwen3-TTS CustomVoice 模型目录和 safetensors 权重")
    try:
        import torch
        from qwen_tts import Qwen3TTSModel
    except ImportError as exc:
        raise RuntimeError("本地配音需要 qwen-tts 与 PyTorch。可改用现有音轨") from exc
    if not speaker or not all(isinstance(x, str) and x.strip() for x in [speaker, *voices.values()]):
        raise ValueError("音色名不能为空")
    model = Qwen3TTSModel.from_pretrained(
        str(folder),
        device_map=device,
        local_files_only=True,
        trust_remote_code=False,
        dtype=torch.bfloat16 if device.startswith("cuda") else torch.float32,
        attn_implementation="sdpa",
    )
    audio = np.zeros(plan.frames * SAMPLES, dtype="float32")
    with torch.inference_mode():
        for i, (s, start, end) in enumerate(plan.timing(), 1):
            try:
                data, sr = model.generate_custom_voice(
                    text=s.line.replace("\n", "，"),
                    speaker=voices.get(s.role, speaker),
                    language="Chinese",
                    non_streaming_mode=True,
                    max_new_tokens=512,
                    do_sample=False,
                    subtalker_dosample=False,
                )
                audio[start * SAMPLES : end * SAMPLES] = fit_line(data[0], sr, (end - start) * SAMPLES)
            except ValueError as exc:
                raise ValueError(f"{s.key} 配音失败。{exc}") from exc
            if progress:
                progress(i, len(plan.scenes))
    return audio
