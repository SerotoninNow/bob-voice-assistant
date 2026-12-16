# B.O.B.

A personal voice assistant for the desktop. B.O.B. listens for a wake word, transcribes your request locally, asks Claude for a short spoken answer, and reads it aloud, all from a Linux PC.

| Part | What it uses |
|---|---|
| Wake word | openWakeWord with a custom-trained "hey bobert" model (`wakewords/`), ONNX backend |
| Speech detection | Silero VAD |
| Speech to text | faster-whisper `small.en`, on the CPU |
| Brain | Claude Agent SDK, signed in with a Claude plan, no tools or connectors |
| Text to speech | Kokoro (a fenrir and onyx blend) with a light robotic filter; Piper as a fallback |

Built and tested on CachyOS with PipeWire. Design notes, decisions and open questions are in [CLAUDE.md](CLAUDE.md).

## Setup

Needs `uv`, `arecord` and `aplay` (alsa-utils), and a Claude login.

```bash
uv sync
uv run python -m assistant.setup_models
```

The Agent SDK bundles its own Claude CLI. Sign it in once by starting it and typing `/login`:

```bash
.venv/lib/python3.12/site-packages/claude_agent_sdk/_bundled/claude
```

Don't set `ANTHROPIC_API_KEY`: with it, usage is billed per token instead of drawing on the plan.

## Run

```bash
uv run python -m assistant.handsfree   # say "hey bobert" (BOB-ert), then your request
uv run python -m assistant.ptt         # push-to-talk: Enter to talk, Enter to stop
uv run python -m assistant.typed       # type, hear the reply
uv run python -m assistant.miccheck    # live mic level and speech detection
uv run python -m assistant.voice_compare --round 2   # compare candidate voices
```

Settings are environment variables: `VA_MODEL`, `VA_TTS`, `VA_VOICE`, `VA_ROBOT`, `VA_PERSONA`, `VA_STT_MODEL`, `VA_WAKEWORD`, `VA_WAKE_THRESHOLD`, `VA_WAKE_REPLY` (said when woken, default "Yes, Serro?"; empty for a beep), `VA_VAD_THRESHOLD`, `VA_SPEECH_GATE_DB`, `VA_END_SILENCE` (seconds of quiet that end a request, default 1.2), `VA_MIC_GAIN`, `VA_FOLLOWUP=1`, and `VA_SHOW_COST=1` for wake scores (near misses included), timings and cost estimates. `VA_WAKEWORD=hey_jarvis_v0.1` switches back to the stock wake word.
