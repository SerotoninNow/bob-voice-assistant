from datetime import date, datetime

import pytest

from assistant.actions import Pending, confirm_question, done_message, execute, is_no, is_yes, say_time
from assistant.google_api import NotFound
from assistant.google_auth import SignInNeeded


def dentist(**kw):
    base = dict(kind="add", title="Dentist", start=datetime(2026, 12, 18, 15), end=datetime(2026, 12, 18, 16),
                event_id=None, location="")
    base.update(kw)
    return Pending(**base)


def test_confirm_question_add():
    assert confirm_question(dentist()) == "Add Dentist, Friday 18 December, 3 to 4 pm? Say yes to confirm."


def test_confirm_question_all_day_and_minutes():
    p = dentist(title="Holiday", start=date(2026, 12, 18), end=date(2026, 12, 19))
    assert confirm_question(p) == "Add Holiday, Friday 18 December, all day? Say yes to confirm."
    p = dentist(start=datetime(2026, 12, 18, 15, 30), end=datetime(2026, 12, 18, 16))
    assert "3:30 to 4 pm" in confirm_question(p)


def test_confirm_question_move_and_delete():
    assert confirm_question(dentist(kind="move", event_id="e1")) == (
        "Move Dentist to Friday 18 December, 3 to 4 pm? Say yes to confirm.")
    assert confirm_question(dentist(kind="delete", event_id="e1")) == (
        "Delete Dentist, Friday 18 December, 3 to 4 pm? Say yes to confirm.")


def test_done_messages():
    assert done_message(dentist()) == "Added Dentist, Friday 18 December, 3 to 4 pm."
    assert done_message(dentist(kind="move", event_id="e")) == "Moved Dentist to Friday 18 December, 3 to 4 pm."
    assert done_message(dentist(kind="delete", event_id="e")) == "Deleted Dentist, Friday 18 December, 3 to 4 pm."


def test_say_time_and_ranges():
    assert say_time(datetime(2026, 1, 1, 15)) == "3 pm"
    assert say_time(datetime(2026, 1, 1, 15, 30)) == "3:30 pm"
    assert say_time(datetime(2026, 1, 1, 12)) == "noon"
    assert say_time(datetime(2026, 1, 1, 0)) == "midnight"
    p = dentist(start=datetime(2026, 12, 18, 11), end=datetime(2026, 12, 18, 13))
    assert "11 am to 1 pm" in confirm_question(p)


@pytest.mark.parametrize("text", ["Yes.", "YES please", "yeah", "go ahead.", "Okay.", "ok", "Do it, please!"])
def test_is_yes_true(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", ["yes but make it 4", "yesterday", "no", ""])
def test_is_yes_false(text):
    assert not is_yes(text)


def test_is_no():
    assert is_no("No.") and is_no("never mind") and is_no("Don't")
    assert not is_no("now")


class FakeGoogle:
    def __init__(self, exc=None):
        self.calls = []
        self.exc = exc

    def _do(self, *a):
        self.calls.append(a)
        if self.exc:
            raise self.exc

    def add(self, *a):
        self._do("add", *a)

    def move(self, *a):
        self._do("move", *a)

    def delete(self, *a):
        self._do("delete", *a)


def test_execute_add_calls_google_and_reports():
    g = FakeGoogle()
    p = dentist(location="Main St")
    assert execute(p, g) == "Added Dentist, Friday 18 December, 3 to 4 pm."
    assert g.calls == [("add", "Dentist", p.start, p.end, "Main St")]


def test_execute_move_and_delete():
    g = FakeGoogle()
    p = dentist(kind="move", event_id="e1")
    assert execute(p, g).startswith("Moved")
    assert execute(dentist(kind="delete", event_id="e1"), g).startswith("Deleted")
    assert g.calls[0] == ("move", "e1", p.start, p.end)
    assert g.calls[1] == ("delete", "e1")


def test_execute_not_found_is_spoken():
    assert execute(dentist(kind="delete", event_id="x"), FakeGoogle(NotFound())) == "I couldn't find that event."


def test_execute_sign_in_needed_is_spoken():
    assert execute(dentist(), FakeGoogle(SignInNeeded())) == "I need you to sign in to Google again."
