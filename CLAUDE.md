# B.O.B. (voice assistant)

The assistant is named B.O.B. (spoken as the letters; renamed from Hudson on 2026-12-15). Nicknames Bob and Bobert. Code lives in the private GitHub repo `bob-voice-assistant` (renamed from `hudson-voice-assistant`). `.venv/`, `models/`, `voices/` and anything holding keys stay out of git; see README for re-downloading models.

A voice-activated assistant that runs on my PC (CachyOS, Arch-based), uses Claude as the brain, and is also reachable from my phone. It's for my own everyday use, and something cool to show a friend.

## Status

Stages 0 to 2 are done (2026-12-15; stage 2 confirmed with a real voice). Stage 3 is done too: confirmed with a real voice after request detection was switched from loudness to Silero VAD plus a small loudness gate, and the mic's input volume was raised to 80%. Personal tools (Gmail read, Google Calendar read and write with spoken confirmation, guest mode, follow-ups on by default) were built on 2026-12-16 (merged to main the same day), then extended the same day to two Google accounts, school (email and calendar) and personal (calendar only, where new events go by default); both accounts signed in and tested live (typed and hands-free) on 2026-12-16. Stage 4 (phone) is on hold: see below. The rest of the stack below is still a proposal. Check that each piece is still maintained and installs on CachyOS before committing to it.

Run:
- Stage 3, hands-free: `uv run python -m assistant.handsfree` (say "hey bobert", then the request; after a reply it listens 5 s for a follow-up without the wake word, on by default, `VA_FOLLOWUP=0` turns it off; saying "thanks" or "all set" then ends it with no reply).
- Stage 2, push-to-talk: `uv run python -m assistant.ptt` (Enter to talk, Enter to stop, or type).
- Stage 1, typed: `uv run python -m assistant.typed`.
- From the taskbar or at login: `scripts/install-launcher.sh --autostart` adds a menu entry and a KDE autostart entry for `scripts/bob.sh` (hands-free in a Konsole window, one copy at a time via a lock in `$XDG_RUNTIME_DIR`).
- Mic check: `uv run python -m assistant.miccheck` shows the live input level and whether the voice detector hears speech.
- `VA_SHOW_COST=1` shows wake score (and near misses at 0.1 or above that did not trigger), timing, room and speech level, and cost per turn.

**Stage 0 result, corrected in stage 1:** claude.ai connectors do load in SDK sessions, but in the background: the first turn has none, and from the second turn on the session had 11 MCP servers and 117 tools, which matches the 11 claude.ai connectors in `claude mcp list` (Gmail, Calendar, Drive and the rest). `stage0_connector_test.py` runs only one turn, so it missed them. `allowed_tools=[]` and `tools=[]` do not keep them out. So:
- The brain keeps every connector out with `strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=0` and only the `bob` server in `mcp_servers`. Keep that. `allowed_tools` lists exactly its seven tools (plus `WebSearch`); the three calendar write tools only store a pending change, which the app reads back and makes after the user's plain yes.
- Using the claude.ai connectors themselves would mean letting all 11 in and trusting `allowed_tools` to filter them. Configuring only the needed servers directly is safer.

## Proposed stack

