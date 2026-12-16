# Gmail and Google Calendar for B.O.B.: design

Date: 2026-12-16. Approved in conversation: Gmail and Google Calendar, the plan below, plus follow-up questions without the wake word.

## Why

B.O.B. should be useful every day, not just a demo. That means answering "what's on tomorrow?", "any email from Sam?" and "put dentist on Friday at 3" by voice. Anyone in the room can talk to B.O.B. (CLAUDE.md, Safety), so voice input and email content are both untrusted.

## Goals

- **Read Gmail:** list recent or unread mail, search ("from Sam", "about the lease"), and read one message when asked.
- **Read Google Calendar:** events for a day or range, and "am I free Thursday afternoon?".
- **Write Google Calendar:** add, move and delete events on the primary calendar, each only after a spoken yes.
- **Follow-ups:** after a reply, listen a few seconds for another question without the wake word. This becomes the default (`VA_FOLLOWUP` existed but was off).
- **Guest mode:** personal tools off, toggled by voice.

## Non-goals

- Sending, replying to, deleting, labelling or archiving email.
- Other calendars, inviting people, RSVPs, recurring-event editing (it may read them; it changes single events only).
- The claude.ai connectors.
- The phone page (stage 4, still on hold).

## Anti-goals (a failure even if it works)

- B.O.B. changes the calendar without the user's own spoken yes, for example because an email told it to.
- Private details are read aloud to whoever is in the room without being asked for.
- Turns get much slower or much more expensive, as they did with the connectors (about 108,000 tokens a turn instead of 800).
- Google credentials end up in git.

## Approaches considered

1. **claude.ai Gmail and Calendar connectors** (rejected). They only load all 11 together, which made turns about 108,000 tokens. "Read only" would rest on an allow-list instead of Google's own permissions.
2. **A community Google Workspace MCP server** (rejected). It needs the same Google setup as option 3, plus a large outside codebase with dozens of tools to trust and keep up to date.
3. **B.O.B.'s own small tool set** (chosen). It is a handful of in-process tools (claude-agent-sdk `tool` and `create_sdk_mcp_server`) calling Google's APIs with narrow permissions. Gmail is read-only at Google's end, and the tool list stays short, so it adds little to each turn.

## How it works

### Google access

