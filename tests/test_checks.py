"""The page itself, run on the example: the status of each step, "Mark as Checked", and the buttons for the selected shot."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = Path(__file__).parent.parent / "app.py"


@pytest.fixture
def page():
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    next(b for b in at.button if b.label == "Try an Example").click().run()
    assert not at.exception and yellow(at) == []
    return at


def yellow(at):
    """The steps that say Check This. All others have to be done."""
    states = {n: s for n, (s, _) in at.session_state["status"].items()}
    assert set(states.values()) <= {"done", "check"}
    return [n for n, s in states.items() if s == "check"]


def press(at, key):
    at.button(key=key).click().run()
    assert not at.exception


def marks(at, what="mark"):
    return [b.key for b in at.button if (b.key or "").startswith(f"{what}_step") or (b.key or "").startswith(f"{what}_box")]


def change(at, **values):
    for k, v in values.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception


@pytest.mark.parametrize("values,step", [({"inches": 30.0}, 2), ({"zone": None}, 4), ({"kernel": 1}, 4), ({"n_launched": 9}, 5), ({"n_launched": 5}, 6)])
def test_a_problem_is_shown_at_the_step_that_causes_it_and_clears_when_it_is_fixed(page, values, step):
    was = {k: page.session_state[k] for k in values}
    change(page, **values)
    assert yellow(page) == [step] and marks(page)
    change(page, **was)
    assert yellow(page) == [] and not marks(page)


def test_a_marked_warning_can_be_undone_and_comes_back_if_a_related_setting_changes(page):
    speed = lambda: next(m for m in page.metric if m.label == "Average Exit Speed").delta
    assert not speed()
    change(page, inches=30.0)
    assert "May be wrong" in speed()
    while found := [k for k in marks(page) if k.startswith("mark_step2")]:
        press(page, found[0])
    assert yellow(page) == [] and "marked as checked" in speed()  # green, with a small note
    press(page, "unmark_step2_size")
    assert yellow(page) == [2]
    press(page, "mark_step2_size")
    change(page, n_launched=6)  # has nothing to do with it
    assert yellow(page) == []
    change(page, inches=29.0)
    assert yellow(page) == [2]
    change(page, inches=36.0)
    assert yellow(page) == [] and not speed() and page.session_state["marked"] == {}


def test_go_fix_this_opens_the_step_and_its_setting(page):
    change(page, inches=30.0)
    press(page, "fix_box_size")
    assert page.session_state["step"] == 2 and page.session_state["aim"]["at"] == ".st-key-inches"


def test_the_exclude_button_and_the_list_match(page):
    count = lambda: next(m for m in page.metric if m.label == "Shot Count").value
    change(page, step=6)
    assert page.button(key="previous_shot").disabled
    press(page, "next_shot")
    second = page.session_state["pick_key"]
    press(page, "exclude_shot")
    assert page.multiselect(key="excluded").value == [second] and count() == "5"
    assert page.button(key="exclude_shot").label == "Include This Shot"
    change(page, excluded=[])
    assert page.button(key="exclude_shot").label == "Exclude This Shot" and count() == "6"
