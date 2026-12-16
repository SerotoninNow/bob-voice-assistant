import asyncio
import re
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from assistant.actions import Pending, confirm_question, done_message
from assistant.conversation import Conversation, is_dismissal, time_prefix, turn
from assistant.google_api import NotFound
from assistant.tools import ToolState

CANCEL = "Okay, I didn't change anything."
DENTIST = Pending("add", "Dentist", datetime(2026, 12, 18, 15), datetime(2026, 12, 18, 16), calendar="personal")
LECTURE = Pending("delete", "Lecture", datetime(2026, 12, 18, 9), datetime(2026, 12, 18, 10),
                  event_id="s1", calendar="school")


class FakeGoogle:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def add(self, title, start, end, location=""):
        self.calls.append(("add", title, start, end))
        if self.error:
            raise self.error
        return SimpleNamespace(id="ev9")

    def delete(self, event_id):
        self.calls.append(("delete", event_id))
        if self.error:
            raise self.error


class FakeBrain:
    """Records prompts; on a prompt containing a key of `propose`, sets state.pending."""

    def __init__(self, state, propose=None, reply="Sure."):
        self.state = state
        self.propose = propose or {}
        self.reply = reply
        self.prompts = []
        self.last_cost_usd = 0.0
        self.last_usage = None
        self.resets = 0

    async def reset(self):
        self.resets += 1

    async def ask(self, text):
        self.prompts.append(text)
        for key, pending in self.propose.items():
            if key in text:
                self.state.pending = pending
        yield self.reply


class FakeSpeaker:
    def __init__(self):
        self.said = []
        self.first_audio_at = None

    def say(self, sentence):
        self.said.append(sentence)

    def end_reply(self):
        pass

    def wait(self):
        pass


@pytest.fixture(autouse=True)
def _no_cost_line(monkeypatch):
    monkeypatch.delenv("VA_SHOW_COST", raising=False)


def setup(guest=False, error=None):
    state = ToolState(accounts={"school": FakeGoogle(), "personal": FakeGoogle(error)}, guest=guest)
    brain = FakeBrain(state, propose={"add dentist": DENTIST, "delete lecture": LECTURE})
    speaker = FakeSpeaker()
    return Conversation(brain, speaker, state), brain, speaker, state


def handle(conv, text):
    return asyncio.run(conv.handle(text))


def test_time_prefix_format():
    now = datetime(2026, 12, 16, 14, 5, tzinfo=ZoneInfo("America/New_York"))
    assert time_prefix(now) == "[Wed 16 Dec 2026, 14:05 EST] "


