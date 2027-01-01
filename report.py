"""The printed report: a letter-size PDF, always on white paper.

`build` takes plain values (see `report_data` in app.py) and returns the bytes of the PDF.
"""
from __future__ import annotations

import io
import math
import os
from xml.sax.saxutils import escape

import numpy as np
from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import CondPageBreak, Flowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import colors
import tracker as tr

INK, MUTED, LINE, QUIET = HexColor("#2A251D"), HexColor("#6B6458"), HexColor("#D8D0BF"), HexColor("#F3EFE6")
# Paper is white, so the PDF uses the light theme.
POLLEN, AMBER, BAND = (HexColor(colors.LIGHT["yellow"][k]) for k in ("solid", "text", "back"))
CURVE = HexColor("#9B9384")
MARGIN = 0.75 * inch
WIDTH = letter[0] - 2 * MARGIN

BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=9.5, leading=13, textColor=INK)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=8, leading=10.5)
NOTE = ParagraphStyle("note", parent=SMALL, textColor=MUTED)
TITLE = ParagraphStyle("title", parent=BODY, fontName="Helvetica-Bold", fontSize=20, leading=24, spaceAfter=3)
HEAD = ParagraphStyle("head", parent=BODY, fontName="Helvetica-Bold", fontSize=13, leading=17, spaceBefore=14, spaceAfter=6)
SUB = ParagraphStyle("sub", parent=BODY, fontName="Helvetica-Bold", fontSize=9.5, leading=13, spaceBefore=4)
CELL = ParagraphStyle("cell", parent=SMALL, splitLongWords=1)
RIGHT = ParagraphStyle("right", parent=CELL, alignment=TA_RIGHT)
MIDDLE = ParagraphStyle("middle", parent=CELL, alignment=TA_CENTER)
BIG = ParagraphStyle("big", parent=BODY, fontName="Helvetica-Bold", fontSize=15, leading=19, alignment=TA_CENTER)

# Only for names in scripts that the standard PDF letters do not cover, such as Chinese.
WORLD_FONTS = ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf",
               r"C:\Windows\Fonts\ARIALUNI.TTF", r"C:\Windows\Fonts\malgun.ttf", r"C:\Windows\Fonts\segoeui.ttf")


def _plain(text):
    """Whether the standard PDF letters cover the text."""
    try:
        str(text).encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def _world_font():
    if "World" not in pdfmetrics.getRegisteredFontNames():
        for path in WORLD_FONTS:
            if os.path.exists(path):
                try:
                    pdfmetrics.registerFont(TTFont("World", path))
                    break
                except (TTFError, OSError):
                    continue
        else:
            return None
    return "World"


def text(value):
    """Safe markup for a Paragraph."""
    value = str(value)
    if _plain(value):
        return escape(value)
    font = _world_font()
    if font is None:
        return escape(value.encode("cp1252", "replace").decode("cp1252"))
    known = pdfmetrics.getFont(font).face.charToGlyph
    return f'<font name="{font}">{escape("".join(c if ord(c) in known else "?" for c in value))}</font>'


# -------------------------------------------------------------------- charts
def _ticks(low, high, most=6):
    """Round numbers that cover a range."""
    step = 10 ** math.floor(math.log10(max(high - low, 1e-9) / most))
    step *= next(m for m in (1, 2, 5, 10, 20) if (high - low) / (step * m) <= most)
    first = math.ceil(low / step - 1e-9)
    return [k * step for k in range(first, math.floor(high / step + 1e-9) + 1)], max(0, -math.floor(math.log10(step) + 1e-9))


