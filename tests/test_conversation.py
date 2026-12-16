import asyncio
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from assistant.actions import Pending, confirm_question, done_message
from assistant.conversation import Conversation, time_prefix, turn
from assistant.google_api import NotFound
from assistant.tools import ToolState

CANCEL = "Okay, I didn't change anything."
DENTIST = Pending("add", "Dentist", datetime(2026, 12, 18, 15), datetime(2026, 12, 18, 16))


class FakeGoogle:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def add(self, title, start, end, location=""):
        self.calls.append(("add", title, start, end))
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
    state = ToolState(google=FakeGoogle(error), guest=guest)
    brain = FakeBrain(state, propose={"add dentist": DENTIST})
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
    assert speaker.said[-1] == "Add Dentist, Friday 18 December, 3 to 4 pm? Say yes to confirm."

    assert handle(conv, "Yes.") is False
    assert state.google.calls == [("add", "Dentist", DENTIST.start, DENTIST.end)]
    assert speaker.said[-1] == done_message(DENTIST)
    assert len(brain.prompts) == 1  # the yes never reached the brain
    assert state.pending is None and not conv.awaiting


def test_yes_please_counts_as_yes():
    conv, _, _, state = setup()
    handle(conv, "add dentist")
    handle(conv, "YES please")
    assert len(state.google.calls) == 1


def test_no_cancels():
    conv, brain, speaker, state = setup()
    handle(conv, "add dentist")
    assert handle(conv, "no") is False
    assert speaker.said[-1] == CANCEL
    assert state.pending is None and state.google.calls == []
    assert len(brain.prompts) == 1


def test_silence_cancels():
    conv, _, speaker, state = setup()
    handle(conv, "add dentist")
    asyncio.run(conv.no_answer())
    assert speaker.said[-1] == CANCEL
    assert state.pending is None and state.google.calls == []


def test_other_answer_cancels_then_becomes_new_request():
    conv, brain, speaker, state = setup()
    handle(conv, "add dentist friday at 3")
    n = len(speaker.said)
    assert handle(conv, "yes but make it 4") is False
    assert speaker.said[n] == CANCEL
    assert state.google.calls == []
    assert len(brain.prompts) == 2 and brain.prompts[1].endswith("] yes but make it 4")
    assert state.pending is None


def test_other_answer_can_propose_a_new_change():
    conv, brain, speaker, state = setup()
    handle(conv, "add dentist friday at 3")
    assert handle(conv, "actually add dentist at 4") is True
    assert CANCEL in speaker.said
    assert speaker.said[-1] == confirm_question(DENTIST)
    assert state.google.calls == []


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
    state = ToolState(google=FakeGoogle())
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
    state = ToolState(google=FakeGoogle())
    brain = FailingBrain(state)
    speaker = FakeSpeaker()
    conv = Conversation(brain, speaker, state)
    assert handle(conv, "add dentist") is False
    assert state.pending is None and not conv.awaiting
    assert speaker.said[-1] == "Sorry, something went wrong. I didn't change anything."
    assert confirm_question(DENTIST) not in speaker.said
    brain.ask = FakeBrain(state).ask  # next turn works and proposes nothing
    handle(conv, "yes")
    assert state.google.calls == []