def test_time_prefix_single_digit_day():
    now = datetime(2026, 12, 6, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    assert time_prefix(now) == "[Sun 6 Dec 2026, 09:00 EST] "


def test_requests_get_time_prefix():
    conv, brain, _, _ = setup()
    assert handle(conv, "what's on today") is False
    assert len(brain.prompts) == 1
    assert re.fullmatch(r"\[\w{3} \d{1,2} \w{3} \d{4}, \d\d:\d\d \S+\] what's on today", brain.prompts[0])


def test_pending_is_confirmed_by_app_and_executes_on_yes():
    conv, brain, speaker, state = setup()
    assert handle(conv, "add dentist friday at 3") is True
    assert conv.awaiting
    assert speaker.said[-1] == confirm_question(DENTIST)
    assert speaker.said[-1] == (
        "Add Dentist to your personal calendar, Friday 18 December, 3 to 4 pm? Say yes to confirm.")

    assert handle(conv, "Yes.") is False
    assert state.accounts["personal"].calls == [("add", "Dentist", DENTIST.start, DENTIST.end)]
    assert speaker.said[-1] == done_message(DENTIST)
    assert len(brain.prompts) == 1  # the yes never reached the brain
    assert state.pending is None and not conv.awaiting


def test_yes_please_counts_as_yes():
    conv, _, _, state = setup()
    handle(conv, "add dentist")
    handle(conv, "YES please")
    assert len(state.accounts["personal"].calls) == 1


def test_no_cancels():
    conv, brain, speaker, state = setup()
    handle(conv, "add dentist")
    assert handle(conv, "no") is False
    assert speaker.said[-1] == CANCEL
    assert state.pending is None and state.accounts["personal"].calls == []
    assert len(brain.prompts) == 1


def test_silence_cancels():
    conv, _, speaker, state = setup()
    handle(conv, "add dentist")
    asyncio.run(conv.no_answer())
    assert speaker.said[-1] == CANCEL
    assert state.pending is None and state.accounts["personal"].calls == []


def test_other_answer_cancels_then_becomes_new_request():
    conv, brain, speaker, state = setup()
    handle(conv, "add dentist friday at 3")
    n = len(speaker.said)
    assert handle(conv, "yes but make it 4") is False
    assert speaker.said[n] == CANCEL
    assert state.accounts["personal"].calls == []
    assert len(brain.prompts) == 2 and brain.prompts[1].endswith("] yes but make it 4")
    assert state.pending is None


def test_other_answer_can_propose_a_new_change():
    conv, brain, speaker, state = setup()
    handle(conv, "add dentist friday at 3")
    assert handle(conv, "actually add dentist at 4") is True
    assert CANCEL in speaker.said
    assert speaker.said[-1] == confirm_question(DENTIST)
    assert state.accounts["personal"].calls == []


def test_execute_messages_for_not_found():
    conv, _, speaker, state = setup(error=NotFound("e1"))
    handle(conv, "add dentist")
    handle(conv, "yes")
    assert speaker.said[-1] == "I couldn't find that event."
    assert state.pending is None


def test_unexpected_execute_error_is_spoken_not_raised():
    conv, _, speaker, state = setup(error=RuntimeError("HTTP 503"))
    handle(conv, "add dentist")
    assert handle(conv, "yes") is False
    assert speaker.said[-1] == "I couldn't reach Google right now."
    assert state.pending is None


def test_guest_mode_commands_skip_the_brain():
    conv, brain, speaker, state = setup()
    assert handle(conv, "Guest mode.") is False
    assert state.guest is True
    assert speaker.said[-1] == "Guest mode on. Email and calendar are off."
    handle(conv, "guest mode off")
    assert state.guest is False
    assert speaker.said[-1] == "Guest mode off."
    for on in ["guest mode on", "B.O.B., guest mode!", "bob guest mode"]:
        handle(conv, on)
        assert state.guest is True
        handle(conv, "Exit guest mode.")
        assert state.guest is False
    assert brain.prompts == []


def test_guest_mode_words_inside_a_request_go_to_the_brain():
    conv, brain, _, state = setup()
    handle(conv, "what is guest mode")
    assert state.guest is False and len(brain.prompts) == 1


def test_cost_line_shows_input_tokens(monkeypatch, capsys):
    monkeypatch.setenv("VA_SHOW_COST", "1")
    state = ToolState(accounts={"personal": FakeGoogle()})
    brain = FakeBrain(state)
    brain.last_usage = {"input_tokens": 10, "cache_read_input_tokens": 700, "cache_creation_input_tokens": 90}
    asyncio.run(turn(brain, FakeSpeaker(), "hi"))
    assert "800 input tokens" in capsys.readouterr().out
    brain.last_usage = {"input_tokens": 5}
    asyncio.run(turn(brain, FakeSpeaker(), "hi"))
    assert "5 input tokens" in capsys.readouterr().out


def test_typed_still_exports_turn():
    from assistant import typed
    assert typed.turn is turn


def test_make_conversation_wires_state_and_guest(monkeypatch):
    import assistant.conversation as conversation

    class StubBrain:
        def __init__(self, model=None, state=None):
            self.model, self.state = model, state

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

    monkeypatch.setattr(conversation, "Brain", StubBrain)
    monkeypatch.setenv("VA_GUEST", "1")
    speaker = FakeSpeaker()

    async def go():
        async with conversation.make_conversation(speaker, brain_model="m") as conv:
            return conv

    conv = asyncio.run(go())
    assert conv.state.guest is True and conv.brain.state is conv.state
    assert list(conv.state.accounts) == ["school", "personal"]
    assert [g.account for g in conv.state.accounts.values()] == ["school", "personal"]
    assert conv.brain.model == "m" and conv.speaker is speaker
    monkeypatch.delenv("VA_GUEST")
    assert asyncio.run(go()).state.guest is False


class FailingBrain(FakeBrain):
    """Proposes a change, then the stream fails (SDK or network error)."""

    async def ask(self, text):
        self.prompts.append(text)
        self.state.pending = DENTIST
        yield "Let me"
        raise RuntimeError("stream broke")


def test_brain_error_after_proposal_clears_pending_and_is_spoken():
    state = ToolState(accounts={"personal": FakeGoogle()})
    brain = FailingBrain(state)
    speaker = FakeSpeaker()
    conv = Conversation(brain, speaker, state)
    assert handle(conv, "add dentist") is False
    assert state.pending is None and not conv.awaiting
    assert speaker.said[-1] == "Sorry, something went wrong. I didn't change anything."
    assert confirm_question(DENTIST) not in speaker.said
    brain.ask = FakeBrain(state).ask  # next turn works and proposes nothing
    handle(conv, "yes")
    assert state.accounts["personal"].calls == []


PREFIX = r"\[\w{3} \d{1,2} \w{3} \d{4}, \d\d:\d\d \S+\] "


def test_brain_learns_a_change_was_made():
    conv, brain, _, _ = setup()
    handle(conv, "add dentist friday at 3")
    handle(conv, "yes")
    handle(conv, "move it to 4")
    assert re.fullmatch(PREFIX + re.escape(
        "[The app added Dentist to your personal calendar, Friday 18 December, 3 to 4 pm "
        "(event id personal:ev9).] move it to 4"),
        brain.prompts[-1])
    handle(conv, "thanks")
    assert "[The app" not in brain.prompts[-1]  # told once only


def test_brain_learns_a_change_was_cancelled():
    conv, brain, _, _ = setup()
    handle(conv, "add dentist")
    handle(conv, "no")
    handle(conv, "what's next")
    assert re.fullmatch(PREFIX + re.escape(
        "[The user cancelled the proposed change; nothing was changed.] what's next"), brain.prompts[-1])


def test_other_answer_carries_the_cancel_note():
    conv, brain, _, _ = setup()
    handle(conv, "add dentist")
    handle(conv, "yes but make it 4")
    assert re.fullmatch(PREFIX + re.escape(
        "[The user cancelled the proposed change; nothing was changed.] yes but make it 4"), brain.prompts[-1])


def test_silence_cancel_is_noted():
    conv, brain, _, _ = setup()
    handle(conv, "add dentist")
    asyncio.run(conv.no_answer())
    handle(conv, "hello")
    assert "[The user cancelled the proposed change; nothing was changed.] hello" in brain.prompts[-1]


def test_brain_learns_a_change_failed():
    conv, brain, _, _ = setup(error=NotFound("e1"))
    handle(conv, "add dentist")
    handle(conv, "yes")
    handle(conv, "hello")
    assert "[The change failed: I couldn't find that event.] hello" in brain.prompts[-1]


def test_guest_mode_on_starts_a_fresh_brain_session():
    conv, brain, _, state = setup()
    handle(conv, "what's in my email")
    handle(conv, "guest mode")
    assert brain.resets == 1 and state.guest is True
    assert conv.state is state  # same ToolState


def test_guest_mode_on_drops_an_outcome_note():
    conv, brain, _, _ = setup()
    handle(conv, "add dentist")
    handle(conv, "yes")
    handle(conv, "guest mode")
    handle(conv, "hello")
    assert "[The app" not in brain.prompts[-1]


@pytest.mark.parametrize("text", ["Bobert, guest mode", "guest mode please", "turn on guest mode",
                                  "switch to guest mode", "enable guest mode", "Hey B.O.B., guest mode.",
                                  "Please turn on guest mode.", "bob, turn guest mode on"])
def test_guest_mode_on_phrases(text):
    conv, brain, _, state = setup()
    handle(conv, text)
    assert state.guest is True and brain.prompts == []


@pytest.mark.parametrize("text", ["turn off guest mode", "disable guest mode", "exit guest mode",
                                  "Bobert, guest mode off please", "B.O.B. turn guest mode off"])
def test_guest_mode_off_phrases(text):
    conv, brain, _, state = setup(guest=True)
    handle(conv, text)
    assert state.guest is False and brain.prompts == []


@pytest.mark.parametrize("text", ["what is guest mode", "is guest mode on", "bobert what is guest mode",
                                  "how do I turn on guest mode"])
def test_guest_mode_questions_go_to_the_brain(text):
    conv, brain, _, state = setup()
    handle(conv, text)
    assert state.guest is False and len(brain.prompts) == 1


def test_brain_learns_a_change_dropped_after_an_error():
    state = ToolState(accounts={"personal": FakeGoogle()})
    brain = FailingBrain(state)
    conv = Conversation(brain, FakeSpeaker(), state)
    handle(conv, "add dentist")
    working = FakeBrain(state)
    brain.ask = working.ask
    handle(conv, "hello")
    assert "[The proposed change was dropped after an error; nothing was changed.] hello" in working.prompts[-1]


def test_yes_changes_the_calendar_named_in_the_pending_change():
    conv, brain, speaker, state = setup()
    assert handle(conv, "delete lecture") is True
    assert speaker.said[-1] == (
        "Delete Lecture from your school calendar, Friday 18 December, 9 to 10 am? Say yes to confirm.")
    handle(conv, "yes")
    assert state.accounts["school"].calls == [("delete", "s1")]
    assert state.accounts["personal"].calls == []
    assert speaker.said[-1] == "Deleted Lecture from your school calendar, Friday 18 December, 9 to 10 am."
    handle(conv, "thanks")
    assert ("[The app deleted Lecture from your school calendar, Friday 18 December, 9 to 10 am "
            "(event id school:s1).] thanks") in brain.prompts[-1]


def test_sign_in_lapse_on_yes_names_the_account():
    from assistant.google_auth import SignInNeeded
    conv, brain, speaker, state = setup()
    state.accounts["school"].error = SignInNeeded("expired", account="school")
    handle(conv, "delete lecture")
    handle(conv, "yes")
    assert speaker.said[-1] == "I need you to sign in to your school Google account again."
    handle(conv, "hello")
    assert ("[The change failed: I need you to sign in to your school Google account again.] hello"
            in brain.prompts[-1])


@pytest.mark.parametrize("text, rest", [
    ("guest mode off, what is on my calendar", "what is on my calendar"),
    ("Guest mode off. What's on my calendar tomorrow?", "What's on my calendar tomorrow?"),
    ("bobert, turn off guest mode and what's on my calendar", "what's on my calendar"),
    ("exit guest mode then check my email", "check my email"),
])
def test_guest_mode_off_then_a_request_does_both(text, rest):
    conv, brain, speaker, state = setup(guest=True)
    handle(conv, text)
    assert state.guest is False
    assert "Guest mode off." in speaker.said
    assert len(brain.prompts) == 1 and brain.prompts[0].endswith(rest)


def test_guest_mode_on_then_a_request_turns_it_on_first():
    conv, brain, _, state = setup()
    handle(conv, "guest mode, what's the weather like")
    assert state.guest is True and brain.resets == 1
    assert len(brain.prompts) == 1 and brain.prompts[0].endswith("what's the weather like")


@pytest.mark.parametrize("text", ["guest mode is it on", "guest mode on my calendar please",
                                  "guest modes are great"])
def test_guest_command_needs_a_break_before_the_rest(text):
    conv, brain, _, state = setup()
    handle(conv, text)
    assert state.guest is False and len(brain.prompts) == 1 and brain.prompts[0].endswith(text)


class ChattyBrain(FakeBrain):
    """Says something, proposes a change (as a tool call would), then keeps talking."""

    async def ask(self, text):
        self.prompts.append(text)
        yield "Let me add that. "
        self.state.pending = DENTIST
        yield "I've proposed Dentist on your personal calendar. Please confirm when the app asks."


def test_nothing_the_model_says_after_proposing_is_spoken():
    state = ToolState(accounts={"school": FakeGoogle(), "personal": FakeGoogle()})
    speaker = FakeSpeaker()
    conv = Conversation(ChattyBrain(state), speaker, state)
    assert handle(conv, "add dentist") is True
    assert speaker.said[0] == "Let me add that."
    assert not any("proposed" in s for s in speaker.said)
    assert speaker.said[-1] == confirm_question(DENTIST)


@pytest.mark.parametrize("text", ["Thanks.", "thank you", "Thanks, Bobert!", "All set.", "I'm all set",
                                  "Okay, thanks.", "Cool, thank you very much.", "That's all, thanks.",
                                  "No, that's it.", "I'm good, thanks Bob.", "Nope, all set.",
                                  "Perfect, thanks so much.", "Never mind."])
def test_dismissals(text):
    assert is_dismissal(text)


@pytest.mark.parametrize("text", ["thanks, and what about Friday?", "is that all my events",
                                  "thanks for nothing, what's on Monday", "all set for tomorrow?",
                                  "and on Friday?", "yes", "no", ""])
def test_not_dismissals(text):
    assert not is_dismissal(text)