class Chart(Flowable):
    """Dots and lines on axes. A Flowable is never cut across pages."""

    def __init__(self, xtitle, ytitle, height, x, y, right=0.0, equal=False, whole_x=False):
        super().__init__()
        self.width, self.height, self.right = WIDTH, height, right
        self.xtitle, self.ytitle, self.whole_x = xtitle, ytitle, whole_x
        self.x, self.y, self.items, self.legend = x, y, [], []
        if equal:  # one foot is as long sideways as upwards
            w, h = self.width - 46 - right, height - 42
            scale = min(w / (x[1] - x[0]), h / (y[1] - y[0]))
            self.width = 46 + right + (x[1] - x[0]) * scale
            self.height = max(42 + (y[1] - y[0]) * scale, 100)
            if self.height == 100:
                mid, half = (y[0] + y[1]) / 2, 58 / scale / 2
                self.y = (mid - half, mid + half)
            self.hAlign = "CENTER"

    def band(self, low, high):
        self.items.append(("band", low, high))

    def level(self, y):
        self.items.append(("level", y))

    def dots(self, xs, ys, hollow=None):
        self.items.append(("dots", list(zip(xs, ys, hollow if hollow is not None else [False] * len(xs)))))

    def line(self, xs, ys, color, width=1.2):
        self.items.append(("line", list(zip(xs, ys)), color, width))

    def draw(self):
        c, left, bottom = self.canv, 46, 32
        w, h = self.width - left - self.right, self.height - bottom - (24 if self.legend else 10)
        px = lambda v: left + (v - self.x[0]) / (self.x[1] - self.x[0]) * w
        py = lambda v: bottom + (v - self.y[0]) / (self.y[1] - self.y[0]) * h
        for kind, *v in self.items:
            if kind == "band":
                c.setFillColor(BAND)
                a, b = (py(min(max(k, self.y[0]), self.y[1])) for k in v)
                c.rect(left, a, w, b - a, stroke=0, fill=1)
        c.setFont("Helvetica", 7.5)
        c.setLineWidth(0.5)
        ticks, digits = _ticks(*self.y, most=max(3, int(h // 24)))
        for t in ticks:
            c.setStrokeColor(LINE)
            c.line(left, py(t), left + w, py(t))
            c.setFillColor(MUTED)
            c.drawRightString(left - 5, py(t) - 2.6, f"{t + 0.0:.{digits}f}")
        ticks, digits = _ticks(*self.x, most=max(2, int(w // 32)))
        if self.whole_x:
            first, last = min(self.whole_x), max(self.whole_x)  # every shot if there is room, or else evenly spaced ones
            least = pdfmetrics.stringWidth(str(last), "Helvetica", 7.5) + 7
            step = next(s for s in (1, 2, 5, 10, 20, 50, 100, 200, 500, 10 ** 6) if px(s) - px(0) >= least)
            ticks, digits = [k for k in range(first, last + 1) if k % step == 0], 0
        for t in ticks:
            c.setStrokeColor(LINE)
            c.line(px(t), bottom, px(t), bottom - 3)
            c.setFillColor(MUTED)
            c.drawCentredString(px(t), bottom - 12, f"{t + 0.0:.{digits}f}")
        c.setStrokeColor(MUTED)
        c.line(left, bottom, left + w, bottom)
        c.setFillColor(INK)
        c.setFont("Helvetica", 8)
        c.drawCentredString(left + w / 2, 5, self.xtitle)
        c.saveState()
        c.translate(9, bottom + h / 2)
        c.rotate(90)
        c.drawCentredString(0, 0, self.ytitle)
        c.restoreState()
        c.saveState()
        clip = c.beginPath()
        clip.rect(left - 5, bottom - 5, w + 10, h + 10)
        c.clipPath(clip, stroke=0)
        for kind, *v in self.items:
            if kind == "line":
                c.setStrokeColor(v[1])
                c.setLineWidth(v[2])
                path = c.beginPath()
                for i, (x, y) in enumerate(v[0]):
                    (path.lineTo if i else path.moveTo)(px(x), py(y))
                c.drawPath(path)
            elif kind == "level":
                c.setStrokeColor(MUTED)
                c.setLineWidth(0.9)
                c.setDash(4, 3)
                c.line(left, py(v[0]), left + w, py(v[0]))
                c.setDash()
            elif kind == "dots":
                c.setLineWidth(1.2)
                c.setStrokeColor(AMBER)
                size = 3.4 if len(v[0]) <= 40 else 2.2
                for x, y, hollow in v[0]:
                    c.setFillColor(white if hollow else POLLEN)
                    c.circle(px(x), py(y), size, fill=1)
        c.restoreState()
        x, y = left, self.height - 9
        for kind, words in self.legend:
            c.setLineWidth(1.2)
            if kind == "band":
                c.setFillColor(BAND)
                c.setStrokeColor(LINE)
                c.setLineWidth(0.5)
                c.rect(x, y - 1.5, 16, 8, fill=1)
            elif kind == "level":
                c.setStrokeColor(MUTED)
                c.setDash(4, 3)
                c.line(x, y + 2.5, x + 16, y + 2.5)
                c.setDash()
            else:
                c.setStrokeColor(AMBER)
                c.setFillColor(white if kind == "hollow" else POLLEN)
                c.circle(x + 12, y + 2.5, 3, fill=1)
            c.setFillColor(INK)
            c.setFont("Helvetica", 8)
            c.drawString(x + 20, y, words)
            x += 20 + pdfmetrics.stringWidth(words, "Helvetica", 8) + 14


def _range(values, least):
    low, high = float(np.min(values)), float(np.max(values))
    pad = max((high - low) * 0.12, (least - (high - low)) / 2)
    return low - pad, high + pad


def shot_chart(numbers, values, low, unit, name, axis, height):
    values = np.asarray(values, float)
    mean, sd = values.mean(), values.std(ddof=1) if len(values) > 1 else 0.0
    chart = Chart("Shot Number", f"{name} ({axis})", height, (min(numbers) - 0.6, max(numbers) + 0.6),
                  _range([*values, mean - sd, mean + sd], 4), whole_x=numbers)
    if sd:
        chart.band(mean - sd, mean + sd)
    chart.level(mean)
    chart.legend = ([("dot", "Shot")] * (not all(low)) + [("hollow", "Low Confidence")] * any(low)
                    + [("level", f"Average: {mean:.1f}{unit}")] + [("band", "± 1 Standard Deviation")] * bool(sd))
    chart.dots(numbers, values, low)
    return chart


# --------------------------------------------------------------------- pieces
def facts(rows):
    """Two columns of name and value pairs."""
    cells = [[Paragraph(text(a), NOTE), Paragraph(text(b), CELL)] for a, b in rows]
    half = (len(cells) + 1) // 2
    blank = [Paragraph("", CELL)] * 2
    body = [cells[i] + (cells[half + i] if half + i < len(cells) else blank) for i in range(half)]
    t = Table(body, colWidths=[1.35 * inch, WIDTH / 2 - 1.35 * inch] * 2)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def tiles(items):
    t = Table([[Paragraph("<br/>".join(text(p) if i == 0 else f'<font size="10.5">{text(p)}</font>' for i, p in enumerate(v.split("\n"))), BIG)
                for _, v in items], [Paragraph(text(k), ParagraphStyle("t", parent=NOTE, alignment=TA_CENTER))
                                                            for k, _ in items]], colWidths=[WIDTH / len(items)] * len(items))
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), QUIET), ("INNERGRID", (0, 0), (-1, -1), 0, QUIET),
                           ("LINEAFTER", (0, 0), (-2, -1), 3, white), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("TOPPADDING", (0, 0), (-1, 0), 9), ("BOTTOMPADDING", (0, 1), (-1, 1), 9),
                           ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
    return t


FLAGGED = ("Low Confidence", "Needs Review")


def shot_table(shots):
    head = ["Shot", "Confidence", "In Average", "Launch Angle", "Exit Speed", "Points", "Fit Error (in)", "First Frame", "Notes"]
    widths = [0.42, 1.02, 0.62, 0.88, 1.02, 0.5, 0.58, 0.52]
    bold = ParagraphStyle("th", parent=CELL, fontName="Helvetica-Bold", fontSize=7.5, leading=9)
    side = [MIDDLE, CELL, MIDDLE, RIGHT, RIGHT, RIGHT, RIGHT, RIGHT, CELL]
    rows = [[Paragraph(h, ParagraphStyle("th2", parent=bold, alignment=s.alignment)) for h, s in zip(head, side)]]
    for s in shots:
        values = [s["shot"], s["label"], s["included"], "–" if s["angle"] is None else tr.angle_text(s["angle"], s["angle_err"]),
                  "–" if s["speed"] is None else tr.speed_text(s["speed"], s["speed_err"]), s["points"],
                  "–" if s["error"] is None else f"{s['error']:.2f}", s["frame"], s["notes"]]
        rows.append([Paragraph(f"<b>{text(v)}</b>" if k == 1 and v in FLAGGED else text(v), st)
                     for k, (v, st) in enumerate(zip(values, side))])
    widths = [w * inch for w in widths]
    t = Table(rows, colWidths=widths + [WIDTH - sum(widths)], repeatRows=1, splitByRow=1, splitInRow=0)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), QUIET), ("LINEBELOW", (0, 0), (-1, 0), 0.8, MUTED),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        *[("BACKGROUND", (0, i), (-1, i), BAND) for i, s in enumerate(shots, 1) if s["label"] in FLAGGED]]))
    return t