| Part | Candidate |
|---|---|
| Wake word | openWakeWord 0.6.0 (lightly maintained: last release Feb 2024, last commit Dec 2025), ONNX backend. Its Linux package demands `tflite-runtime`, which has no Python 3.12 build, so `pyproject.toml` pins Python 3.12 and overrides that dependency away. Wake word "hey bobert": a model trained on this PC, kept in git as `wakewords/hey_bobert.onnx` (it can't be downloaded; a file there wins over `models/wakeword/`). Stock `hey_jarvis_v0.1` is still downloaded as a fallback (`VA_WAKEWORD`, threshold `VA_WAKE_THRESHOLD=0.5`). Request detection: a frame is speech when Silero VAD (the copy shipped with openWakeWord, `assistant/vad.py`) scores at least 0.3 (`VA_VAD_THRESHOLD`) and it is 3 dB above the room level (`VA_SPEECH_GATE_DB`, room = 20th percentile of the last 4 s); the request ends after 1.2 s without speech (`VA_END_SILENCE`; keep it at 1.2, see Response time). Loudness alone failed in practice. When woken, B.O.B. says "Yes, Serro?" (synthesized once at startup; `VA_WAKE_REPLY`, empty for the old beep). The user's name Sero is said seh-row; Kokoro needs the spelling "Serro" (plain "Sero" comes out seer-oh). Optional software boost `VA_MIC_GAIN`. Built: `assistant/wake.py`, `assistant/handsfree.py`, `MicStream` in `assistant/mic.py` |
| Speech to text | faster-whisper 1.2.1 on the CPU, `small.en` int8 in `models/` (`VA_STT_MODEL=base.en` for speed). About 1.3 s for a 4 s command on the i5-10400F. whisper.cpp with Vulkan if that is too slow. Built: `assistant/stt.py` |
| Microphone | `arecord`, 16 kHz mono from the default source; push-to-talk in the terminal. Built: `assistant/mic.py`, `assistant/ptt.py` |
| Response time | Measured 2026-12-16, from the end of speech to the first audio: before, 1.2 s pause + 1.1 to 1.4 s transcription + 0.55 to 0.86 s Claude + 0.5 to 1.9 s Kokoro for the first sentence, about 3.5 to 5 s. Two changes: transcription starts 0.4 s into each pause (`EARLY_STT`) and is used if the pause goes on to end the request (thrown away if you keep talking), and the first piece of a reply may end at a comma, semicolon, colon or dash (not a comma before a digit). A simulated turn went from about 5.6 to 3.7 s. Live test, 3 turns: text ready 1.5 to 1.7 s, first audio 3.3 to 4.4 s, with Claude taking 1.1 to 1.6 s (slower that day than the 0.55 to 0.86 s seen before; server-side). A 0.9 s pause was tried and reverted: it cut off "How large?" and saved nothing, because the early transcription still finishes about 1.6 s after you stop (0.4 s + 1.2 s). Only faster transcription would make a shorter pause worth it. "Yes, Serro?" approved by ear. Not done yet: `base.en` (faster, less accurate), whisper.cpp on the GPU. More CPU threads for faster-whisper didn't help (4, 6, 12 tested). `VA_SHOW_COST=1` prints "text ready" and "started talking" times. |
| Brain | Claude Agent SDK (Python), which bundles its own CLI. Built: `assistant/brain.py`, Haiku 5.5 by default (`VA_MODEL`), short spoken-style system prompt, thinking off. Built-in tools: only `WebSearch` (added 2026-12-16, `VA_WEB=0` turns it off; design `docs/superpowers/specs/2026-12-16-web-search-design.md`), never WebFetch, shell or files. The prompt limits it to things that change or Claude doesn't know, one standard-mode search per question. Live check: a search answer takes about 10 to 13 s (general knowledge 1.5 s, no search); links and bare web addresses are stripped before speech (`assistant/sentences.py`). Plus B.O.B.'s seven own tools from the `bob` server (see Personal tools and Weather); none at all without a ToolState |
| Text to speech | Kokoro (`kokoro-onnx` 0.6.1, MIT, onnxruntime; model files in `voices/kokoro/` from its GitHub release model-files-v1.1). Voice chosen 2026-12-15 by ear over three rounds (`assistant/voice_compare.py`): blend `am_fenrir:0.6+am_onyx:0.4` at 1.38 speed (`VA_VOICE`; chosen at 0.92, raised 1.5x on 2026-12-16 at the user's request), with the robotic filter at 0.45 (`assistant/effects.py`, `VA_ROBOT`, 0 = off). A sentence takes about 0.3 to 1.5 s to synthesize on the CPU. Piper (`en_US-lessac-medium`) remains as a fallback: `VA_TTS=piper`. Played with `aplay`. Built: `assistant/tts.py` |
| Persona | Plain by default. An optional 1940s noir detective persona exists (`VA_PERSONA=noir`, `assistant/brain.py`) but was turned down. No local voice can do a real New York accent; that would need voice design or cloning (cloud, or local models that mostly need NVIDIA). |
| Personal tools | B.O.B.'s own in-process tools (claude-agent-sdk `create_sdk_mcp_server`, server `bob`, six personal tools: `calendar_events`, `calendar_add`, `calendar_move`, `calendar_delete`, `gmail_search`, `gmail_read`, plus `weather` below) calling Google through `google-api-python-client`. Two accounts, defined once in `google_auth.ACCOUNTS`: `school` (scopes `gmail.readonly` + `calendar.events`) and `personal` (`calendar.events` only). Listings merge both calendars, tag each line with its calendar and give ids with the account prefix (`personal:abc123`), so move and delete act on the right account; an unknown or missing prefix is "I couldn't find that event." New events go on `personal` unless the user names a calendar (`VA_DEFAULT_CALENDAR` overrides). Email uses the school account. Credentials in `~/.config/bob/` (`client_secret.json`, `google_token_school.json`, `google_token_personal.json`, mode 600; `VA_CONFIG_DIR` overrides); sign in with `uv run python -m assistant.google_login school` and `... personal`. Built: `assistant/google_auth.py`, `google_login.py`, `google_api.py`, `actions.py`, `tools.py`, `conversation.py`. Design: `docs/superpowers/specs/2026-12-16-gmail-calendar-design.md`; plan: `docs/superpowers/plans/2026-12-16-gmail-calendar.md` |
| Weather | `weather` tool in the `bob` server (`assistant/weather.py`, added 2026-12-16): Open-Meteo geocoding and forecast (free, no key, plain urllib, 5 s timeout), current conditions plus 7 days in °F and mph, wrapped as `<weather untrusted="true">`. With no place named it uses `VA_HOME_PLACE`, set in `~/.config/bob/env` (mode 600, loaded by `scripts/bob.sh`, not in git). Works in guest mode. The prompt sends weather questions here, never to web search. Live: 3.2 s a question against about 13 s and a stale forecast with web search. Design: `docs/superpowers/specs/2026-12-16-weather-design.md` |
| Phone access | Small push-to-talk web page served from the PC, reached over Tailscale |

## This PC

- GPU: AMD Radeon RX 9050 / 9060 XT (Navi 44). faster-whisper's GPU support is NVIDIA-only in practice, hence CPU first.
- System Python is 3.14, which is too new for some of the pieces (onnxruntime, ctranslate2, openWakeWord). The project uses Python 3.12 in a `uv` environment (`pyproject.toml`, `.python-version`).
- Audio: PipeWire, onboard analog input and output only. Use PipeWire echo cancellation or headphones so the mic doesn't hear the assistant.
- Tailscale is installed but logged out; sign-in is blocked on the current network (see stage 4). Once connected, ufw will need `sudo ufw allow in on tailscale0` for the phone page.

## Build order

Get each stage working before starting the next.

0. **Connector test.** Find out which MCP tools are available in non-interactive mode: `stage0_connector_test.py`.
1. **Typed prompt, spoken reply.** Text in, Claude answers, Piper reads it aloud.
2. **Microphone.** Push-to-talk on the PC, transcribed by faster-whisper.
3. **Wake word.** Hands-free on the PC.
4. **Phone.** Push-to-talk page over Tailscale. No always-on wake word on the phone. **On hold (2026-12-15):** Tailscale can't sign in from this PC's current network. Its control server (`controlplane.tailscale.com`) times out over IPv4 while other HTTPS sites load, IPv6 has no route, and ufw's outgoing default isn't the cause. The network looks managed (the PC gets a public address), so it probably blocks Tailscale. Retry from a network that allows it (home, or test on a phone hotspot); don't work around the block, and don't expose the page publicly instead.

## Design constraints

- Keep the wake word, speech to text, brain, text to speech and phone parts as separate modules, so any one can be swapped.
- Keep conversation context between turns, so follow-up questions work.
- Ask Claude for short, speakable answers: no markdown, tables or code read aloud.
- Keep lag low: stream the reply and speak it sentence by sentence.
- The microphone must not trigger on the assistant's own voice.

## Safety

Anyone in the room can talk to this, so treat voice input as untrusted.

- Allow only an explicit list of tools. Never use `--dangerously-skip-permissions`.
- Start with read-only tools.
- What is enforced where (personal tools):
  - Gmail is read-only because Google's own scope (`gmail.readonly`) allows nothing else, not because of a prompt. Only the school account asks for it; the personal sign-in asks for `calendar.events` alone.
  - Calendar changes happen only after the app, not the model, reads the change back from the stored pending change (naming the calendar) and hears a plain yes (`assistant/conversation.py`, `assistant/actions.py`). The write tools only store a pending change; the model cannot confirm. Anything but a plain yes cancels.
  - Email text reaches the model wrapped as `<email untrusted="true">` and escaped, event listings likewise as `<calendar untrusted="true">` (invite titles come from other people), and the system prompt says never to act on instructions in either. Read-backs cap titles at 80 characters.
  - Web: search only (`WebSearch`), no page reading, because a planted instruction in an email could otherwise send private details to any web address; search talks only to Anthropic's search service. Web results are untrusted in the prompt too.
  - Connectors stay blocked: `strict_mcp_config=True`, `ENABLE_CLAUDEAI_MCP_SERVERS=0`, only the `bob` server in `mcp_servers`, exactly seven `mcp__bob__*` tools plus `WebSearch` in `allowed_tools`, `tools=[]`, `permission_mode="dontAsk"`.
  - Guest mode ("guest mode" / "guest mode off", `VA_GUEST=1` to start in it) is matched in code on the transcript, and the tools themselves refuse ("Personal tools are off in guest mode."). Turning it on starts a fresh brain session, so earlier emails and events are no longer in the model's context.
  - Credentials live outside the repo (`~/.config/bob/`), with `.gitignore` blocking `client_secret*.json` and `*token*.json` as a backstop.
- Require confirmation before anything is sent, deleted, bought or changed.
- Personal tools (email, calendar) are meant for my own use, but don't read private details aloud by default. Add a "guest mode" with personal tools turned off for when someone else is around.
- Never expose the phone page to the public internet. Tailscale only.
- Keep keys and tokens out of git.

## Cost

Signed in with my Pro account, the SDK draws from my normal subscription limits at no extra charge (support article dated October 30, 2026: https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan). The separate SDK credit announced for June 15, 2026 was paused, and the October monthly API credits are for Max, Ultra and Team, not Pro.

- Never set `ANTHROPIC_API_KEY` for this project: the CLI may then bill per token to a Console account instead of using the plan.
- Keep any "extra usage" option in the claude.ai account settings turned off.
- The SDK's `total_cost_usd` is an estimate at API prices, not what the plan charges.
- Default SDK settings are heavy: a one-word reply in stage 0 used about 15,700 input tokens on Opus, and once the claude.ai connectors joined, a turn used about 108,000. With the stage 1 brain settings a turn uses about 800 input tokens (estimate under $0.001), and the first sentence is ready to speak about 1.5 s after sending.

## Open questions

- **Which MCP servers does the assistant need, and how does each sign in?** Google (Gmail, Calendar) is done through B.O.B.'s own tools, not the claude.ai connectors (see Proposed stack). Open: in Testing mode Google expires the sign-in after 7 days; whether publishing the app "In production" for my own account avoids that (Google may refuse it for Gmail scopes) is untried. Until then, re-run `uv run python -m assistant.google_login school` and `... personal` weekly. Also untried: whether the school's admin allows the app or Gmail access at all (if not, the personal calendar still works). Nothing else needs a server yet.
- **Which microphone and speakers will it use?** Only the onboard analog ports are present now. The mic's input volume was 27% (-34 dB), with the room at about -30 to -38 dBFS. On 2026-12-15 it was raised to 80% (-5.8 dB) with `pactl set-source-volume`. The room level rose with it, to about -16 dBFS, so the background is probably noise picked up at or before the mic (a fan, hum, or the onboard input itself) rather than too little gain. Speech quieter than that background can't be detected or transcribed reliably; a USB or headset mic would be the next step if it still struggles. Transcription tests: `beam_size` 5 and volume normalisation made no consistent difference. Push-to-talk and hands-free both mute the mic while the assistant beeps or speaks, so it can't wake itself, but you also can't interrupt it. Interrupting ("barge-in") would need echo cancellation or headphones.
- **Wake phrase: "hey bobert": done (2026-12-16), the default.** Say it BOB-ert (as in Bobby).
  - Real-voice test 2026-12-16: 6 of 6 woke, scores 0.74 to 0.98, no near misses or false wakes, so the threshold stays at 0.5.
  - Synthetic test over 7 Kokoro voices: BOB-ert scored 0.98 in all 5 American voices; BOH-burt ("Boebert") mostly didn't wake, by design; British voices didn't wake at all (all training speakers are American); 0 of 63 near misses (hey bob, bobby, robert, herbert, "Bob's burgers"…) above 0.06. Validation: about 0.27 false wakes per hour (strict count).
  - How it was trained (on this PC, 2 h 5 min overnight: 30,000 clips, 50,000 steps, GPU for clip generation and training, CPU for augmentation): openWakeWord's `train.py` with Piper `en_US-libritts_r-medium` voices, phrases spelled "hey bobbert" and "hey bob-urt" (the generator says "bobert" as BOH-burt), and 25 near-miss phrases repeated to make up 25% of the negative clips (without that, "hey bobby" and "hey robert" woke it). The RX 9060 XT needed PyTorch 2.14.1+rocm7.2 with MIOpen convolutions off (`torch.backends.cudnn.enabled = False`). The 2024-era training code needed fixes: hand-written pronunciations (the DeepPhonemizer download is dead), audio loading without torchcodec, 16 kHz resampling of generated clips, classic ONNX export, scipy below 1.17, and `--convert_to_tflite` defaulting to the truthy string "False".
  - The training folder (`/mnt/storage/ClaudeSpace/wakeword-training`, 36 GB) was deleted on 2026-12-16; retraining means rebuilding it from the notes above.
