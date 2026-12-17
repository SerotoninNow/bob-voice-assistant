# B.O.B.

A personal voice assistant for the desktop. B.O.B. listens for a wake word, transcribes your request locally, asks Claude for a short spoken answer, and reads it aloud, all from a Linux PC.

| Part | What it uses |
|---|---|
| Wake word | openWakeWord with a custom-trained "hey bobert" model (`wakewords/`), ONNX backend |
| Speech detection | Silero VAD |
| Speech to text | faster-whisper `small.en`, on the CPU |
| Brain | Claude Agent SDK, signed in with a Claude plan; only B.O.B.'s own Gmail and Calendar tools, no connectors |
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

B.O.B. can also use two Google accounts (see below): school (email and calendar) and personal (calendar only):
- Calendar: "What's on my calendar tomorrow?", "Am I free Thursday afternoon?". Both calendars are listed together, each event tagged with its calendar; "what's on my school calendar" asks for one.
- Changing the calendar: "Add dentist on Friday at 3", "move it to 4", "delete that event". New events go on the personal calendar unless you name the other ("add the exam to my school calendar"; `VA_DEFAULT_CALENDAR=school` changes the default). B.O.B. reads the change back ("Add Dentist to your personal calendar, Friday 18 December, 3 to 4 pm? Say yes to confirm.") and only makes it if you answer with a plain yes. Anything else cancels it.
- Email (school account): "Any unread email?" gives senders and subjects. Ask for one message ("read the one from Sam") to hear its text. B.O.B. cannot send, delete or change email.
- Guest mode: say "guest mode" to turn email and calendar off while someone else is around, and "guest mode off" to turn them back on. Turning it on also starts a fresh conversation, so earlier emails and events can't be asked about.

After a reply, B.O.B. listens for 5 seconds for a follow-up without the wake word. Say "thanks" or "all set" then and it stops listening without a reply. `VA_FOLLOWUP=0` turns follow-ups off.

Settings are environment variables: `VA_MODEL`, `VA_TTS`, `VA_VOICE`, `VA_ROBOT`, `VA_PERSONA`, `VA_STT_MODEL`, `VA_WAKEWORD`, `VA_WAKE_THRESHOLD`, `VA_WAKE_REPLY` (said when woken, default "Yes, Serro?"; empty for a beep), `VA_VAD_THRESHOLD`, `VA_SPEECH_GATE_DB`, `VA_END_SILENCE` (seconds of quiet that end a request, default 1.2), `VA_MIC_GAIN`, `VA_FOLLOWUP` (follow-ups without the wake word, on by default; `0` turns it off), `VA_GUEST=1` (start in guest mode), `VA_HOME_PLACE` (the place for weather when you don't name one, e.g. "Flint, Michigan"), `VA_WEB=0` (turn web search off; on by default, used only for things that change, like weather, news or scores), `VA_DEFAULT_CALENDAR` (where new events go: `personal`, the default, or `school`), `VA_CONFIG_DIR` (where the Google files live, default `~/.config/bob`), and `VA_SHOW_COST=1` for wake scores (near misses included), timings and cost estimates. `VA_WAKEWORD=hey_jarvis_v0.1` switches back to the stock wake word.

## Taskbar and login

```bash
scripts/install-launcher.sh --autostart
```

This adds "B.O.B." to the application menu and starts it when you log in, in its own Konsole window (close the window or press Ctrl-C to stop it). To pin it, find B.O.B. in the menu, right-click it and choose "Pin to Task Manager". Only one copy runs at a time; launching it again while it runs just shows "Already running." `scripts/install-launcher.sh --no-autostart` stops the start at login. If the project folder moves, run the installer again.

Personal settings that shouldn't go in git (such as `VA_HOME_PLACE`) can go in `~/.config/bob/env`, one `NAME="value"` per line; the launcher loads it.

## Google (email and calendar)

B.O.B. uses two Google accounts: `school` (read-only Gmail and calendar events) and `personal` (calendar events only).

One-time setup in the Google Cloud console (console.cloud.google.com):

1. Create a project, signed in with your personal account (schools often don't allow students to create projects).
2. Enable the Gmail API and the Google Calendar API.
3. Configure the OAuth consent screen (Google Auth Platform): app name, audience External, and add both addresses, school and personal, as test users.
4. Create an OAuth client of type "Desktop app" and download its JSON.
5. Save it as `~/.config/bob/client_secret.json`:

   ```bash
   mkdir -p ~/.config/bob
   mv ~/Downloads/client_secret_*.json ~/.config/bob/client_secret.json
   chmod 600 ~/.config/bob/client_secret.json
   ```

6. Sign in twice, once per account, choosing that account in the browser window it opens:

   ```bash
   uv run python -m assistant.google_login school
   uv run python -m assistant.google_login personal
   ```

   With no account name it prints the account names.

The school sign-in asks only for read-only Gmail access and access to calendar events (not calendar settings or sharing); the personal one asks only for calendar events. Each token is saved in `~/.config/bob/` (or `VA_CONFIG_DIR`) as `google_token_school.json` and `google_token_personal.json` (mode 600), never in the repo.

A school admin may block third-party or unverified apps, or Gmail access. If so, the school sign-in fails and the personal calendar still works; B.O.B. lists the personal events and says the school account needs signing in.

While the Google project is in Testing mode, Google expires the sign-in after 7 days. Either run `google_login` again for each account each week, or try publishing the app ("In production") for your own account; Google may refuse that for Gmail access. When a sign-in lapses, B.O.B. tells you which account ("I need you to sign in to your school Google account again."), and the other account keeps working. Run `google_login` for that account again; B.O.B. picks up the new sign-in on its next Google request, with no restart needed.

## Tests

```bash
uv run pytest
```
