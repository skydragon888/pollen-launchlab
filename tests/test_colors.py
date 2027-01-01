"""There is one green, one yellow and one red, and all of them come from colors.py."""
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
import colors


def test_streamlits_own_colors_are_the_same():
    theme = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))["theme"]
    for name, set_ in (("light", colors.LIGHT), ("dark", colors.DARK)):
        assert theme[name]["primaryColor"] == set_["yellow"]["solid"]
        for color in ("green", "yellow", "red"):
            assert (theme[name][f"{color}BackgroundColor"], theme[name][f"{color}TextColor"]) == (set_[color]["back"], set_[color]["text"])


def test_no_other_file_has_a_status_color_of_its_own():
    """Only grays and the warm neutral tones of the page may be written down elsewhere."""
    for path in [*ROOT.glob("*.py"), *ROOT.glob("*.js")]:
        if path.name in ("colors.py", "synth.py", "verify.py", "make_example.py"):
            continue
        for color in re.findall(r"#[0-9A-Fa-f]{6}\b", path.read_text(encoding="utf-8")):
            r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
            assert max(r, g, b) - min(r, g, b) <= 36, f"{path.name}: {color}"


def test_text_is_easy_to_read():
    def light(color):
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    for set_ in (colors.LIGHT, colors.DARK):
        for c in set_.values():
            a, b = sorted((light(c["back"]), light(c["text"])))
            assert (b + 0.05) / (a + 0.05) >= 4.5
