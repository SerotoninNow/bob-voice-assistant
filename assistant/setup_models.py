"""Download every model B.O.B. needs (none are kept in git).

Run once after cloning:  uv run python -m assistant.setup_models
- Kokoro model and voices           -> voices/kokoro/ (about 350 MB, GitHub thewh1teagle/kokoro-onnx)
- Piper voice en_US-lessac-medium   -> voices/   (about 60 MB, Hugging Face rhasspy/piper-voices)
- faster-whisper small.en           -> models/   (about 470 MB, Hugging Face Systran)
- openWakeWord feature and VAD models, plus the stock hey_jarvis wake word, -> models/wakeword/
  (a few MB, GitHub releases). The hey_bobert wake word is trained locally and kept in wakewords/.
"""

from __future__ import annotations

import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KOKORO_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"


def main() -> None:
    from .stt import DEFAULT_MODEL as STT_MODEL
    from .tts import DEFAULT_VOICE, KOKORO_DIR, KOKORO_MODEL, KOKORO_VOICES, VOICES_DIR
    from .wake import WAKE_DIR

    print("Kokoro model and voices...")
    KOKORO_DIR.mkdir(parents=True, exist_ok=True)
    for name in (KOKORO_MODEL, KOKORO_VOICES):
        dest = KOKORO_DIR / name
        if not dest.exists():
            urllib.request.urlretrieve(f"{KOKORO_RELEASE}/{name}", dest)

    print(f"Piper voice {DEFAULT_VOICE} (fallback, VA_TTS=piper)...")
    subprocess.run([sys.executable, "-m", "piper_tts.download_voices",
                    "--download-dir", str(VOICES_DIR), DEFAULT_VOICE], check=True)

    print(f"faster-whisper {STT_MODEL}...")
    from faster_whisper import WhisperModel
    WhisperModel(STT_MODEL, device="cpu", compute_type="int8",
                 download_root=str(ROOT / "models"))

    print("openWakeWord feature models, VAD and stock hey_jarvis...")
    import openwakeword.utils
    openwakeword.utils.download_models(model_names=["hey_jarvis"], target_directory=str(WAKE_DIR))
    for f in WAKE_DIR.glob("*.tflite"):  # we use the ONNX versions only
        f.unlink()

    print("Done.")


if __name__ == "__main__":
    main()