# --------------------------------------------------------------------- report
def _launch(d):
    some = d["n_used"] > 0
    show = lambda v, unit, ok: f"{v:.1f}{unit}" if ok else "–"
    def spread(average, sd, unit):
        amount, percent = tr.spread_text(sd, average, d["n_used"], unit)
        return "Not Available" if d["n_used"] < 2 else f"{amount}\n({percent})"

    out = [Paragraph("Results", HEAD), tiles([
        ("Average Launch Angle", show(d["angle"][0], "°", some)), ("Angle Std. Deviation", spread(*d["angle"], "°")),
        ("Average Exit Speed", show(d["speed"][0], " ft/s", some)), ("Speed Std. Deviation", spread(*d["speed"], " ft/s")),
        ("Shot Count", str(d["count"]))]), Spacer(1, 5),
        Paragraph(text(f"Averages use {d['n_used']} shot{'' if d['n_used'] == 1 else 's'}. {d['rule']} Percents show how much the shots vary compared to the average. "
                              "Lower means more consistent."), NOTE)]
    if d["notes"]:
        style = ParagraphStyle("bullet", parent=SMALL, leftIndent=10, bulletIndent=1, spaceBefore=2)
        out += [KeepTogether([Paragraph("Check These", SUB)] + [Paragraph(text(n), style, bulletText="•") for n in d["notes"]])]
    if d.get("checked"):
        style = ParagraphStyle("checked", parent=NOTE, leftIndent=10, bulletIndent=1, spaceBefore=2)
        out += [KeepTogether([Paragraph("Marked as Checked (May Still Affect the Results)", SUB)]
                             + [Paragraph(text(n), style, bulletText="•") for n in d["checked"]])]
    used = [s for s in d["shots"] if s["included"] == "Yes"]
    if used:
        numbers, low = [s["shot"] for s in used], [s["label"] in FLAGGED for s in used]
        out.append(Paragraph("Charts", HEAD))
        for key, name, unit, axis in (("angle", "Launch Angle", "°", "degrees"), ("speed", "Exit Speed", " ft/s", "ft/s")):
            out.append(KeepTogether([Paragraph(f"{name} by Shot", SUB),
                                     shot_chart(numbers, [s[key] for s in used], low, unit, name, axis, 2 * inch)]))
        curves = [s["curve"] for s in used]
        every = np.concatenate(curves + ([used[0]["path"]] if len(curves) == 1 else []))
        x, y = _range(every[:, 0], 2), _range(every[:, 1], 1)
        paths = Chart("Distance from first clear point (ft)", "Height (ft)", 2.35 * inch, x, y, equal=True)
        for c in curves:
            paths.line(c[:, 0], c[:, 1], AMBER if len(curves) == 1 else CURVE, 1.1)
        if len(curves) == 1:
            points = used[0]["path"]
            paths.dots(points[:, 0], points[:, 1])
        out.append(KeepTogether([Paragraph("Trajectories", SUB), paths, Paragraph(text(d["curve_note"]), NOTE)]))
    table = shot_table(d["shots"])
    out += [CondPageBreak(1.6 * inch), Paragraph("Every Shot", HEAD), table]  # the heading stays with the first rows
    out.append(Spacer(1, 4))
    out.append(Paragraph(tr.ERROR_HELP + " About 9 times in 10, the true value is inside the ±, if the "
                         "calibration and frame rate are right. Shaded rows are Low Confidence or Needs Review. Shots that need review are counted, but never averaged.", NOTE))
    return out


