"""The distance and the vertical are separate, and no setting ever changes by itself."""
import ast
import copy
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = Path(__file__).parent.parent / "app.py"
UPRIGHT = [(900.0, 200.0), (905.0, 500.0)]


@pytest.fixture
def page():
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    assert at.session_state["inches"] is None and at.session_state["rect_w"] is None  # nothing is guessed
    next(b for b in at.button if b.label == "Try an Example").click().run()
    at.number_input(key="inches").set_value(23.5).run()
    assert not at.exception
    return at


def press(at, key):
    at.button(key=key).click().run()
    assert not at.exception


def tool(at, name):
    at.session_state["cal_tool"] = name
    at.run()


def distance(at):
    return at.session_state["inches"], list(at.session_state["points"])


def keys(at):
    return {b.key for b in at.button}


def test_vertical_changes_leave_the_distance_alone(page):
    was = distance(page)
    assert was[0] == 23.5 and len(was[1]) == 2
    tool(page, "Set Vertical")
    page.session_state["vertical"] = UPRIGHT
    page.run()
    assert "clear_vertical" in keys(page) and "clear_points" not in keys(page)
    for _ in range(3):
        press(page, "clear_vertical")
        assert page.session_state["vertical"] == [] and distance(page) == was
        press(page, "undo_vertical")
        assert page.session_state["vertical"] == UPRIGHT and distance(page) == was
        press(page, "redo_vertical")
        assert page.session_state["vertical"] == [] and distance(page) == was
        press(page, "undo_vertical")
    tool(page, "Set Distance")
    assert distance(page) == was


def test_distance_changes_leave_the_vertical_alone_and_typed_ones_can_be_undone(page):
    page.session_state["vertical"] = UPRIGHT
    page.run()
    points = distance(page)[1]
    page.number_input(key="inches").set_value(30.0).run()
    press(page, "undo_points")
    assert distance(page) == (23.5, points)
    press(page, "undo_points")
    assert distance(page) == (36.0, points)  # the example's own
    press(page, "redo_points")
    press(page, "redo_points")
    assert distance(page) == (30.0, points)
    press(page, "clear_points")
    assert distance(page) == (None, []) and page.session_state["status"][2][0] == "current"
    press(page, "undo_points")
    assert distance(page) == (30.0, points) and page.session_state["vertical"] == UPRIGHT


def test_points_without_a_typed_distance_give_no_scale(page):
    page.number_input(key="inches").set_value(None).run()
    assert page.session_state["geom"] is None and "track" not in keys(page)
    assert any("Type the real distance" in i.value for i in page.info)


def test_an_emptied_box_stays_empty(page):
    page.number_input(key="n_launched").set_value(None).run()
    assert page.session_state["n_launched"] is None


def function(name, **known):
    """A function of the page, without running the page."""
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    place = {"copy": copy, **known}
    exec(compile(ast.Module([f for f in tree.body if getattr(f, "name", "") in name], []), "app", "exec"), place)
    return place


def test_any_setting_that_streamlit_forgets_comes_back_as_it_was():
    class State(dict):
        __getattr__, __setattr__ = dict.__getitem__, dict.__setitem__

    ss = State()
    defaults = {"inches": None, "h": (20, 40), "min_travel": 12.0, "points": []}
    hold = function(("hold_settings", "keep_safe"), ss=ss, DEFAULTS=defaults, OWN=("cal_frame",), SHARED=("inches",))["hold_settings"]
    hold()
    assert ss.inches is None
    mine = {"inches": 23.5, "h": (15, 44), "min_travel": 9.0, "points": [(1, 2)]}
    ss.update(mine)
    hold()
    for k in mine:
        del ss[k]  # what Streamlit does to a box that is not on the page
    hold()
    assert {k: ss[k] for k in mine} == mine and "cal_frame" not in ss


def test_history_of_older_projects_is_split():
    place = function(("split_history",))
    old = {"Side View": [{"points": [], "vertical": []}, {"points": [1], "vertical": []}, {"points": [1, 2], "vertical": []}, {"points": [1, 2], "vertical": [5]}]}
    new = place["split_history"](old, {"points": [1, 2], "vertical": [5, 6], "corners": []})
    assert new == {"points": [{"points": []}, {"points": [1]}], "vertical": [{"vertical": []}, {"vertical": [5]}], "corners": []}
    assert place["split_history"](new, {}) == new
