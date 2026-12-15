"""Compare candidate voices by ear: each one reads the same short reply.

Run:  uv run python -m assistant.voice_compare           # play all, numbered
      uv run python -m assistant.voice_compare 3 8       # replay only numbers 3 and 8
      uv run python -m assistant.voice_compare --list    # just list the voices
      uv run python -m assistant.voice_compare --no-play # only save the samples
      uv run python -m assistant.voice_compare --round 2 # round 2: US male Kokoro voices
      uv run python -m assistant.voice_compare --round 3 # round 3: noir line, robotic filter
Each sample is also saved to samples/NN_name.wav (git-ignored) to replay later.
Needs the extra voices in voices/ (see CLAUDE.md, "Which voice?").
"""

from __future__ import annotations

import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

from .effects import robot

ROOT = Path(__file__).resolve().parent.parent
VOICES = ROOT / "voices"
SAMPLES = ROOT / "samples"

TEXT = ("Sure. Tomorrow looks mild, around fifteen degrees, with a chance of rain "
        "after four. If you're heading out in the evening, I'd take a light jacket.")

# (label, engine, voice)
CANDIDATES = [
    ("Piper lessac medium (current)", "piper", "en_US-lessac-medium"),
    ("Piper lessac high", "piper", "en_US-lessac-high"),
    ("Piper ryan high", "piper", "en_US-ryan-high"),
    ("Piper cori high (British)", "piper", "en_GB-cori-high"),
    ("Piper libritts_r medium", "piper", "en_US-libritts_r-medium"),
    ("Kokoro heart (US, female)", "kokoro", "af_heart"),
    ("Kokoro bella (US, female)", "kokoro", "af_bella"),
    ("Kokoro michael (US, male)", "kokoro", "am_michael"),
    ("Kokoro fenrir (US, male)", "kokoro", "am_fenrir"),
    ("Kokoro emma (British, female)", "kokoro", "bf_emma"),
    ("Kokoro george (British, male)", "kokoro", "bm_george"),
]

# Round 2: US male Kokoro voices, with fenrir (the round 1 pick) as reference.
# Kokoro voice spec: "name", a blend "a:0.6+b:0.4", and optional "@speed".
ROUND2 = [
    ("Kokoro fenrir (reference)", "kokoro", "am_fenrir"),
    ("Kokoro adam", "kokoro", "am_adam"),
    ("Kokoro echo", "kokoro", "am_echo"),
    ("Kokoro eric", "kokoro", "am_eric"),
    ("Kokoro liam", "kokoro", "am_liam"),
    ("Kokoro onyx", "kokoro", "am_onyx"),
    ("Kokoro puck", "kokoro", "am_puck"),
    ("Kokoro santa (novelty)", "kokoro", "am_santa"),
    ("Blend fenrir 60% + michael 40%", "kokoro", "am_fenrir:0.6+am_michael:0.4"),
    ("Blend fenrir 60% + onyx 40%", "kokoro", "am_fenrir:0.6+am_onyx:0.4"),
    ("Blend fenrir 60% + puck 40%", "kokoro", "am_fenrir:0.6+am_puck:0.4"),
    ("Fenrir, 5% slower", "kokoro", "am_fenrir@0.95"),
]

# Round 3: a noir-style line (what VA_PERSONA=noir aims for), deep voices slowed a
# little, each without and with the robotic filter (4th value = filter amount).
NOIR_TEXT = ("Tomorrow? Mild, pal. Fifteen degrees, give or take. But the rain rolls in "
             "after four, like it always does in this town. Take a jacket, see.")
ROUND3 = [
    ("Fenrir 8% slower, no filter", "kokoro", "am_fenrir@0.92", 0.0),
    ("Fenrir 8% slower, light robot", "kokoro", "am_fenrir@0.92", 0.35),
    ("Fenrir 8% slower, heavier robot", "kokoro", "am_fenrir@0.92", 0.6),
    ("Onyx 8% slower, no filter", "kokoro", "am_onyx@0.92", 0.0),
    ("Onyx 8% slower, light robot", "kokoro", "am_onyx@0.92", 0.35),
    ("Fenrir+onyx blend 8% slower, no filter", "kokoro", "am_fenrir:0.6+am_onyx:0.4@0.92", 0.0),
    ("Fenrir+onyx blend 8% slower, light robot", "kokoro", "am_fenrir:0.6+am_onyx:0.4@0.92", 0.35),
]
ROUNDS = {1: CANDIDATES, 2: ROUND2, 3: ROUND3}

_kokoro = None


def synth(engine: str, voice: str, text: str = TEXT) -> tuple[np.ndarray, int]:
    """Return float32 mono audio and its sample rate."""
    global _kokoro
    if engine == "piper":
        from piper_tts import PiperVoice
        v = PiperVoice.load(VOICES / f"{voice}.onnx")
        audio = np.concatenate([c.audio_float_array for c in v.synthesize(text)])
        return audio.astype(np.float32), v.config.sample_rate
    if _kokoro is None:
        from kokoro_onnx import Kokoro
        _kokoro = Kokoro(str(VOICES / "kokoro" / "kokoro-v1.0.onnx"),
                         str(VOICES / "kokoro" / "voices-v1.0.bin"))
        _kokoro.create("Warm up.", voice="am_fenrir", lang="en-us")  # first call is slow
    from .tts import kokoro_voice
    style, speed, lang = kokoro_voice(_kokoro, voice)
    audio, sr = _kokoro.create(text, voice=style, speed=speed, lang=lang)
    return audio.astype(np.float32), sr


def to_int16(audio: np.ndarray) -> bytes:
    return (np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes()


def play(pcm: bytes, sr: int) -> None:
    subprocess.run(["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(sr), "-c", "1", "-"],
                   input=pcm, check=False)


def save(path: Path, pcm: bytes, sr: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm)


def main(argv: list[str]) -> None:
    rnd = 1
    if "--round" in argv:
        k = argv.index("--round")
        rnd = int(argv[k + 1])
        argv = argv[:k] + argv[k + 2:]
    cands = ROUNDS[rnd]
    if "--list" in argv:
        for i, (label, *_) in enumerate(cands, 1):
            print(f"{i:2}. {label}")
        return
    wanted = {int(a) for a in argv if a.isdigit()} or set(range(1, len(cands) + 1))
    SAMPLES.mkdir(exist_ok=True)
    prefix = "" if rnd == 1 else f"r{rnd}_"
    text = NOIR_TEXT if rnd == 3 else TEXT
    for i, (label, engine, voice, *rest) in enumerate(cands, 1):
        if i not in wanted:
            continue
        t0 = time.monotonic()
        audio, sr = synth(engine, voice, text)
        if rest and rest[0] > 0:
            audio = robot(audio, sr, rest[0])
        took = time.monotonic() - t0
        pcm = to_int16(audio)
        name = voice.replace(":", "").replace("+", "_").replace("@", "_speed")
        if rest and rest[0] > 0:
            name += f"_robot{rest[0]}"
        save(SAMPLES / f"{prefix}{i:02}_{name}.wav", pcm, sr)
        print(f"{i:2}. {label:<32} ({len(audio) / sr:.1f} s of speech, made in {took:.1f} s)",
              flush=True)
        if "--no-play" not in argv:
            play(pcm, sr)
            time.sleep(0.6)


if __name__ == "__main__":
    main(sys.argv[1:])