def _drop(d):
    out = [Paragraph("Latest Drop Test", HEAD), tiles([
        ("Early Acceleration", f"{d['g']:.1f} ft/s²"), ("Difference From 32.2 ft/s²", f"{round(d['off'], 3) + 0.0:+.1%}"),
        ("Result", "Pass" if abs(d["off"]) <= 0.05 else "More Than 5% Off")]), Spacer(1, 5),
        Paragraph(text(f"Video: {d['name']}. {d['words']}"), NOTE)]
    if d.get("t") is not None:
        chart = Chart("Time (s)", "Distance fallen (ft)", 2.3 * inch, _range(d["t"], 0.01), _range([*d["fall"], *d["model"]], 0.5))
        chart.line(d["t"], d["model"], AMBER, 1.4)
        chart.dots(d["t"], d["fall"])
        out += [chart, Paragraph("Dots: Tracked ball. Line: Fall from rest with air drag.", NOTE)]
    return [KeepTogether(out)]


def build(data) -> bytes:
    """The PDF. See `report_data` in app.py for what `data` holds."""
    story = [Paragraph("Pollen LaunchLab Report", TITLE), Paragraph(text(data["line"]), BODY)]
    if data["launch"]:
        story += _launch(data["launch"])
    if data["setup"]:
        story.append(KeepTogether([Paragraph("Calibration and Ball Size Check", HEAD), facts(data["setup"])]))
    if data["drop"]:
        story += _drop(data["drop"])
    else:
        story.append(KeepTogether([Paragraph("Latest Drop Test", HEAD), Paragraph("No drop test has been done yet.", BODY)]))

    class Numbered(Canvas):
        """Waits until the end, when the number of pages is known."""

        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            self.pages = []

        def showPage(self):
            self.pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            for n, page in enumerate(self.pages, 1):
                self.__dict__.update(page)
                self.setFont("Helvetica", 8)
                self.setFillColor(MUTED)
                self.drawString(MARGIN, 0.45 * inch, f"Pollen LaunchLab, {data['date']}")
                self.drawRightString(letter[0] - MARGIN, 0.45 * inch, f"Page {n} of {len(self.pages)}")
                super().showPage()
            super().save()

    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=letter, leftMargin=MARGIN - 6, rightMargin=MARGIN - 6, topMargin=0.7 * inch, bottomMargin=0.8 * inch,
                      title="Pollen LaunchLab Report", author="Pollen LaunchLab").build(story, canvasmaker=Numbered)
    return out.getvalue()
