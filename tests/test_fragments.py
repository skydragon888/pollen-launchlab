"""A fragment may not draw in a container made outside it."""
import ast
from pathlib import Path

TREE = ast.parse((Path(__file__).parents[1] / "app.py").read_text(encoding="utf-8"))
FUNCTIONS = {f.name: f for f in TREE.body if isinstance(f, ast.FunctionDef)}
FRAGMENTS = [f for f in FUNCTIONS.values() if any("fragment" in ast.unparse(d) for d in f.decorator_list)]


def outside_containers():
    """Names at the top level of app.py that hold a place on the page."""
    names = {"heads"}
    for node in TREE.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            if ast.unparse(node.value.func) in ("st.empty", "st.container", "card"):
                names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        for inner in ast.walk(node) if isinstance(node, ast.With) else ():
            if isinstance(inner, ast.Assign) and ast.unparse(inner.value).startswith(
                    ("st.empty", "st.container", "st.columns", "row(")) and ".file_uploader(" not in ast.unparse(inner.value):
                names |= {n.id for t in inner.targets for n in ast.walk(t) if isinstance(n, ast.Name)}
    return names


def reaches(function, seen):
    """Every function that this one uses, itself included."""
    if function.name not in seen:
        seen[function.name] = function
        for n in ast.walk(function):
            if isinstance(n, ast.Name) and n.id in FUNCTIONS:
                reaches(FUNCTIONS[n.id], seen)
    return seen


def writes_outside(function):
    own = {n.id for n in ast.walk(function) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} | {a.arg for a in function.args.args}
    used = {n.id for n in ast.walk(function) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    return bool((used - own) & outside_containers()) or "st.sidebar" in ast.unparse(function)


def test_fragments_draw_nothing_outside_themselves():
    assert {"strip", "page", "project_line", "report_line"} <= outside_containers()
    assert {f.name for f in FRAGMENTS} == {"setup_steps", "zone_picture"}
    found = {(f.name, g.name) for f in FRAGMENTS for g in reaches(f, {}).values() if writes_outside(g)}
    assert not found
