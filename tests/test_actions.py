from datetime import date, datetime

import pytest

from assistant.actions import (Pending, confirm_question, done_message, done_note, execute, is_no, is_yes,
                               say_time, sign_in_message)
from assistant.google_api import Event, NotFound
from assistant.google_auth import SignInNeeded


def dentist(**kw):
    # calendar="" gives the wording without a calendar (the shared phrasing tests).
    base = dict(kind="add", title="Dentist", start=datetime(2026, 12, 18, 15), end=datetime(2026, 12, 18, 16),
                event_id=None, location="", calendar="")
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
        return Event("new1", a[0], a[1], a[2], False)

    def move(self, *a):
        self._do("move", *a)

    def delete(self, *a):
        self._do("delete", *a)


def test_execute_add_calls_google_and_reports():
    g = FakeGoogle()
    p = dentist(location="Main St", calendar="personal")
    assert execute(p, {"personal": g}) == (
        "Added Dentist to your personal calendar, Friday 18 December, 3 to 4 pm.", True)
    assert g.calls == [("add", "Dentist", p.start, p.end, "Main St")]
    assert p.event_id == "new1"  # so the brain can be told the new event's id


def test_execute_move_and_delete():
    g = FakeGoogle()
    p = dentist(kind="move", event_id="e1", calendar="personal")
    assert execute(p, {"personal": g})[0].startswith("Moved")
    assert execute(dentist(kind="delete", event_id="e1", calendar="personal"),
                   {"personal": g})[0].startswith("Deleted")
    assert g.calls[0] == ("move", "e1", p.start, p.end)
    assert g.calls[1] == ("delete", "e1")


def test_execute_not_found_is_spoken():
    assert execute(dentist(kind="delete", event_id="x", calendar="personal"),
                   {"personal": FakeGoogle(NotFound())}) == (
        "I couldn't find that event.", False)


def test_execute_sign_in_needed_is_spoken():
    assert execute(dentist(calendar="personal"), {"personal": FakeGoogle(SignInNeeded())}) == (
        "I need you to sign in to your personal Google account again.", False)


# Two accounts: every read-back, done message and outcome note names the calendar.

def test_read_back_names_the_calendar():
    assert confirm_question(dentist(calendar="personal")) == (
        "Add Dentist to your personal calendar, Friday 18 December, 3 to 4 pm? Say yes to confirm.")
    assert confirm_question(dentist(kind="delete", title="Lecture", event_id="e", calendar="school")) == (
        "Delete Lecture from your school calendar, Friday 18 December, 3 to 4 pm? Say yes to confirm.")
    assert confirm_question(dentist(kind="move", title="Lecture", event_id="e", calendar="school")) == (
        "Move Lecture on your school calendar to Friday 18 December, 3 to 4 pm? Say yes to confirm.")


def test_done_messages_name_the_calendar():
    assert done_message(dentist(calendar="personal")) == (
        "Added Dentist to your personal calendar, Friday 18 December, 3 to 4 pm.")
    assert done_message(dentist(kind="delete", title="Lecture", event_id="e", calendar="school")) == (
        "Deleted Lecture from your school calendar, Friday 18 December, 3 to 4 pm.")
    assert done_message(dentist(kind="move", title="Lecture", event_id="e", calendar="school")) == (
        "Moved Lecture on your school calendar to Friday 18 December, 3 to 4 pm.")


def test_done_note_names_the_calendar_and_gives_the_prefixed_id():
    assert done_note(dentist(event_id="new1", calendar="personal")) == (
        "[The app added Dentist to your personal calendar, Friday 18 December, 3 to 4 pm "
        "(event id personal:new1).]")
    assert done_note(dentist(kind="delete", title="Lecture", event_id="e7", calendar="school")) == (
        "[The app deleted Lecture from your school calendar, Friday 18 December, 3 to 4 pm "
        "(event id school:e7).]")


def test_execute_uses_the_pendings_account():
    school, personal = FakeGoogle(), FakeGoogle()
    accounts = {"school": school, "personal": personal}
    msg, ok = execute(dentist(kind="delete", title="Lecture", event_id="e7", calendar="school"), accounts)
    assert ok and msg == "Deleted Lecture from your school calendar, Friday 18 December, 3 to 4 pm."
    assert school.calls == [("delete", "e7")] and personal.calls == []
    execute(dentist(calendar="personal"), accounts)
    assert personal.calls[0][0] == "add" and len(school.calls) == 1


def test_execute_with_an_account_that_is_not_there_changes_nothing():
    g = FakeGoogle()
    assert execute(dentist(kind="delete", event_id="e7", calendar="work"), {"personal": g}) == (
        "I couldn't find that event.", False)
    assert g.calls == []


def test_execute_sign_in_message_names_the_account():
    p = dentist(kind="move", event_id="e", calendar="school")
    assert execute(p, {"school": FakeGoogle(SignInNeeded(account="school"))}) == (
        "I need you to sign in to your school Google account again.", False)


def test_sign_in_message():
    assert sign_in_message("school") == "I need you to sign in to your school Google account again."
    assert sign_in_message("personal") == "I need you to sign in to your personal Google account again."
    assert sign_in_message(None) == "I need you to sign in to Google again."


def test_read_back_speaks_end_day_when_it_differs():
    p = dentist(title="Party", start=datetime(2026, 12, 18, 15), end=datetime(2026, 12, 19, 16))
    assert confirm_question(p) == (
        "Add Party, Friday 18 December 3 pm to Saturday 19 December 4 pm? Say yes to confirm.")
    assert done_message(dentist(kind="move", title="Party", start=p.start, end=p.end, event_id="e")) == (
        "Moved Party to Friday 18 December 3 pm to Saturday 19 December 4 pm.")


def test_multi_day_all_day_end_is_exclusive():
    # Google's all-day end date is the day after the last day.
    p = dentist(kind="delete", title="Trip", start=date(2026, 12, 21), end=date(2026, 12, 28), event_id="e")
    assert confirm_question(p) == (
        "Delete Trip, Monday 21 December to Sunday 27 December, all day? Say yes to confirm.")


def test_read_back_caps_long_titles():
    p = dentist(title="Meeting " + "x" * 200)
    q = confirm_question(p)
    assert len(q) < 80 + 60 and "x" * 200 not in q and q.startswith("Add Meeting xxx")


@pytest.mark.parametrize("text", ["Yeah, go ahead.", "Yes, do it.", "Hey Bobert, yes.", "Bob, yes please",
                                  "B.O.B., yeah.", "hey, yes", "yes yes"])
def test_is_yes_two_words_and_name(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", ["yes but make it 4", "yes yes yes no", "hey bobert", "bob",
                                  "Bobert, yes, but at 4", "hey bobert add lunch"])
def test_is_yes_still_strict(text):
    assert not is_yes(text)