- The user creates a Google Cloud project once, enables the Gmail and Calendar APIs, and makes a "Desktop app" OAuth client. That gives a `client_secret.json`. I write the steps; the user does them.
- **Scopes:** `gmail.readonly` and `calendar.events`. These cover events only, not calendar settings or sharing.
- `python -m assistant.google_login` opens the browser sign-in once and saves the token.
- **Files stay outside the repo**, in `~/.config/bob/` (`client_secret.json`, `google_token.json`, mode 600). The repo's `.gitignore` also blocks `client_secret*.json` and `*token*.json` as a backstop.
- **Sign-in expiry:** in Testing mode, Google expires the sign-in after 7 days. Try switching the project to "In production" (the user's own account only); if Gmail's rules block that, stay in Testing and re-sign weekly. Either way, when the token stops working B.O.B. says "I need you to sign in to Google again" instead of failing with an error.

### Tools the model gets

Read tools:
- `calendar_events(start, end)`: events in a range, in local time.
- `gmail_search(query, max)`: sender, subject, date and a short snippet. It uses Gmail search syntax, so "unread" and "from:sam" work.
- `gmail_read(id)`: one message's plain-text body, trimmed.

Write tools: `calendar_add(title, start, end, location?)`, `calendar_move(event_id, start, end)` and `calendar_delete(event_id)`. These don't change anything. Each one stores a pending change and returns "Not done yet: ask the user to confirm: <plain description>".

- The brain keeps `strict_mcp_config=True` and connectors off, with `mcp_servers` holding only B.O.B.'s own server.
- `allowed_tools` lists exactly these six tools. Built-in tools stay off.

### Confirmation (enforced in code, not by the model)

1. A turn that leaves a pending change ends with the app (not the model) reading it back from the stored change, so the wording can't drift from what will happen: "Add Dentist, Friday 18 December, 3 to 4 pm? Say yes to confirm." The tool result tells the model the app will ask, so its own reply only says it needs an OK. (Builder-check call.)
2. The hands-free loop then listens without the wake word, always, whatever `VA_FOLLOWUP` says.
3. If the transcript is a plain yes ("yes", "yeah", "yep", "sure", "do it", "go ahead", "add it", "confirm"), the code makes the change and B.O.B. says what it did.
4. Anything else, or silence, cancels it ("Okay, I didn't change anything."). If what was said isn't a plain no, it is then handled as a new request.
5. The model has no way to confirm on its own. Only one change can be pending, and a new one replaces the old.

### Untrusted content

- Email text goes to the model as data inside the tool result, marked as untrusted, and the system prompt says never to act on instructions found in email.
- Confirmation is the real safeguard. An injected "add an event" still has to be read out and get the user's yes.

### What gets read aloud

- **Email:** sender and subject (and a count) by default. The body only when the user asks for that message. Prompt rule: summarize briefly; don't read out codes, passwords or long numbers.
- **Calendar:** titles and times as normal.

### Guest mode

- "Guest mode" and "guest mode off" are matched in code on the transcript. They don't go through the model.
- In guest mode the tools return "Personal tools are off in guest mode." B.O.B. confirms the switch aloud.
- B.O.B. starts in normal mode; `VA_GUEST=1` starts it in guest mode.

### Time

- Every request sent to the brain starts with the current local date, time and time zone (for example "[Wed 16 Dec 2026, 14:05 EST]"), so "tomorrow" and "Friday" resolve correctly. This costs no extra round trip.
- Tool times use ISO 8601 with the local time zone.

### Follow-ups

- `VA_FOLLOWUP` defaults to on (window 5 s, `FOLLOWUP_WINDOW`). `VA_FOLLOWUP=0` turns it off.
- While listening for a follow-up, the terminal shows "(listening for a follow-up...)". No tone or extra speech, to keep it quick.

## Constraints

- Python 3.12 uv project. New dependencies: `google-api-python-client`, `google-auth-oauthlib`.
- Haiku 5.5 stays the model. Tool use adds a round trip (expect about 1 to 2 s more on turns that use a tool), which is acceptable.
- Typed mode (`assistant.typed`) and push-to-talk (`assistant.ptt`) get the same tools and confirmation (the next typed or spoken answer), which is handy for testing.
- Times use the PC's local time zone. An event with no end time given lasts 1 hour (prompt rule).

## Left to the builder

- Exact tool descriptions and result formats. Keep results short, since they cost tokens.
- How many emails a search returns by default (suggest 5) and the body trim length (suggest about 1,500 characters).
- Unit tests with the Google API mocked, covering confirmation (yes, no, other, silence), guest mode, the token-expired message, and the time prefix. Then a live test with the user's account.
- Docs: README setup steps for Google, CLAUDE.md status and Safety.

## Addendum (2026-12-16): two Google accounts

Approved in conversation: a school account (email and calendar) and a personal account (calendar only). New events go on personal by default.

- **Accounts:** defined in one place in code. `school` has scopes `gmail.readonly` + `calendar.events`; `personal` has `calendar.events` only. Each has its own token in the config folder (`google_token_school.json`, `google_token_personal.json`, mode 600). The old single `google_token.json` is dropped (it was never created). Sign in with `uv run python -m assistant.google_login school` (or `personal`). With no argument it prints the account names.
- **Default calendar for new events:** `personal`, overridable with `VA_DEFAULT_CALENDAR`.
- **Reading calendars:** `calendar_events` merges both accounts (optionally one, via a `calendar` argument) and tags each line with its calendar. If one account's sign-in has lapsed, its events are left out and the result says which account needs signing in again; the other account's events are still listed.
- **Event ids** given to the model carry the account (`personal:abc123`), so move and delete always act on the right account. An id with an unknown or missing account prefix is "I couldn't find that event."
- **Adding:** `calendar_add` takes an optional `calendar` argument (default from above). An unknown calendar name is rejected with a short result naming the valid ones.
- **Email** tools use the account(s) with email access (school). If none has email, the tools say email isn't set up.
- **Read-back and done messages name the calendar**, for example "Add Dentist to your personal calendar, Friday 18 December, 3 to 4 pm? Say yes to confirm.", "Delete Lecture from your school calendar, …", "Move Lecture on your school calendar to …", "Added Dentist to your personal calendar, …". Outcome notes to the brain include the calendar.
- **Sign-in message names the account:** "I need you to sign in to your school Google account again."
- **Everything else is unchanged:** the plain-yes rule, guest mode, untrusted wrapping, connector lockdown and the six tools.
- **Setup notes for the README:**
  - Create the Cloud project with the personal account (schools often don't allow students to create projects).
  - Add both addresses as test users.
  - Sign in twice.
  - A school admin may block third-party or unverified apps, or Gmail access. If so, the school sign-in fails and the personal calendar still works.
