"""The one green, yellow and red of the app, for the light and the dark theme. Everything takes them from here: the page, its
tags, messages and buttons, the charts, the drawings on video pictures, and the PDF.

Green: Done, Good, Looks Good. Yellow: Check This, Low Confidence, Needs Review, every warning, and the ball itself.
Red: Excluded, errors, and "Wrong". Streamlit draws its own message boxes and reads its colors from .streamlit/config.toml. It
cannot read them from here, so a test checks that both are the same.

Each color has a light background ("back"), its border ("line"), and the shade for text and icons ("text"). "solid" is the
yellow of buttons, circles and dots. In the dark theme, it is the yellow of everything.
"""
LIGHT = {"green": {"back": "#E6F6E9", "line": "#A9D9B4", "text": "#1E7A3C"},
         "yellow": {"back": "#FDF1CF", "line": "#E3C162", "text": "#4A3700", "solid": "#E9B63D"},
         "red": {"back": "#FDE8E6", "line": "#F0B0AA", "text": "#B3261E"}}
DARK = {"green": {"back": "#0E2F24", "line": "#2F6B54", "text": "#7ED5B0"},
        "yellow": {"back": "#3D320F", "line": "#F2B400", "text": "#F2B400", "solid": "#F2B400"},
        "red": {"back": "#412023", "line": "#7F4046", "text": "#F2919A"}}
PAIRS = {f"{name}-{part}": (color, DARK[name][part]) for name, parts in LIGHT.items() for part, color in parts.items()}
# On video pictures, which are often dark, lines need the pale shade of each theme.
PAIRS |= {"green-mark": (LIGHT["green"]["line"], DARK["green"]["text"]), "red-mark": (LIGHT["red"]["line"], DARK["red"]["text"])}
CSS = " ".join(f"--{name}: light-dark({light}, {dark});" for name, (light, dark) in PAIRS.items())


def bgr(name, dark=False):
    """A color for OpenCV."""
    color = PAIRS[name][bool(dark)]
    return tuple(int(color[i:i + 2], 16) for i in (5, 3, 1))
