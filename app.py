"""Pollen LaunchLab: wiffle ball launch analyzer. Run with: streamlit run app.py"""
import streamlit as st

import receiving

if receiving.is_online() and st.query_params.get("uploadtest") == "1":  # before anything else of the app is loaded
    import uploadtest
    uploadtest.show()
    st.stop()

import base64
import copy
import dataclasses
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import quote, urlsplit

import cv2
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from streamlit.runtime.scriptrunner import get_script_run_ctx

import colors
import online
import project
import report
import review
import suggest
import tracker as tr
import video as vid
from canvas import canvas, jpeg, start_download

VERSION = "3.0"
ONLINE = receiving.is_online()
if ONLINE:
    receiving.lower_limit()
    online.limit_processor()
    vid.timed, vid.note = receiving.timed, receiving.log
FOLDER = Path(__file__).resolve().parent
# Page colors live in .streamlit/config.toml, for the light and the dark theme. Chart colors must be
# readable on both, so neutral ones are see-through, and the others change with the theme. Green, yellow and red are in colors.py.
POLLEN, AMBER, NEUTRAL, GRID, CLEAR = review.SOLID, review.EDGE, "rgba(140,130,112,.75)", "rgba(140,130,112,.25)", "rgba(0,0,0,0)"
CV_INK, CV_WHITE, CV_GRAY = (29, 37, 42), (255,) * 3, (185,) * 3
MOVED_PX = 4.0  # background shift that counts as a moved camera, in working-frame pixels
FPS_TIP = ("**Higher fps is more accurate.** The app sees the ball more often in each flight, and the ball blurs less. Your phone's "
           "slow-motion mode records at a higher rate, usually 120 or 240 fps, so use it if you can. Choosing a higher number here does "
           "not help: it must match how the video was filmed.")
FPS_CHOICES = [24, 25, 30, 60, 120, 240, "Custom"]
VIDEO_TYPES = list(receiving.VIDEO_TYPES)
LIMITS = dataclasses.asdict(tr.Limits())
DEFAULTS = {**LIMITS, "h": (20, 40), "s": (90, 255), "v": (90, 255), "kernel": 9, "size": (0.6, 1.6), "inches": None,
            "window": 0.15, "fps_custom": 59.94, "timing": "auto", "method": "Side View", "cal_tool": "Set Distance",
            "rect_w": None, "rect_h": None, "ruler_ok": False, "rectangle_ok": False, "use_zone": True, "n_launched": None, "min_travel": 12.0,
            "min_speed": 8.0, "model": "early", "include_low": True, "color_tool": "Pick Color",
            "points": [], "vertical": [], "corners": [], "cal_ref": None, "cal_size": None, "undo": {}, "redo": {},
            "roi": None, "zone": None, "edits": {}, "split": frozenset(), "added": [], "added_undo": [], "excluded": [],
            "owned": [], "carried": False, "color_ok": False, "open_error": None, "analyzed": False, "step": 1, "recheck": [], "same_place": None, "marked": {}, "found": None}
MODELS = {"early": "Early-window fit", "drag": "Drag model"}
LAUNCH, DROP = MODES = ("Launch Analyzer", "Drop Test")
# Each mode keeps its own copy of these, so switching modes never mixes two videos.
OWN = ("video", "file_id", "video_name", "owned", "detections", "detect_key", "stills", "cal_frame", "color_frame",
       "zone_frame", "timing", "roi", "zone", "edits", "split", "added", "added_undo", "excluded", "clip", "pick", "carried",
       "color_ok", "open_error", "mark", "offered", "frame_used", "edits_undo", "asked", "size_last", "analyzed", "pick_key", "suggested", "search",
       "step", "recheck", "same_place", "marked", "found", "kept", "walk", "tracking")
# Settings of the page that are the same in both modes.
EXTRA = ("use_zone", "n_launched", "min_travel", "min_speed", "model", "include_low", "window", "color_tool", "drop_result", *LIMITS)
NOT_SAVED = ("owned", "clip", "open_error", "offered", "pick_key", "search", "edits_undo", "asked", "step", "recheck", "same_place",
             "kept", "walk", "tracking")  # these never go in a project file
# Both modes use the same copy of these, unless a mode is set to use separate settings.
CALIBRATION = ("points", "vertical", "corners", "cal_ref", "cal_size", "undo", "redo", "ruler_ok", "rectangle_ok")
REAL = ("inches", "rect_w", "rect_h")  # typed sizes of the reference object. Empty until the user types them: a guess would give wrong speeds
SHARED = CALIBRATION + ("fps_choice", "fps_custom", "method", "cal_tool", "inches", "rect_w", "rect_h", "h", "s", "v",
                        "kernel", "size")
STEPS = {LAUNCH: ["Video", "Calibration", "Ball Color", "Find Shots", "Results", "Review and Correct"],
         DROP: ["Video", "Calibration", "Ball Color", "Track the Drop", "Drop Test Result"]}
WAITING = {2: "Finish the Video step first. Then you will set the scale here.",
           3: "Finish the Calibration step first. Then you will pick the ball's color here.",
           4: "Finish the Calibration step first. Then the app can look for balls.",
           5: "Nothing to show yet. Your results appear here after step 4.",
           6: "Nothing to review yet. Once shots are found, you can check and correct each one here."}
STATUS = {"done": "Done", "check": "Check This", "current": "To Do", "todo": "Not Ready Yet"}
TRACK = {False: "Track All Shots", True: "Track the Ball"}  # the button of step 4, for a drop test or not
SIZE_STEPS = (2, 3, 5)  # the steps that show the Ball Size bar
EXAMPLE = FOLDER / "example"  # made by make_example.py
# What can be used again for another video if the camera has not moved, besides the boxes.
SETUP = ("points", "vertical", "corners", "cal_ref", "cal_size", "ruler_ok", "rectangle_ok", "method", "inches", "rect_w", "rect_h", "h", "s", "v",
         "kernel", "size")
# Tags of shots, and their colors: the green of "Done", the yellow of "Check This" and the red of errors.
LEVELS = {tr.GOOD: "green", tr.FAIR: "gray", tr.LOW: "yellow", tr.NEEDS_REVIEW: "yellow"}
CLICKS = {"check": "Check or Delete", "first": "Set First Point", "last": "Set Last Point"}  # what a click on a point does in step 6
CHANGES = {"Added Back": "outline", "Excluded": "red"}
CHIP = {"light": "#EAE5DA", "dark": "#40392D"}

def cv_color(name):
    """A color of colors.py for drawing on a picture, as the theme has it now."""
    return colors.bgr(name, st.context.theme.type == "dark")


def theme_color(name):
    """A color from .streamlit/config.toml, for CSS: the light and the dark one."""
    return f"light-dark({st.get_option('theme.light.' + name)}, {st.get_option('theme.dark.' + name)})"


CSS = """<style>
.stApp {STATUS_COLORS
        --ink: light-dark(#2A251D, #F1EBDD); --muted: light-dark(#6B6458, #B8AF9D); --quiet: light-dark(#F3EFE6, #332D23);
        --chip: light-dark(CHIP_LIGHT, CHIP_DARK); --dark: #2A251D; --card: light-dark(#fff, #242019)}
[data-testid="stMainBlockContainer"] {max-width: 1280px; padding-top: 4.2rem}
[class*="st-key-card_"] {background: light-dark(#fff, #242019); box-shadow: 0 1px 3px rgba(60, 45, 10, .06); padding: 1.3rem 1.5rem}
.brand h1 {font-size: 2.5rem; padding: 0; margin: 0; line-height: 1.15}
.brand p {font-size: 1.15rem; color: var(--muted); margin: .1rem 0 .3rem}
.brand p.purpose {font-size: 1.05rem; color: var(--ink); margin: .1rem 0 .5rem}
.now {font-size: 1.05rem; overflow-wrap: anywhere} .now b {font-weight: 650}
.step {display: flex; align-items: center; gap: .7rem}
.step h2 {font-size: 1.4rem; padding: 0; margin: 0; flex: 1}
[data-testid="stElementContainer"]:has(table.paper) {display: none}
.badge {width: 2rem; height: 2rem; border-radius: 50%; display: grid; place-items: center; flex: none;
        font-weight: 700; background: var(--chip); color: var(--muted)}
/* One set of colors for each status (see colors.py), for the step names at the top, the number circles and the status tags. */
.done {--back: var(--green-back); --front: var(--green-text); --ring: var(--green-line)}
.check {--back: var(--yellow-back); --front: var(--yellow-text); --ring: var(--yellow-line)}
.current {--back: light-dark(#EFE5CF, #453B2A); --front: var(--ink); --ring: var(--ink)} .todo {--back: var(--chip); --front: var(--muted)}
.badge:is(.done, .check, .current, .todo), .pill:is(.done, .check, .current, .todo) {background: var(--back); color: var(--front)}
.badge:is(.done, .check, .current) {box-shadow: inset 0 0 0 1.5px var(--ring)}
.pill:is(.done, .check) {box-shadow: inset 0 0 0 1px var(--ring)}
.pill {font-size: .85rem; font-weight: 600; padding: .15rem .7rem; border-radius: 1rem; background: var(--quiet);
       color: var(--muted); white-space: nowrap}
.pill {display: inline-flex; align-items: center; gap: .35rem}
.pill:is(.done, .check)::before {content: ""; width: .95rem; height: .95rem; background: currentColor; -webkit-mask: var(--mark) center / contain no-repeat; mask: var(--mark) center / contain no-repeat}
.stApp .done {--mark: MARK_DONE} .stApp .check {--mark: MARK_CHECK}
.reason {margin: .35rem 0 0 2.7rem; font-size: .92rem; color: var(--ink)}
TAG_CSS
.field {font-size: .875rem}
.tagged {display: flex; flex-wrap: wrap; align-items: center; gap: .35rem} .tagged b {font-size: 1.05rem; margin-right: .2rem}
.why {position: relative; display: inline-flex; cursor: help; border-radius: 1rem} .why:focus-visible {outline: 2px solid var(--yellow-solid); outline-offset: 1px}
.why .tip {display: none; position: absolute; left: 0; top: calc(100% + .35rem); z-index: 20; width: max-content; max-width: 22rem; padding: .5rem .7rem;
        border-radius: .5rem; font-size: .87rem; line-height: 1.45; color: var(--ink); background: var(--card); border: 1px solid var(--muted);
        box-shadow: 0 4px 16px rgba(0, 0, 0, .3)}
.why:is(:hover, :focus) .tip {display: block}
[data-testid="stHtml"]:has(.why), [data-testid="stElementContainer"]:has(.why) {overflow: visible; position: relative; z-index: 5}
/* The pictures of where the reference object goes. */
.where {display: flex; flex-wrap: wrap; gap: .5rem .8rem; margin: 0} .where figure {flex: 1 1 9rem; max-width: 15rem; margin: 0; text-align: center}
.where svg {width: 100%; height: auto; display: block; border-radius: .5rem; background: var(--quiet)}
.where svg .ink {fill: var(--ink)} .where svg .muted {fill: var(--muted)} .where svg .line {stroke: var(--muted); fill: none}
.where svg .paper {fill: var(--card)} .where svg .edge {stroke: var(--red-text)} .where .yes svg .edge {stroke: var(--green-text)} .where figcaption {font-size: .85rem; line-height: 1.35; margin-top: .3rem}
.where b {display: block} .where .yes b {color: var(--green-text)} .where .no b {color: var(--red-text)}
/* Suggested frames under the slider of step 3. */
.st-key-frame_marks {margin-top: -1.35rem}
.which {font-size: .9rem; font-weight: 600; white-space: nowrap; font-variant-numeric: tabular-nums}
/* The step names. Each one's mark and color are set by step_look(). */
[data-testid="stElementContainer"]:has(.step-look) {display: none}
.st-key-strip {flex-wrap: nowrap !important; overflow-x: auto; gap: .15rem; min-height: 2.7rem; align-items: center; padding: .1rem 0}
.st-key-strip > * {flex: none; width: auto !important}
.st-key-strip button {padding: .25rem .6rem; min-height: 2.2rem; border-radius: .6rem; color: var(--muted); white-space: nowrap}
.st-key-strip button p {font-size: .92rem}
.st-key-strip button:hover {background: var(--quiet); color: var(--ink)} .st-key-strip button:focus-visible {outline: 2px solid var(--yellow-solid); outline-offset: -2px}
.st-key-strip button::before {content: ""; width: 1.3rem; height: 1.3rem; margin-right: .4rem; flex: none; background: currentColor}
@media (max-width: 1300px) {.st-key-strip {gap: 0} .st-key-strip button {padding: .25rem .38rem} .st-key-strip button p {font-size: .83rem}
  .st-key-strip button::before {width: 1.1rem; height: 1.1rem; margin-right: .25rem} .st-key-strip .tag {margin-right: .2rem; font-size: .7rem}
  .stApp [data-testid="stMetricValue"] {font-size: 1.3rem} [class*="st-key-card_"] [data-testid="stButtonGroup"] button {padding: .25rem .45rem; font-size: .8rem}}
/* Streamlit's own messages get the borders of the set, too. */
[data-testid="stAlertContainer"] {border: 1px solid transparent}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {border-color: var(--green-line)}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {border-color: var(--yellow-line)}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {border-color: var(--red-line)}
.st-key-shot_line:not(:has(.shot-name.out)) .st-key-exclude_shot button {background: var(--red-back); border-color: var(--red-line); color: var(--red-text)}
.st-key-shot_line:not(:has(.shot-name.out)) .st-key-exclude_shot button:hover {border-color: var(--red-text)}
.st-key-shot_line:has(.shot-name.out) .st-key-exclude_shot button {background: var(--green-back); border-color: var(--green-line); color: var(--green-text)}
.st-key-shot_line:has(.shot-name.out) .st-key-exclude_shot button:hover {border-color: var(--green-text)}
/* Warnings in their step, and the setting that "Go Fix This" opens. */
[class*="st-key-warn_"] {background: var(--yellow-back); border: 1px solid var(--yellow-line); border-radius: .6rem; padding: .8rem 1rem; gap: .5rem}
.st-key-walk {background: var(--yellow-back); border: 1px solid var(--yellow-line); border-radius: .6rem; padding: .5rem .9rem} .st-key-walk button {min-height: 2.1rem; padding: .15rem .8rem}
[class*="st-key-warn_"] p {color: var(--ink)} [class*="st-key-warn_"] button {min-height: 2.1rem; padding: .15rem .8rem}
[class*="st-key-marked_"] button {min-height: 1.8rem; padding: .05rem .7rem} [class*="st-key-marked_"] p {font-size: .9rem}
.aimed {border-radius: .5rem; animation: aimed 2.6s ease-out}
@keyframes aimed {0%, 60% {outline: 3px solid var(--yellow-solid); outline-offset: 5px} 100% {outline: 3px solid transparent; outline-offset: 5px}}
.birds-eye {margin: 0; font-size: 1rem; font-weight: 650; color: var(--ink)}
.shot-name {font-size: 1.05rem}
/* Back and Next stay at the bottom of the window. */
[data-testid="stLayoutWrapper"]:has(> .st-key-nav) {position: sticky; bottom: 0; z-index: 80; background: PAGE_BACK}
.st-key-nav {padding: .6rem 0; align-items: center} .st-key-nav button {min-width: 7rem}
.st-key-nav .need {font-weight: 600} .nav-say {text-align: right}
.film ul {margin: 0; padding: 0; list-style: none; display: grid; gap: .55rem} .film li {display: flex; gap: .6rem; margin: 0; line-height: 1.4}
.film li::before {content: "✓"; color: var(--green-text); font-weight: 800}
.three {display: flex; flex-wrap: wrap; gap: .4rem 2rem; margin: .1rem 0 .3rem; font-size: 1.05rem} .three b {margin-right: .35rem}
.scene svg {width: 100%; max-width: 27rem; height: auto; display: block; margin: 0 auto; border-radius: .5rem; background: var(--quiet)}
.scene svg .ink {fill: var(--ink)} .scene svg .muted {fill: var(--muted)} .scene svg .line {stroke: var(--muted); fill: none}
.scene svg .paper {fill: var(--card); stroke: var(--ink)}
/* The box with everything to check. */
.st-key-things [data-testid="stExpander"] details {border-color: var(--yellow-line); background: color-mix(in srgb, var(--yellow-solid) 9%, var(--card))}
.st-key-things [data-testid="stExpander"] summary p {font-weight: 650}
[data-testid="stElementContainer"]:has(.paper-list) {display: none}
.stApp [data-testid="stMultiSelect"] [data-tag], .stApp [data-testid="stMultiSelect"] [data-tag] * {color: var(--dark) !important}
/* Dark text on yellow, and never yellow text on white. */
[data-testid="stBaseButton-primary"]:enabled, [data-testid="stBaseButton-primary"]:enabled p {color: var(--dark) !important; font-weight: 650}
[data-testid="stSliderThumbValue"], [data-testid="stSliderThumbValue"] * {color: var(--ink) !important}
button[role="radio"][aria-checked="true"], button[role="radio"][aria-checked="true"] * {
  color: var(--ink) !important; font-weight: 650}
button[role="radio"][aria-checked="true"] {background: var(--yellow-back) !important}
[data-testid="stMetricValue"] {font-size: clamp(1.5rem, 2.5vw, 2.2rem)}
/* The ball size bar is made inside the setup_steps fragment. Its parents are taken out of the layout, so that it can
   sit at the top of the page and stay there while everything else scrolls. */
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"]
  :is([data-testid="stLayoutWrapper"], [data-testid="stVerticalBlock"]):has(.st-key-size_bar):not(:has(> .st-key-size_bar)) {display: contents}
[data-testid="stLayoutWrapper"]:has(> .st-key-top) {order: -3}
[data-testid="stLayoutWrapper"]:has(> .st-key-strip) {position: sticky; top: 3.75rem; z-index: 91; order: -2; background: PAGE_BACK}
[data-testid="stLayoutWrapper"]:has(> .st-key-size_bar) {position: sticky; top: 6.6rem; z-index: 90; order: -1;
        background: PAGE_BACK}
[data-testid="stMain"] {scroll-padding-top: 10rem; scroll-padding-bottom: 4.5rem}
.st-key-size_bar button, .st-key-size_bar button:is(:hover, :active, :focus, [aria-expanded="true"]) {
        min-height: 2.2rem; padding: .2rem .9rem; background: light-dark(#fff, #242019);
        box-shadow: 0 2px 8px rgba(60, 45, 10, .12)}
.size {display: grid; grid-template-columns: 1fr auto; gap: .3rem 1rem; margin: 0 !important; padding: 0 !important; max-width: 24rem;
        font-size: .95rem}
.size dt {opacity: .8; margin: 0; padding: 0} .size dd {margin: 0; padding: 0; font-weight: 650; text-align: right; font-variant-numeric: tabular-nums}
/* The old size is shown for a few seconds. Two names, because a new name starts the animation again. */
.size .was, .st-key-size_new_0 button p > span:first-of-type, .st-key-size_new_1 button p > span:first-of-type {
        animation: size-was-0 .3s 5s forwards}
.st-key-size_new_1 button p > span:first-of-type {animation-name: size-was-1}
@keyframes size-was-0 {to {font-size: 0; opacity: 0}}
@keyframes size-was-1 {to {font-size: 0; opacity: 0}}
[data-testid="stMetricLabel"] * {white-space: normal; overflow: visible}
/* Narrow windows: stack the controls under the picture instead of squeezing them. */
@media (max-width: 1150px) {[class*="st-key-card_"] [data-testid="stColumn"] {min-width: calc(50% - 1rem)}}
.st-key-find_shots [data-testid="stCaptionContainer"] {margin-bottom: 0} .st-key-find_shots .st-key-use_zone {margin-top: -.55rem}
@media (max-width: 1150px) {.st-key-find_shots > div > [data-testid="stHorizontalBlock"], .st-key-find_shots > [data-testid="stHorizontalBlock"] {flex-direction: column-reverse; flex-wrap: nowrap}
  .st-key-find_shots [data-testid="stColumn"] {width: 100%; min-width: 100%; flex: none}}
[class*="st-key-card_"] [data-testid="stColumn"]:has(.chart-plot) {min-width: min(100%, 20rem)}
[data-testid="stCheckbox"] [data-testid="stWidgetLabel"] * {white-space: normal; overflow: visible}
[data-testid="stTab"][aria-selected="true"] p {color: var(--ink); font-weight: 650}
/* Save & Open: file choosers look like the buttons around them. */
[class*="st-key-line_"] {gap: .35rem; flex-wrap: nowrap}
[class*="st-key-button_"] {flex: 1; min-width: 0}
[class*="st-key-help_"] {padding-top: .55rem} .st-key-settings_group [class*="st-key-help_"] {padding-top: .3rem}
:is(.st-key-button_open_project, .st-key-button_load_settings) [data-testid="stFileUploaderDropzone"] {
        padding: 0; border: none; background: none; min-height: 0; display: block}
:is(.st-key-button_open_project, .st-key-button_load_settings) [data-testid="stFileUploaderDropzoneInstructions"] {display: none}
:is(.st-key-button_open_project, .st-key-button_load_settings) [data-testid="stFileUploaderDropzone"] button {width: 100%; font-size: .875rem}
:is(.st-key-button_open_project, .st-key-button_load_settings) [data-testid="stFileUploaderDropzone"] button > * {display: none}
.st-key-button_open_project [data-testid="stFileUploaderDropzone"] button::after {content: "Open Project"}
.st-key-button_load_settings [data-testid="stFileUploaderDropzone"] button::after {content: "Load Settings"}
.st-key-settings_group {padding: .7rem .8rem}
.st-key-settings_group > [data-testid="stElementContainer"]:first-child p {font-size: .85rem; font-weight: 600; color: var(--muted)}
.st-key-settings_group button {min-height: 2rem; font-size: .85rem} .st-key-settings_group button p {font-size: .85rem}
[data-testid="stMainMenuPopover"], [data-testid="stMainMenuPopover"] * {text-transform: capitalize}
[data-testid="stMainMenuPopover"] [data-testid="stIconMaterial"] {text-transform: none}
/* The three-dot Print: paper is white, controls stay out, and nothing is cut across pages if it fits on one. */
@media print {
  @page {size: letter; margin: .5in}
  .stApp {color-scheme: light !important; background: #fff !important; color: #2A251D !important}
  .stApp :is(h1, h2, h3, p, li, label, dt, dd, span, summary, th, td, [data-testid="stMetricValue"], [data-testid="stMetricLabel"]) {
          color: #2A251D !important}
  .stApp :is([data-testid="stAlertContainer"], [data-testid="stMetric"], [class*="st-key-card_"], [data-testid="stExpander"] details) {
          background: #fff !important; border: 1px solid #D8D0BF !important}
  .js-plotly-plot text {fill: #2A251D !important}
  .badge, .pill, .tag {background: #F3EFE6 !important}
  [data-testid="stSidebar"], [data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stFileUploader"],
  [data-testid="stButton"], [data-testid="stDownloadButton"], [data-testid="stPopover"], [data-testid="stSlider"],
  [data-testid="stSelectSlider"], [data-testid="stButtonGroup"], [data-testid="stCheckbox"], [data-testid="stRadio"],
  [data-testid="stSelectbox"], [data-testid="stMultiSelect"], [data-testid="stTextInput"], [data-testid="stNumberInput"],
  [data-testid="stExpander"], [data-testid="stTooltipIcon"], [data-testid="stTabs"] [role="tablist"], [data-testid="stSpinner"],
  [data-testid="stElementToolbar"], .st-key-size_bar, .st-key-strip, .st-key-nav, .film, .on-screen, [class*="st-key-marked_"] {display: none !important}
  [data-testid="stElementContainer"]:has(.paper-list) {display: block !important}
  [data-testid="stMainBlockContainer"] {padding: 0 !important; max-width: none !important}
  /* Browsers break ordinary blocks between pages properly, but overlap or stretch the flex boxes Streamlit uses. */
  html, body, #root, [data-testid="stAppViewContainer"], [data-testid="stMain"] {background: #fff !important}
  .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], [data-testid="stMainBlockContainer"],
  [data-testid="stVerticalBlock"], [data-testid="stLayoutWrapper"], [data-testid="stElementContainer"] {
          display: block !important; position: static !important; height: auto !important; min-height: 0 !important;
          overflow: visible !important}
  [data-testid="stVerticalBlock"] > * {margin-bottom: .6rem}
  [data-testid="stHorizontalBlock"], [class*="st-key-card_"] {break-inside: avoid}
  [class*="st-key-card_"] {box-shadow: none; padding: .8rem 1rem}
  .step {break-after: avoid}
  [data-testid="stMetric"], [data-testid="stAlert"], [data-testid="stImage"], .chart-plot, .frame, .size,
  [data-testid="stMarkdown"], tr {break-inside: avoid}
  thead {display: table-header-group}
  [data-testid="stElementContainer"]:has([data-testid="stDataFrame"]) {display: none !important}
  table.paper {width: 100%; border-collapse: collapse; font-size: .72rem; line-height: 1.3}
  table.paper :is(th, td) {text-align: left; vertical-align: top; padding: .25rem .35rem; border-bottom: 1px solid #D8D0BF}
  table.paper img {height: 2.6rem; display: block}
}
</style>"""
CSS = CSS.replace("PAGE_BACK", theme_color("backgroundColor"))
CSS = CSS.replace("STATUS_COLORS", colors.CSS).replace("TAG_CSS", review.TAG_CSS)


def icon(inner):
    """A drawn mark in a ring, for a CSS mask. It takes the color of the text beside it."""
    drawing = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="none" stroke="#000" stroke-width="2" stroke-linecap="round" '
               f'stroke-linejoin="round"><circle cx="10" cy="10" r="8.6" stroke-width="1.8"/>{inner}</svg>')
    return f"url('data:image/svg+xml,{quote(drawing)}')"


ICONS = {"done": icon('<path d="M6.2 10.3 L8.9 13 L13.8 7.4"/>'), "check": icon('<path d="M10 5.7 V10.8"/><path d="M10 14.1 V14.2" stroke-width="2.4"/>'),
         "current": icon('<circle cx="10" cy="10" r="2.6" fill="#000" stroke="none"/>'), "todo": icon("")}
CSS = CSS.replace("MARK_DONE", ICONS["done"]).replace("MARK_CHECK", ICONS["check"])
CSS = CSS.replace("CHIP_LIGHT", CHIP["light"]).replace("CHIP_DARK", CHIP["dark"])


def help_link():
    """The README on GitHub if this folder has a GitHub remote, or else a page of this app."""
    try:
        config = (FOLDER / ".git" / "config").read_text(encoding="utf-8")
    except OSError:
        config = ""
    repo = re.search(r"url = \S*github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?\s", config + "\n")
    if repo:
        return f"https://github.com/{repo[1]}#readme"
    here = urlsplit(st.context.url or "http://localhost:8501")
    return f"{here.scheme}://{here.netloc}/?help=1"


st.set_page_config(page_title="Pollen LaunchLab", page_icon="🟡", layout="wide", menu_items={
    "Get Help": help_link(),
    "About": f"**Pollen LaunchLab**\n\nVersion {VERSION}\n\nWiffle Ball Launch Analyzer. Measures the launch angle and exit "
             "speed of yellow wiffle balls from your videos. "
             + ("This copy runs on Streamlit's servers." if ONLINE else "Everything runs on your computer.")})
st.html(CSS)
if "help" in st.query_params:
    st.markdown((FOLDER / "README.md").read_text(encoding="utf-8"))
    st.stop()
if not ONLINE and online.from_another_computer():
    st.info("**This app is private.** It can only be used on the computer it runs on.")
    st.stop()
ss = st.session_state
if ONLINE:
    receiving.folder = online.visitors().base
    receiving.watch(get_script_run_ctx().uploaded_file_mgr)
save_spots = {}  # where each save button shows its progress


def hold_settings():
    """Keep every setting, also while its box or slider is not on the page.

    Streamlit forgets the value of a widget that was not drawn. That also happens when only a part of the page (a fragment) is drawn
    again, so this has to come first in each of them, too. `safe` is a copy that Streamlit does not know about. Without it, a hidden
    setting would quietly go back to its default.
    """
    safe = ss.setdefault("safe", {})
    for k in {*DEFAULTS, *OWN, *SHARED}:
        if k in ss:
            ss[k] = ss[k]  # makes it a value of the app, and not only of the widget
        elif k in DEFAULTS:
            ss[k] = copy.deepcopy(safe[k] if k in safe else DEFAULTS[k])
    keep_safe()


def keep_safe():
    ss.safe = {k: ss[k] for k in DEFAULTS if k in ss}


hold_settings()


# --------------------------------------------------------------------- modes
ss.setdefault("now", LAUNCH)
ss.setdefault("own", {})       # saved OWN values of each mode
ss.setdefault("settings", {})  # saved SHARED values: "shared", and one for each mode with separate settings
ss.setdefault("separate", {})


def settings_name(mode):
    return mode if ss.separate.get(mode) else "shared"


def stash():
    ss.own[ss.now] = {k: ss[k] for k in OWN if k in ss}
    ss.settings[settings_name(ss.now)] = {k: ss[k] for k in SHARED if k in ss}


def restore(mode):
    name = settings_name(mode)
    if name not in ss.settings:
        ss.settings[name] = copy.deepcopy(ss.settings["shared"])
    ss.now = mode
    for keys, saved in ((OWN, ss.own.get(mode, {})), (SHARED, ss.settings[name])):
        for k in keys:
            if k in saved:
                ss[k] = saved[k]
            elif k in DEFAULTS:
                ss[k] = copy.deepcopy(DEFAULTS[k])
            else:
                ss.pop(k, None)
    keep_safe()


def switch_mode():
    stash()
    restore(ss.mode)


def switch_separate():
    stash()
    ss.settings.setdefault("shared", copy.deepcopy(ss.settings[settings_name(ss.now)]))
    ss.separate[ss.now] = ss.separate_now
    restore(ss.now)


def other_video():
    """(mode, video, name) of the video open in the other mode, or None."""
    mode = DROP if ss.now == LAUNCH else LAUNCH
    saved = ss.own.get(mode, {})
    return (mode, saved["video"], saved["video_name"]) if "video" in saved else None


def shares_settings():
    return not (ss.separate.get(LAUNCH) or ss.separate.get(DROP))


# ---------------------------------------------------------------- ball size
def size_status(check):
    return "Looks Good" if abs(check.error) <= 0.10 else "Looks Too Large" if check.error > 0 else "Looks Too Small"


def draw_size_bar(slot, check, next_step):
    """One line with the ball size, or with what to do next. A click opens the details."""
    was = ss.get("size_was") if check else None
    if check:
        good = abs(check.error) <= 0.10
        label = ("**Ball Size:** " + (f":gray[{was[0]:.2f} in →] " if was else "")
                 + f"{check.inches:.2f} in ({round(check.error, 2) + 0.0:+.0%}) · "
                 + f":{'green' if good else 'yellow'}[**{size_status(check)}**]")
    else:
        label = f"**Ball Size:** {next_step}"
    with slot.container(key=f"size_new_{was[1] % 2}" if was else None), st.popover(label, width="stretch"):
        size_details(check, next_step)


def size_details(check, next_step, was=None):
    """The full ball size check. The bar and step 3 both show this. `was` is the size before the last change."""
    st.markdown("**Ball Size Check**", help="Compares the ball's size in the video with a real 2.8-inch wiffle ball. If they "
                "agree, the scale is right where the ball flies. It uses the middle value of several clear frames.\n\nThis "
                "number can change when you adjust the ball color, closing size, distance, or video, because the app may see more "
                "or less of the ball. Check it again after changing any of these. Don't adjust the color just to reach 2.80 "
                "inches. Make sure the mask matches the ball first.")
    if check is None:
        if "step 3" in next_step:
            st.info("**No clear moving ball was found in the sample frames.** In step 3, move the slider to a frame with the "
                    "ball in flight and click it. Tracking the video also completes this check.")
        else:
            st.info(f"**{next_step}.** The ball can be measured after that.")
        return
    full = 1 / ss.video.scale
    rows = (("Measured Size", (f'<span class="was">{was[0]:.2f} in → </span>' if was else "") + f"{check.inches:.2f} in",
             "The ball's diameter, using your calibration."),
            ("Expected Size", f"{tr.BALL_IN:.2f} in", "The diameter of a real ball."),
            ("Difference", f"{round(check.error, 3) + 0.0:+.1%}", "How far the measured size is from the expected one."),
            ("Ball in Pixels", f"{check.px * full:.1f} px", "The ball's diameter in the original video."),
            ("Pixels per Inch", f"{check.ppi * full:.2f}", "The scale at the ball's position. In Angled View it changes "
             "across the picture."))
    st.html('<dl class="size">' + "".join(f'<dt title="{html.escape(tip)}">{name}</dt><dd>{value}</dd>'
                                          for name, value, tip in rows) + "</dl>")
    how = (f"Middle value of {check.count} {'blurred' if check.blurred else 'clear'} ball sighting{'' if check.count == 1 else 's'}"
           + (", measured across the narrow side." if check.blurred else "."))
    if abs(check.error) <= 0.10:
        st.success(f"**Looks Good.** {how}")
        return
    big = check.error > 0
    causes = (["The reference object was in the wrong place: Closer to or farther from the camera than the ball's path.",
               "The width or height you entered is wrong, or a corner is off."] if ss.method == "Angled View" else
              [f"The reference object was in the wrong place: {'Farther from' if big else 'Closer to'} the camera than the ball's path.",
               f"The real distance you entered is too {'large' if big else 'small'}, or a point is off."])
    causes.append("Step 3 picks up " + ("more than the ball. Narrow the color sliders." if big else
                                        "only part of the ball. Widen the color sliders."))
    st.markdown(f"**The ball looks {abs(check.error):.0%} too {'large' if big else 'small'}.** Speeds would be off by about the "
               "same amount. Likely causes:\n" + "\n".join(f"- {c}" for c in causes) + f"\n\n{how}")


# --------------------------------------------------------------------- steps
def head_html(n, title, status, reason=""):
    return (f'<div class="step"><span class="badge {status}">{n}</span><h2>{html.escape(title)}</h2>'
            f'<span class="pill {status}">{STATUS[status]}</span></div>' + (f'<p class="reason">{html.escape(reason)}</p>' if reason else ""))


def head_of(n, last=False):
    """The heading of a step as it is now, or as it `last` was."""
    return head_html(n, titles[n - 1], *(ss.get("status", {}).get(n, ("todo", "")) if last else state_of(n)))


# Which settings a warning depends on. If one of them changes, a warning that was marked as checked comes back.
DEPENDS = {"timing": ("rate", "timing"), "modes": ("rate",), "tilt": ("scale",), "close": ("scale",), "old_points": ("scale",), "small": ("scale",),
           "moved": ("scale",), "size": ("scale", "color"), "old_color": ("color",), "wide_color": ("color", "tracked"), "no_ball": ("color",), "camera": ("scale", "tracked"),
           "no_zone": (), "old_zone": ("zone",), "stale": ("color", "tracked"), "place": ("scale",), "count": ("count",),
           "slow_drop": ("scale", "rate", "tracked"), "gravity": ("scale", "rate", "tracked")}
REPORTED = ("scale", "color", "rate", "timing", "zone", "tracked", "count", "fit", "shots")
EVERY_SHOT = ("scale", "rate", "tracked", "fit")  # for warnings about the measurements of the shots


def settings_of(s, parts, extra=None):
    """A short text that is the same as long as these settings are."""
    def plain(v):
        if isinstance(v, (list, tuple)):
            return [plain(x) for x in v]
        return f"{float(v):.6g}" if isinstance(v, (int, float, np.number, np.bool_)) else str(v)

    scale = ((s["corners"], s["rect_w"], s["rect_h"]) if s["method"] == "Angled View" else (s["points"], s["vertical"], s["inches"]))
    known = {"scale": (s["method"], *scale), "color": (s["h"], s["s"], s["v"], s["kernel"], s["roi"], s["size"]), "rate": rate_of(s), "timing": s["timing"],
             "zone": (s["use_zone"], s["zone"]), "tracked": s["detect_key"] if "detect_key" in s else None, "count": s["n_launched"],
             "fit": (s["window"], s["model"], *(s[k] for k in LIMITS)),
             "shots": (s["min_travel"], s["min_speed"], s["include_low"], sorted(s["excluded"]), sorted(s["added"]), sorted(s["split"]),
                       repr(sorted((k, e.get("release"), e.get("last"), sorted(int(f) for f in e.get("deleted", ()))) for k, e in s["edits"].items())))}
    return hashlib.sha256(json.dumps(plain((s["file_id"], [known[p] for p in parts], extra))).encode()).hexdigest()[:16]


def flag(name, title, words, step, aim, affects="", extra=None, shots_=(), sets=None, opens=""):
    """Note something to check. `step` causes it, and `aim` is the place there of the setting to change (a CSS selector). `opens`: a closed
    part that it is in. `sets`: values to set on the way there. `affects`: "speed", "angle" or "both", if the numbers can be wrong.
    `extra` is one more thing it depends on, and `shots_` are the keys of the shots it is about."""
    basis = settings_of(ss, DEPENDS.get(name.split(":")[0], EVERY_SHOT), extra)
    mark = ss.marked.get(name)
    issue = {"name": name, "title": title, "words": words.replace("**", ""), "step": step, "aim": aim, "opens": opens, "sets": sets or {}, "affects": affects,
             "basis": basis, "shots": list(shots_), "marked": bool(mark) and mark["basis"] == basis and set(shots_) <= set(mark["shots"])}
    (run["setup"] if run["in_setup"] else issues).append(issue)


def things(marked=False):
    """Everything to check, or what is already marked as checked. What can make the results wrong comes first."""
    found = {i["name"]: i for i in run["setup"] + issues}  # two steps can notice the same problem
    return sorted([i for i in found.values() if i["marked"] == marked], key=lambda i: not i["affects"])


def state_of(n):
    """(status, reason) of a step. "Done" only if nothing needs attention."""
    now = status.get(n, "todo")
    if now != "done" or not (found := [i for i in things() if i["step"] == n]):
        return now, ""
    return "check", found[0]["title"] + "." if n == 5 else ""  # the other steps show their warnings right below


def go_to(n, aim="", opens="", flash=False):
    """Show a step. With all steps on the page, scroll to it. `aim`: scroll to this part of it."""
    ss.update(step=n, went=ss.get("went", 0) + 1, aim={"at": aim, "opens": opens, "flash": flash})


def go_fix(issue):
    ss.update(issue["sets"])
    go_to(issue["step"], issue["aim"], issue["opens"], flash=True)


def mark_checked(issue):
    ss.marked = {**ss.marked, issue["name"]: {"basis": issue["basis"], "shots": issue["shots"]}}


def unmark(name):
    ss.marked = {k: v for k, v in ss.marked.items() if k != name}


def draw_warnings(found, place):
    """Warnings with their two buttons, and the ones marked as checked with a way back. `place` makes the keys of the buttons unique."""
    for i in found:
        key = f"{place}_{re.sub(r'[^a-z_]', '_', i['name'])}"
        if i["marked"]:
            with st.container(key=f"marked_{key}", horizontal=True, vertical_alignment="center", gap="small"):
                st.markdown(f"**Marked as Checked:** {i['title']}", width="content", help=i["words"])
                st.button("Undo", key=f"unmark_{key}", on_click=unmark, args=(i["name"],))
        else:
            with st.container(key=f"warn_{key}"):
                st.markdown(f"**{i['title']}**  \n{i['words']}")
                with st.container(horizontal=True, gap="small"):
                    st.button("Go Fix This" if not i["shots"] else "Review This" if len(i["shots"]) == 1 else "Review These", key=f"fix_{key}", type="primary",
                              on_click=go_fix, args=(i,), help="Goes through them one at a time." if len(i["shots"]) > 1 else None if i["step"] == ss.step else f"Opens step {i['step']}: {titles[i['step'] - 1]}.")
                    st.button("Mark as Checked", key=f"mark_{key}", on_click=mark_checked, args=(i,),
                              help="Use this if you looked at it and it is fine. It comes back if the video or a related setting changes.")


def card(n):
    """A numbered step. Its heading shows the last known status until finish()."""
    box = page.container(border=True, key=f"card_{n}")
    heads[n], notes[n] = box.empty(), box.container(key=f"notes_{n}")
    heads[n].html(head_of(n, last=True))
    return box


def draw_notes(place, n):
    """The warnings of a step, at its top. The results have a box of their own for them."""
    if n != 5:
        with place:
            draw_warnings([i for i in things() + things(marked=True) if i["step"] == n], f"step{n}")


def forget_marks():
    """A warning that is gone was fixed. If the same problem ever comes back, it has to be checked again."""
    if status.get(5) == "done" and ss.video.path and not run["look"] and run["search"] is None:
        now = {i["name"] for i in run["setup"] + issues}
        ss.marked = {k: v for k, v in ss.marked.items() if k in now}


def finish():
    """Update all step headings, draw the steps that are not ready, and stop."""
    keep_safe()
    for n in range(1, len(titles) + 1):
        if n not in heads:
            with card(n):
                st.caption(WAITING[n])
        heads[n].html(head_of(n))
        if status.get(n, "todo") != "todo":
            draw_notes(notes[n], n)
    if "video" in ss and "fps_choice" in ss:  # not while the app asks about a new video
        forget_marks()
        ss.found = {"of": settings_of(ss, REPORTED), "list": [{k: i[k] for k in ("title", "words", "affects", "marked")} for i in things() + things(marked=True)]}
    ss.analyzed = bool(shots) and not drop_mode
    remember()
    draw_save_buttons()
    ss.status = {n: state_of(n) for n in range(1, len(titles) + 1)}
    look.html(step_look(ss.status))
    draw_nav()
    give_file()
    if run["look"] or run["search"] is not None:  # slow work that nobody has to wait for
        if run["look"]:  # shown first. The search follows in the next run
            with vid.timed("Measuring the ball in sample frames"):
                memo("size_frames", (ss.file_id, capture_fps), size_samples)
        else:
            with vid.timed("Finding ball suggestions"):
                suggested_frames(run["search"])
        st.rerun()
    if (work := ss.get("pictures")) and work.is_alive():  # everything is on the page already, and any click goes first
        place = st.empty()
        while work.is_alive():
            place.empty()
            work.join(0.25)
        st.rerun()
    st.stop()


def step_look(states):
    """Styles for the marks at the step names, and for which steps are on the screen. When printing, all of them are."""
    words = {"done": "Done", "check": "Check this", "current": "To do", "todo": "Not ready yet"}
    colors = {"done": ("var(--green-back)", "var(--green-text)"), "check": ("var(--yellow-back)", "var(--yellow-text)"),
              "current": ("light-dark(#EFE5CF, #453B2A)", "var(--ink)"), "todo": ("var(--chip)", "var(--muted)")}
    css = "".join(f'.st-key-strip .st-key-go_{n} button::before {{content: ""; content: "" / "{words[s]}: "; color: {colors[s][1]}; '
                  f'-webkit-mask: {ICONS[s]} center / contain no-repeat; mask: {ICONS[s]} center / contain no-repeat}}' for n, (s, _) in states.items())
    # Check This is a yellow circle with a dark mark in the light theme, and a ring in the dark one.
    mark = "linear-gradient(var(--yellow-text), var(--yellow-text)) 50%"
    css += "".join(f'.st-key-strip .st-key-go_{n} button::before {{-webkit-mask: none; mask: none; border-radius: 50%; background: {mark} 27% / 13% 38% no-repeat, {mark} 79% / 13% 13% no-repeat, '
                   'light-dark(var(--yellow-solid), transparent); box-shadow: inset 0 0 0 1.8px light-dark(transparent, var(--yellow-text))}' for n, (s, _) in states.items() if s == "check")
    hide = [] if "video" in ss and run["ready"] and (ss.show_all or ss.step in SIZE_STEPS) else ['[data-testid="stLayoutWrapper"]:has(> .st-key-size_bar)']
    if ss.show_all:
        hide.append('[data-testid="stLayoutWrapper"]:has(> .st-key-nav)')
    else:
        css += f".st-key-go_{ss.step} button {{background: {colors[states.get(ss.step, ("todo", ""))[0]][0]} !important; color: var(--ink) !important}} .st-key-go_{ss.step} button p {{font-weight: 700}}"
        hide.append(f'[data-testid="stLayoutWrapper"]:has(> [class*="st-key-card_"]):not(:has(> .st-key-card_{ss.step}))')
    return f'<span class="step-look"></span><style>{css} @media screen {{{", ".join(hide)} {{display: none}}}}</style>'


def calibration_missing():
    """What the calibration still needs."""
    if ss.cal_size and tuple(ss.cal_size) != first_shape(ss.video)[::-1]:
        return "Press Start Over, then click the points again. The old ones are from a picture with another shape."
    if ss.method == "Angled View":
        left = 4 - len(ss.corners)
        if not left and (ss.rect_w is None or ss.rect_h is None):
            return "Type the real width and height of the reference object."
        return (f"Click {left} {'more ' if left < 4 else ''}corner{'s' if left > 1 else ''} of the reference object." if left > 0 else
                "Drag the corners onto the reference object. They do not form an upright rectangle yet.")
    if len(ss.points) < 2:
        return ("Choose Set Distance. Then click" if ss.cal_tool == "Set Vertical" else "Click") + (
            " one more point" if ss.points else " two points") + " to set the distance."
    if ss.inches is None:
        return ("Choose Set Distance. Then type" if ss.cal_tool == "Set Vertical" else "Type") + " the real distance between the two points."
    return "Drag the two points farther apart."


def missing(n):
    """What a step still needs before the next one can be shown, or None."""
    if n == 1:
        return "Open a video, or try an example." if "video" not in ss else None if run["ready"] else "Answer the question about the camera."
    if "video" not in ss or not run["ready"]:
        return "Finish the Video step first."
    if n == 2 or ss.geom is None:
        return None if ss.geom else calibration_missing() if n == 2 else "Finish the Calibration step first."
    if n == 3:
        return None if ss.color_ok else "Click the ball to set its color."
    if n == 4:
        return None if "detections" in ss else f"Press {TRACK[drop_mode]} to find the {'ball' if drop_mode else 'shots'}."
    return None if shots else "There are no shots to review yet."


def draw_nav():
    n = ss.step
    with bottom:
        st.button("Back", key="nav_back", icon=":material/arrow_back:", disabled=n == 1, on_click=go_to, args=(n - 1,))
        last = n == len(titles)
        need = None if last else missing(n)
        st.html(f'<div class="nav-say">{"This is the last step." if last else f"""<span class="need">{html.escape(need)}</span>""" if need else ""}</div>',
                width="stretch")
        if not last:
            st.button(f"Next: {titles[n]}", key="nav_next", type="primary", disabled=bool(need), on_click=go_to, args=(n + 1,))


# ----------------------------------------------------------------- utilities
def memo(name, key, make):
    """Remember the latest result of a slow step, for each mode."""
    slot = f"memo_{ss.now}_{name}"
    if ss.get(slot, (None,))[0] != key:
        ss[slot] = (key, make())
    return ss[slot][1]


# For each page on its own, so that nobody's pictures stay or are shared. A frame has about 3 MB.
@st.cache_data(max_entries=12 if ONLINE else 60, show_spinner=False, scope="session")
def cached_frame(path, index, _video):
    with vid.timed("Reading a frame"):
        got = vid.read_frames(_video, index)
    return got[0] if got else None


@st.cache_data(max_entries=12 if ONLINE else 60, show_spinner=False, scope="session")
def cached_jpeg(path, index, _frame):
    return jpeg(_frame)


def frame_or_none(video, index):
    if not video.path:
        st.info("This picture needs the video. Open it in step 1 to see it.", icon="🎞️")
        return None
    frame = cached_frame(video.path, int(index), video)
    if frame is None:
        st.error(f"Frame {index + 1} could not be read. Try a different frame, or export the video again. If the video "
                 "was opened from this computer, check that it is still there.")
    return frame


# ------------------------------------------------------------- opening videos
def discard(paths):
    """Delete temporary copies. Only files in this page's own folder are ever touched, see online.py."""
    for path in paths:
        if os.path.dirname(path) == online.my_folder() and os.path.exists(path):
            os.remove(path)
            vid.forget(path)


def tidy():
    """Delete files that nothing uses, such as an upload that was interrupted."""
    works = [ss, *ss.own.values(), *(ss.mine["own"].values() if ss.get("mine") else ())]
    used = {p for w in works for p in [*(w.get("owned") or ()), *((w.get("offered") or {}).get("owned") or ())]}
    discard([p for name in os.listdir(online.my_folder()) if (p := os.path.join(online.my_folder(), name)) not in used])


def drop_copies():
    """Delete this mode's copy of the video after a failure. The settings stay. A video that was opened from this computer is not a copy."""
    if not ss.owned:
        return False
    if work := ss.pop("pictures", None):
        work.stop()
    discard(ss.owned)
    clear_pictures()
    ss.update(video=dataclasses.replace(ss.video, path="", converted=False), owned=[], clip=None)
    return True


def clear_pictures():
    cached_frame.clear()
    cached_jpeg.clear()


def setup_of(s, own, name):
    """What another video could use again from this one, or None if it was not calibrated."""
    if "video" not in s or geometry_of(s) is None:
        return None
    return copy.deepcopy({**{k: s[k] for k in SETUP}, "zone": own.get("zone"), "roi": own.get("roi"), "name": name, "shape": first_shape(s["video"])})


def find_setup():
    """The latest finished calibration with its color and boxes: of this mode, or else of the other one."""
    if found := setup_of(ss, ss, ss.get("video_name")):
        return found
    if other := other_video():
        shared = ss if shares_settings() else {**DEFAULTS, **ss.settings.get(settings_name(other[0]), {})}
        # The search region is always separate, because a drop and a launch cross different parts of the picture.
        own = {"zone": ss.own[other[0]].get("zone")}
        if found := setup_of({**{k: shared[k] for k in SETUP}, "video": other[1]}, own, other[2]):
            return found
    return ss.get("last_setup")


def close_video():
    """Forget the current mode's video and everything tied to it."""
    ss.last_setup = find_setup()
    if work := ss.pop("pictures", None):
        work.stop()  # it has the file open
    discard(ss.owned + (ss.offered["owned"] if ss.get("offered") else []))
    clear_pictures()
    keep = shares_settings() and other_video() is not None
    for k in OWN + (() if keep else CALIBRATION + REAL + ("fps_choice",)):
        ss.pop(k, None)
        if k in DEFAULTS:
            ss[k] = copy.deepcopy(DEFAULTS[k])
    ss.carried = keep and bool(ss.points or ss.vertical or ss.corners)
    keep_safe()


def use_video(video, name, mark, owned):
    close_video()
    last = ss.last_setup
    ss.update(video=video, video_name=name, file_id=mark, mark=mark, owned=owned,
              same_place=last if last and last["shape"] == first_shape(video) else None)


def answer_same_place(same):
    """Reuse the last calibration, color and boxes, or start those steps fresh."""
    last, ss.same_place = ss.same_place, None
    ss.update(undo={}, redo={})
    if same:
        ss.update({k: last[k] for k in SETUP})
        ss.update(zone=last["zone"], roi=last["roi"], carried=True, color_ok=True, recheck=[3] + [4] * bool(last["zone"]))
        keep_safe()
        return
    if shares_settings() and other_video():  # the other video keeps its calibration
        stash()
        ss.separate[ss.now] = True
        ss.pop("fps_choice", None)
    ss.update({k: copy.deepcopy(DEFAULTS[k]) for k in (*SETUP, "zone", "roi", "recheck", "color_ok", "carried")})
    keep_safe()


def checked(n):
    """The user looked at something that was reused, and it is right."""
    if n == 2:
        ss.carried = False
    ss.recheck = [k for k in ss.recheck if k != n]


def attach_video(video, owned=()):
    """Give an opened project its video back. Everything that was measured stays."""
    ss.update(video=video, owned=list(owned), offered=None)


def video_facts(video):
    return f"{video.width}×{video.height}, {video.fps:.4g} fps, {video.frames} frames"


def open_source(path, name, owned=(), bar=None):
    """Open a video in this mode. If that fails, the current video stays as it is."""
    owned = list(owned)
    bar = bar or st.empty()
    tell = (lambda share, words: bar.progress(share, f"Getting your video ready: {words}…")) if ONLINE else None
    try:
        with nullcontext() if ONLINE else st.spinner("Reading the video…"):
            video = vid.open_video(path, online.my_folder(), tell)
            with vid.timed("Checking: Fingerprint"):
                mark = vid.fingerprint(path)
    except (vid.VideoError, OSError, cv2.error) as e:
        discard(owned)
        ss.open_error = f"**{name} could not be opened.** {e} Try exporting it again as .MOV or .MP4."
        return
    owned += [video.path] * video.converted
    if ss.get("offered"):
        discard(ss.offered["owned"])
        ss.offered = None
    if "video" in ss and not ss.video.path:  # a project is waiting for its video
        if mark == ss.mark:
            attach_video(video, owned)
        else:
            ss.offered = {"video": video, "name": name, "mark": mark, "owned": owned}
        return
    use_video(video, name, mark, owned)


def open_upload(upload, bar=None):
    """Copy an upload to disk a piece at a time, then open it."""
    tidy()
    try:
        with tempfile.NamedTemporaryFile(dir=online.my_folder(), suffix=os.path.splitext(upload.name)[1], delete=False) as f:
            with vid.timed("Saving the file"):
                ctx = get_script_run_ctx()
                if not (ONLINE and online.take_upload(ctx.uploaded_file_mgr, ctx.session_id, upload, f.name)):
                    shutil.copyfileobj(upload, f, 1 << 20)
    except OSError as e:
        ss.open_error = f"**The video could not be saved for reading.** {e.strerror or e}. Check that your disk has free space."
        return
    if ONLINE and not online.looks_like_video(f.name):
        discard([f.name])
        ss.open_error = f"**{upload.name} could not be opened.** It is not a video of a supported kind. Try exporting it again as .MOV or .MP4."
        return
    open_source(f.name, upload.name, [f.name], bar)


def runs_locally():
    """Whether the browser and the app are on the same computer."""
    if ONLINE:
        return False
    host = urlsplit("//" + (st.context.headers.get("Host") or "")).hostname
    return (st.context.ip_address in (None, "127.0.0.1", "::1") and host in ("localhost", "127.0.0.1", "::1")
            and "X-Forwarded-For" not in st.context.headers)


def clean_path(text):
    """A typed, pasted or dragged path."""
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1]
    elif os.name != "nt" and not os.path.exists(os.path.expanduser(text)):
        text = re.sub(r"\\(.)", r"\1", text)  # dragged into Terminal and copied: spaces are escaped
    return os.path.abspath(os.path.expanduser(text)) if text else ""


def open_path(text):
    path = clean_path(text)
    if not path:
        ss.open_error = "Enter the location of a video, or press **Choose File**."
    elif not os.path.isfile(path):
        ss.open_error = f"**No file was found at this location:** {path}"
    elif os.path.splitext(path)[1].lower().lstrip(".") not in VIDEO_TYPES:
        ss.open_error = f"**{os.path.basename(path)} is not a supported video.** Use " + ", ".join("." + t for t in VIDEO_TYPES) + "."
    else:
        open_source(path, os.path.basename(path))


def choose_file():
    """The computer's own file window. Returns a path, or "" if it was cancelled."""
    if sys.platform == "darwin":
        kinds = ", ".join(f'"{t}"' for t in VIDEO_TYPES)
        command = ["osascript", "-e", "activate", "-e",
                   f'POSIX path of (choose file with prompt "Choose a video" of type {{{kinds}}})']
    else:
        kinds = " ".join(f"*.{t}" for t in VIDEO_TYPES)
        command = [sys.executable, "-X", "utf8", "-c",
                   "import tkinter as tk; from tkinter import filedialog; w = tk.Tk(); w.withdraw(); "
                   "w.attributes('-topmost', True); print(filedialog.askopenfilename(parent=w, title='Choose a video', "
                   f"filetypes=[('Videos', '{kinds}')]))"]
    try:
        done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        ss.open_error = "The file window could not be opened. Type or paste the video's location instead."
        return ""
    if done.returncode and "-128" not in done.stderr:  # -128: the user pressed Cancel
        ss.open_error = "The file window could not be opened. Type or paste the video's location instead."
    return done.stdout.strip()


def whole(p):
    return tuple(int(round(v)) for v in p)


def sample_color(frame, point):
    x, y = int(point[0]), int(point[1])
    patch = frame[max(0, y - 3):y + 4, max(0, x - 3):x + 4]
    h, s, v = np.median(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3), axis=0).astype(int)
    ss.h = (max(0, int(h) - 10), min(179, int(h) + 10))
    ss.s = (max(30, int(s) - 80), 255)
    ss.v = (max(30, int(v) - 90), 255)
    ss.frame_used = True
    checked(3)


# --------------------------------------------------------------- calibration
# What belongs together. Each has its own history, and changing one never touches the others.
CAL_PARTS = {"points": ("points", "inches"), "vertical": ("vertical",), "corners": ("corners", "rect_w", "rect_h")}


def cal_tool():
    """What clicks in the calibration picture set now: "points", "vertical" or "corners"."""
    return "corners" if ss.method == "Angled View" else "vertical" if ss.cal_tool == "Set Vertical" else "points"


def cal_state(part):
    return {k: copy.copy(ss[k]) for k in CAL_PARTS[part]}


def cal_note(part, before):
    """Put a state into the history of its part."""
    ss.undo = {**ss.undo, part: [*ss.undo.get(part, []), before]}
    ss.redo = {**ss.redo, part: []}


def cal_typed(part, key):
    """A real size was typed. What it was before is in the copy that hold_settings() keeps."""
    before = {**cal_state(part), key: ss.safe.get(key)}
    if before[key] != ss[key]:
        cal_note(part, before)


def cal_change(part, new, plain=None):
    """Apply a calibration change that can be undone. `plain` is the frame that was clicked."""
    cal_note(part, cal_state(part))
    ss.update(new)
    ss.carried = False
    if plain is not None:
        ss.cal_ref = vid.small_gray(plain)
        ss.cal_size = plain.shape[1::-1]


def edit_points(name, most, edit, plain):
    """Apply one click or drag to the points as they are now, which may be newer than the browser's."""
    points, i = list(ss[name]), edit["i"]
    if edit.get("remove"):
        if i >= len(points):
            return
        del points[i]
    elif i is not None and i < len(points):
        points[i] = tuple(edit["p"])
    elif len(points) < most:
        points.append(tuple(edit["p"]))
    else:
        return  # all points are there
    cal_change(name, {name: points}, plain)


def cal_step(part, back):
    """Undo, or redo, the last change of one part."""
    source, target = (ss.undo, ss.redo) if back else (ss.redo, ss.undo)
    source, target = dict(source), dict(target)
    *rest, state = source[part]
    source[part], target[part] = rest, [*target.get(part, []), cal_state(part)]
    ss.update(state)
    ss.undo, ss.redo = (source, target) if back else (target, source)


def cal_clear(part):
    cal_change(part, {k: None if k in REAL else [] for k in CAL_PARTS[part]})
    if part != "vertical":
        ss[in_line_key(ss)] = False  # what is clicked next may be something else


def cal_start_over():
    """Remove the points of a picture with another shape. They fit nowhere in this one. Typed sizes stay."""
    ss.update(points=[], vertical=[], corners=[], cal_size=None, cal_ref=None, undo={}, redo={})
    ss[in_line_key(ss)] = False


def split_history(steps, now):
    """History saved by version 2.12 or older, which kept points and vertical together, as one for each part."""
    if not any(k in steps for k in ("Side View", "Angled View")):
        return steps
    out = {}
    for name, parts in (("Side View", ("points", "vertical")), ("Angled View", ("corners",))):
        for part in parts:
            after, kept = now.get(part, []), []
            for state in reversed(steps.get(name, [])):
                if part in state and state[part] != after:
                    kept.insert(0, {part: state[part]})
                    after = state[part]
            out[part] = kept
    return out


# ------------------------------------------------------------------ settings
def rate_of(s):
    return float(s["fps_choice"]) if s["fps_choice"] != "Custom" else float(s["fps_custom"])


def settings_json(s):
    h, w = first_shape(s["video"])
    ref = s["cal_ref"]
    picture = base64.b64encode(cv2.imencode(".jpg", ref, [cv2.IMWRITE_JPEG_QUALITY, 85])[1]).decode() if ref is not None else None
    return json.dumps({"version": 2, "frame_size": [w, h], "capture_fps": rate_of(s), "method": s["method"],
                       "corners": s["corners"], "rectangle_in": [s["rect_w"], s["rect_h"]], "launch_zone": s["zone"],
                       "use_launch_zone": s["use_zone"], "camera_reference": picture,
                       "distance_points": s["points"], "distance_in": s["inches"], "vertical_points": s["vertical"],
                       "reference_in_line": s[in_line_key(s)], "roi": s["roi"], "hue": s["h"], "saturation": s["s"], "value": s["v"], "closing": s["kernel"],
                       "size_range": s["size"], "window_s": s["window"]}, indent=2)


def first_shape(video):
    return round(video.height * video.scale), round(video.width * video.scale)


def _num(v, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise ValueError(f"{v!r} is out of range")
    return v


def _pair(v, low, high, kind):
    a, b = (kind(_num(x, low, high)) for x in v)
    if a > b:
        raise ValueError("range is reversed")
    return a, b


def _box(v, w, h):
    if not v:
        return None
    x0, y0, x1, y1 = (int(_num(x, 0, max(w, h))) for x in v)
    if x1 - x0 < 10 or y1 - y0 < 10 or x1 > w or y1 > h:
        raise ValueError("a saved box is outside the frame")
    return x0, y0, x1, y1


def apply_settings(raw, video):
    """Validate everything first, so a bad file changes nothing. Reads version 1 files too."""
    try:
        d = json.loads(raw)
        new = {"h": _pair(d["hue"], 0, 179, int), "s": _pair(d["saturation"], 0, 255, int),
               "v": _pair(d["value"], 0, 255, int), "kernel": int(_num(d["closing"], 1, 41)) | 1,
               "size": _pair(d["size_range"], 0.2, 3.0, float), "window": float(_num(d["window_s"], 0.03, 0.5)),
               "inches": None if d["distance_in"] is None else float(_num(d["distance_in"], 0.1, 1200)),
               "method": "Angled View" if d.get("method") == "Angled View" else "Side View"}
        new["rect_w"], new["rect_h"] = (None if v is None else float(_num(v, 1, 1200)) for v in d.get("rectangle_in", (None, None)))
        h, w = first_shape(video)
        same_size = d["frame_size"] == [w, h]
        if same_size:
            for key, name, most in (("points", "distance_points", 2), ("vertical", "vertical_points", 2),
                                    ("corners", "corners", 4)):
                new[key] = [(float(_num(x, 0, w)), float(_num(y, 0, h))) for x, y in d.get(name, [])][:most]
            new["roi"], new["zone"] = _box(d["roi"], w, h), _box(d.get("launch_zone"), w, h)
            new["use_zone"] = bool(d.get("use_launch_zone")) and new["zone"] is not None
            new[in_line_key(new)] = d.get("reference_in_line") is True
            new.update(cal_ref=None, undo={}, redo={}, carried=False, cal_size=(w, h))
            if d.get("camera_reference"):
                data = np.frombuffer(base64.b64decode(d["camera_reference"]), np.uint8)
                new["cal_ref"] = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        fps = float(_num(d["capture_fps"], 1, 1000))
        new["fps_choice"] = int(fps) if fps in FPS_CHOICES else "Custom"
        if new["fps_choice"] == "Custom":
            new["fps_custom"] = fps
    except (ValueError, KeyError, TypeError, AttributeError, cv2.error) as e:
        settings_note.error(f"That settings file could not be used ({e}). Nothing was changed.")
        return
    ss.update(new)
    keep_safe()
    if same_size:
        settings_note.success("Settings applied. Reuse the calibration only if the camera has not moved.")
    else:
        settings_note.warning("The frame size differs from the saved one, so only the color, frame rate and fit settings "
                              "were applied. Please calibrate this video.")


# ------------------------------------------------- saving projects and reports
def remember():
    """Keep a plain copy of all current work for the save buttons. They read it when clicked, so no
    fragment has to touch the sidebar."""
    name = settings_name(ss.now)
    previews = {m: ss[f"memo_{m}_previews"] for m in MODES if f"memo_{m}_previews" in ss}
    ss.live.update(
        now=ss.now, separate=dict(ss.separate), extra={k: ss[k] for k in EXTRA if k in ss}, previews=previews,
        own={**ss.own, ss.now: {k: ss[k] for k in OWN if k in ss}},
        settings={**ss.settings, name: {k: ss[k] for k in SHARED if k in ss}})


def work_of(live, mode):
    """Everything about one mode as one dictionary."""
    name = mode if live["separate"].get(mode) else "shared"
    return {**DEFAULTS, **live["extra"], **live["settings"].get(name, {}), **live["own"].get(mode, {})}


def project_file(live):
    keep = {k: live[k] for k in ("now", "separate", "extra", "settings", "previews")}
    keep["own"] = {m: {k: v for k, v in own.items() if k not in NOT_SAVED} for m, own in live["own"].items()}
    return project.save(keep, datetime.datetime.now().isoformat(timespec="minutes"), VERSION)


def take_work():
    """All current work of both modes, to put back later."""
    stash()
    return {"now": ss.now, "own": ss.own, "settings": ss.settings, "separate": ss.separate, "last_setup": ss.get("last_setup"),
            "extra": {k: ss[k] for k in EXTRA if k in ss}, "memos": {k: ss[k] for k in list(ss) if k.startswith("memo_")}}


def put_work(work):
    """Show this work instead of the current one."""
    dynamic = ("memo_", "auto_", "release_", "flight_", "view_", "rejected_", "path_")
    for k in list(ss):
        if k in {*DEFAULTS, *OWN, *SHARED, *EXTRA} or k.startswith(dynamic) or k in (
                "safe", "status", "shown", "note_stale", "geom", "size_check", "size_was", "size_change"):
            del ss[k]
    known = {k: copy.deepcopy(v) for k, v in DEFAULTS.items()}
    known.update({k: v for k, v in work["extra"].items() if k in EXTRA})
    ss.update(known)
    ss.own, ss.last_setup = work["own"], work.get("last_setup")
    ss.settings = {m: {k: v for k, v in s.items() if k in SHARED} for m, s in work["settings"].items()}
    for s in ss.settings.values():
        s.update({k: split_history(s[k], s) for k in ("undo", "redo") if k in s})
    ss.separate = {m: bool(v) for m, v in work["separate"].items() if m in MODES}
    ss.update(work.get("memos", {}))
    restore(work["now"])
    ss.mode = work["now"]
    ss.went = ss.get("went", 0) + 1


def work_in(p):
    """The work in a project file."""
    state = p["state"]
    own = {m: {k: v for k, v in o.items() if k in OWN and k not in NOT_SAVED} for m, o in state["own"].items() if m in MODES}
    for o in own.values():
        o["step"] = 5 if "detections" in o else 1  # start with the results
    return {**state, "own": own, "memos": {f"memo_{m}_previews": made for m, made in state["previews"].items()}}


def use_project(p):
    """Replace all current work with a project's."""
    for owned in [ss.owned] + [own.get("owned", []) for own in ss.own.values()]:
        discard(owned)
    put_work(work_in(p))
    ss.settings_turn = ss.get("settings_turn", 0) + 1  # a settings file still in the sidebar must not be applied on top
    when = datetime.datetime.fromisoformat(p["saved"])
    ss.project_note = ("success", f"Opened **{p['name']}**, saved {when:%B} {when.day}, {when.year}.")


def open_example():
    """Show the example. The user's own work is put aside, and comes back when it is closed."""
    try:
        video = vid.open_video(str(EXAMPLE / "example.mp4"))
        work = work_in(project.load((EXAMPLE / "example.launchlab").read_bytes()))
    except (vid.VideoError, OSError, ValueError, cv2.error) as e:
        ss.open_error = f"**The example could not be opened.** {e}"
        return
    ss.update(open_error=None, project_note=None, project_waiting=None)
    ss.mine = take_work()
    put_work(work)
    attach_video(video)


def close_example():
    work, ss.mine = ss.mine, None
    put_work(work)
    ss.project_note = None


def read_project():
    """Runs when a project file is chosen."""
    chosen = ss.get(f"project_file_{ss.project_turn}")
    if chosen is None:
        return
    if ss.get("mine"):
        close_example()
    ss.project_turn += 1  # empties the button, so that the same file can be opened again
    ss.project_waiting = None
    try:
        p = {**project.load(chosen.getvalue(), online.UNPACKED if ONLINE else project.MOST_BYTES), "name": chosen.name}
        datetime.datetime.fromisoformat(p["saved"])
    except ValueError as e:
        ss.project_note = ("error", str(e))
        return
    if "video" in ss or other_video():
        ss.project_waiting, ss.project_note = p, None
    else:
        use_project(p)


def answer_project(replace):
    p, ss.project_waiting = ss.project_waiting, None
    if replace:
        use_project(p)


def geometry_of(s):
    """The scale from the clicks in `s`, or None if they are not complete or not usable."""
    h, w = first_shape(s["video"])
    if s["cal_size"] and tuple(s["cal_size"]) != (w, h):
        return None
    if s["method"] == "Angled View":
        try:
            return tr.geometry_from_rectangle(s["corners"], s["rect_w"], s["rect_h"]) if len(s["corners"]) == 4 and s["rect_w"] and s["rect_h"] else None
        except ValueError:
            return None
    if len(s["points"]) < 2 or not s["inches"] or np.hypot(*np.subtract(*s["points"])) < 5:
        return None
    upright = len(s["vertical"]) == 2 and np.hypot(*np.subtract(*s["vertical"])) >= 20
    return tr.Geometry(float(np.hypot(*np.subtract(*s["points"]))) / s["inches"], tr.tilt_from_points(*s["vertical"]) if upright else 0.0)


def limits_of(s):
    """The limits of the confidence levels. Fair is never stricter than Good."""
    v = {k: float(s[k]) for k in LIMITS}
    for low, high in (("good_speed", "fair_speed"), ("good_angle", "fair_angle"), ("differ_note", "differ_low")):
        v[high] = max(v[low], v[high])
    return tr.Limits(**v)


def grades_of(shots, s):
    return [shot.grade(s["model"], limits_of(s)) for shot in shots]


def tags_of(shot, excluded, grade):
    """(text, color) of each tag of a shot. The confidence level is always the first."""
    changes = ["Added Back"] * shot.added + ["Excluded"] * (shot.key in excluded)
    return [(grade.level, LEVELS[grade.level])] + [(t, CHANGES[t]) for t in changes]


def reason_of(shot, grade):
    """Why a shot is not Good, or ""."""
    if grade.level == tr.GOOD:
        return ""
    return "; ".join(grade.problems.values()) or shot.note


def spread(values, unit):
    """The standard deviation of some shots, with its percent of the average."""
    amount, percent = tr.spread_text(values.std(ddof=1), values.mean(), len(values), unit)
    return amount if len(values) < 2 else f"{amount} ({percent})"


def shared_problems(shots, grades, capture_fps, window):
    """{kind: message} for what more than half of the measured shots have in common, with the likely cause."""
    measured = [(n, s, g) for n, (s, g) in enumerate(zip(shots, grades), 1) if s.early]
    out = {}
    for kind in dict.fromkeys(k for _, _, g in measured for k in (*g.problems, *g.notes)):
        hit = [(s, {**g.notes, **g.problems}[kind]) for _, s, g in measured if kind in g.problems or kind in g.notes]
        if len(hit) < 2 or len(hit) <= len(measured) / 2:
            continue
        who = f"{len(hit)} of {len(measured)} measured shots"
        slow = f"At {capture_fps:g} fps, the ball moves far between frames. Film at 120 or 240 fps."
        if kind == "points":
            text = f"**Few points in {who}.** " + (slow if capture_fps < 100 else "Keep more of the flight in the picture.")
        elif kind == "extended":
            text = (f"**The early window was extended a little in {who}**, by up to {max(s.extended for s, _ in hit):.2f} s, to use "
                    f"more points. {slow if capture_fps < 100 else ''}")
        elif kind == "blur":
            text = f"**Motion blur in {who}.** Use brighter light and a faster shutter."
        elif kind == "scatter":
            text = (f"**The points do not follow a smooth curve in {who}.** The mask may catch only part of the ball, or the camera "
                    "moved. Check the mask in step 3.")
        elif kind == "size":
            wide = np.median([s.size_in for s, _ in hit])
            near = wide > tr.BALL_IN
            text = (f"**The ball looks {wide:.1f} in wide instead of {tr.BALL_IN} in {who}**, so speeds may read about "
                    f"{abs(wide / tr.BALL_IN / tr.LOOKS - 1):.0%} too {'high' if near else 'low'}. Most likely the reference object in "
                    f"step 2 was in the wrong place: {'Farther from' if near else 'Closer to'} the camera than the balls fly. Hold it where they fly."
                    + ("" if near else " A mask in step 3 that cuts off the ball's edge can also cause this."))
        elif kind == "differ":
            up = sum(s.differ > 0 for s, _ in hit)
            same = up in (0, len(hit))
            text = f"**The two fits disagree on speed in {who}.** " + (
                f"The whole-flight fit is {'higher' if up else 'lower'} every time, which points to one shared cause, not chance: "
                "The camera moved, the balls fly toward or away from it, or the scale or frame rate is off. A Drop Test checks the last two."
                if same else f"The whole-flight fit is higher in {up} and lower in {len(hit) - up}. The balls probably curve with spin, "
                "or fly toward or away from the camera.")
        else:
            text = f"**In {who}:** {hit[0][1]}."
        out[kind] = text.strip()
    return out


def shot_table(shots, grades, excluded, include_low, model, hide=()):
    """Every shot. `hide` has the kinds of problems that are explained elsewhere."""
    fits, levels = [s.fit(model) for s in shots], [g.level for g in grades]
    words = lambda found: "; ".join(t for k, t in found.items() if k not in hide)
    return pd.DataFrame({
        "Shot": range(1, len(shots) + 1),
        "Included": [s.key not in excluded and level != tr.NEEDS_REVIEW and (include_low or level != tr.LOW)
                     for s, level in zip(shots, levels)],
        "Confidence": levels,
        "Launch angle (°)": [f.angle if f else np.nan for f in fits],
        "± Angle (°)": [f.angle_err if f else np.nan for f in fits],
        "Exit speed (ft/s)": [f.speed if f else np.nan for f in fits],
        "± Speed (ft/s)": [f.speed_err if f else np.nan for f in fits],
        "Tracked frames": [len(s.t) for s in shots],
        "Fit error (in)": [f.rms_in if f else np.nan for f in fits],
        "First clear frame": [int(s.frames[0]) + 1 for s in shots],
        "Joined": ["Check" if s.unsure_joins else "Clear" if s.joins else "Seen again" if s.came_back else "" for s in shots],
        "Fit": ["" if s.early is None else MODELS["drag" if model == "drag" and s.drag else "early"] for s in shots],
        "Warnings": [(words(g.problems) or "See the message above about several shots") if g.level == tr.LOW else
                     s.note or ("; ".join(g.problems.values()) if g.level == tr.NEEDS_REVIEW else "")
                     for s, g in zip(shots, grades)],
        "Notes": ["; ".join(filter(None, ["Added back by you" if s.added else "", words(g.problems) if g.level == tr.FAIR else "",
                                          words(g.notes)])) for s, g in zip(shots, grades)],
        "Tags": [", ".join(t for t, _ in tags_of(s, excluded, g)[1:]) for s, g in zip(shots, grades)],
    })


# The columns of the Shot Table tab: name on the page, name in shot_table, kind, help.
SHOWN = (("Shot", "Shot", "num", ""),
         ("Confidence", "Confidence", "", "How accurate the measurement is. It never decides whether something is a shot. The reason is under "
          "Warnings or Notes, and on the tag of the shot in step 6."),
         ("Tags", "Tags", "", "What you changed."), ("Included", "Included", "", "Whether the shot is part of the averages."),
         ("Launch Angle", "Launch angle (°)", "num", tr.ERROR_HELP), ("Exit Speed", "Exit speed (ft/s)", "num", tr.ERROR_HELP),
         ("Points", "Tracked frames", "num", "Clear sightings of the ball in flight."),
         ("Fit Error (in)", "Fit error (in)", "num", "Typical distance between the tracked ball and the fitted curve."),
         ("First Clear Frame", "First clear frame", "num", ""),
         ("Joined", "Joined", "", "“Check” marks shots connected from separate pieces. “Seen again” means that the ball was lost and found "
          "again, and only the launch is measured."),
         ("Fit", "Fit", "", ""), ("Warnings", "Warnings", "long", ""), ("Notes", "Notes", "long", ""))


def draw_shot_table(table, tags):
    """The Shot Table tab. `tags` are the same ones that the list in step 6 shows."""
    def cell(name, row, found):
        value = row[name]
        if name in ("Confidence", "Tags"):
            own = found[:1] if name == "Confidence" else found[1:]
            order = list(LEVELS).index(value) if name == "Confidence" else value or None
            return {"tags": own, "sort": order}
        if value != value or value == "":
            return {"text": "–" if name != "Joined" and value != value else "", "sort": None}
        words = (tr.angle_text(value, row["± Angle (°)"]) if name == "Launch angle (°)" else tr.speed_text(value, row["± Speed (ft/s)"])
                 if name == "Exit speed (ft/s)" else f"{value:.2f}" if name == "Fit error (in)" else
                 ("Yes" if value else "No") if name == "Included" else str(value))
        return {"text": words, "sort": value if isinstance(value, str) else float(value)}

    review.shot_table("shot_table", [{"name": n, "kind": kind, "help": words} for n, _, kind, words in SHOWN],
                      [[cell(name, row, found) for _, name, _, _ in SHOWN] for row, found in zip(table.to_dict("records"), tags)])


def count_problem(want, count):
    if not want or count == want:
        return None
    return (f"**You launched {want} ball{'' if want == 1 else 's'}, but {count} {'is' if count == 1 else 'are'} counted.** "
            + ("Look in the Rejected tab of step 5 for missed shots, and check in step 6 that no two shots were joined into one." if count < want else
               "Look for bounces or stray balls counted as shots, and exclude them in step 6. A launch zone can prevent this."))


def in_line_key(s):
    return "rectangle_ok" if s["method"] == "Angled View" else "ruler_ok"


def place_problem(s):
    """A warning if the user has not confirmed where the reference object was."""
    if s[in_line_key(s)]:
        return None
    return ("**The reference object's place is not confirmed.** If it was closer to the camera than the ball's path, or farther away, all speeds "
            "are wrong. If it was in line, check its box in step 4.")


def camera_problem(ref, stills, ppi):
    """What moved between the calibration picture and the rest of the clip: a warning, or None. "" if it cannot be told."""
    shifts = [vid.camera_shift(ref, image) for image in stills.images]
    moved = [(f, d) for f, d in zip(stills.frames, shifts) if d is not None and d > MOVED_PX]
    if len(moved) > 1 or (moved and moved[-1][0] == stills.frames[-1]):
        most = max(d for _, d in moved)
        how = "The view changes completely" if np.isinf(most) else f"The background shifts by up to {most / ppi:.1f} in"
        return (f"**The camera moved after calibration.** {how}, first noticed near frame {moved[0][0] + 1}. Shots "
                "after that may be wrong. Steady the phone and film again, or calibrate on a later frame.")
    return "" if all(d is None for d in shifts) else None


def tracked_size(detections, capture_fps, geom):
    apart = max(1, round(0.02 * capture_fps))
    parts = [tr.moving_blobs(a, b) for a, b in zip(detections, detections[apart:])]
    return tr.size_check(np.concatenate([p for p in parts if len(p)] or [np.empty((0, tr.COLUMNS))]), geom)


def shots_key(s, geom, capture_fps):
    """Everything that decides which shots are found, and their fits."""
    edits = repr(sorted((k, e.get("release"), e.get("last"), sorted(e.get("deleted", ()))) for k, e in s["edits"].items()))
    return ((s["detect_key"], capture_fps, s["timing"], geom, s["size"], s["split"]), s["window"], edits, s["min_travel"],
            s["min_speed"], s["zone"] if s["use_zone"] else None, tuple(s["added"]))


def report_launch(s, geom, capture_fps):
    """The shots of the Launch Analyzer video, worked out exactly as on the page."""
    video, key = s["video"], s["detect_key"]
    timing = vid.frame_times(video, capture_fps, s["timing"])
    h, w = first_shape(video)
    slot, wanted = f"memo_{LAUNCH}_shots", shots_key(s, geom, capture_fps)
    if ss.get(slot, (None,))[0] != wanted:  # the page has usually done this slow step already
        tracks = tr.link_tracks(s["detections"], timing.t, geom, s["size"], key[4] or (0, 0, w, h), s["split"])
        ss[slot] = (wanted, tr.sort_tracks(tracks, timing.t, geom, s["window"], s["edits"], s["min_travel"], s["min_speed"],
                                           s["zone"] if s["use_zone"] else None, s["added"]))
    shots, rejected = ss[slot][1]
    if not shots:
        return None
    grades = grades_of(shots, s)
    shared = shared_problems(shots, grades, capture_fps, s["window"])
    table = shot_table(shots, grades, s["excluded"], s["include_low"], s["model"], shared)
    used, rows = table[table["Included"]], []
    for shot, (_, row) in zip(shots, table.iterrows()):
        out = shot.key in s["excluded"]
        rows.append({
            "shot": row["Shot"], "label": row["Confidence"], "included": "Yes" if row["Included"] else "No",
            "angle": None if shot.early is None else row["Launch angle (°)"],
            "speed": None if shot.early is None else row["Exit speed (ft/s)"], "points": row["Tracked frames"],
            "angle_err": row["± Angle (°)"], "speed_err": row["± Speed (ft/s)"],
            "error": None if shot.early is None else row["Fit error (in)"], "frame": row["First clear frame"],
            "notes": "; ".join((["Excluded by you"] if out else []) + (["Joined from pieces, check"] if shot.unsure_joins else ["Joined from pieces"] if shot.joins else [])
                               + [row[k] for k in ("Warnings", "Notes") if row[k]]),
            "curve": shot.curve(s["model"]), "path": shot.xy})
    count = sum(k.key not in s["excluded"] for k in shots)
    now = (s["file_id"], *zip(s["h"], s["s"], s["v"]), s["kernel"], s["roi"])
    stills = s.get("stills")
    notes = [count_problem(s["n_launched"], count), place_problem(s),
             camera_problem(s["cal_ref"], stills, geom.ppi) if s["cal_ref"] is not None and stills is not None else None,
             "The color or region settings changed after tracking. Track again to update these results." if now != key else None,
             *timing.warnings, *shared.values()]
    seen, known = [], s.get("found")
    if known and known["of"] == settings_of(s, REPORTED):  # what the page shows, with what was marked as checked
        notes, seen = ([f"{i['title']}. {i['words']}" for i in known["list"] if i["marked"] == marked and (i["affects"] or not marked)] for marked in (False, True))
    angles, speeds = used["Launch angle (°)"], used["Exit speed (ft/s)"]
    return {
        "checked": seen, "shots": rows, "n_used": len(used), "count": count, "angle": (angles.mean(), angles.std(ddof=1)),
        "speed": (speeds.mean(), speeds.std(ddof=1)), "notes": [n.replace("**", "") for n in notes if n],
        "rule": ("Low Confidence shots are included. " if s["include_low"] else "Low Confidence shots are left out. ")
        + f"{len(rejected)} other track{' was' if len(rejected) == 1 else 's were'} rejected.",
        "curve_note": "Lines: " + ("Drag model over the whole flight." if s["model"] == "drag" else "Fit over the early window.")}


def report_setup(s, geom, capture_fps):
    """Name and value pairs about the calibration and the ball size."""
    video = s["video"]
    full, angled = 1 / video.scale, s["method"] == "Angled View"
    box = lambda b: "None" if not b else f"{b[0] * full:.0f}, {b[1] * full:.0f} to {b[2] * full:.0f}, {b[3] * full:.0f} px"
    rows = [("Method", s["method"]),
            ("Reference Object", f"{s['rect_w']:g} × {s['rect_h']:g} in" if angled else f"{s['inches']:g} in between the points"),
            ("In Line With the Path", "Confirmed" if s[in_line_key(s)] else "Not confirmed"),
            ("Scale", f"{geom.ppi * full:.2f} pixels per inch" + (" at the reference object's center" if angled else "")),
            ("Camera Tilt", "Included in the calibration" if angled else f"{abs(geom.tilt):.1f}°, corrected" if geom.tilt else "Not set"),
            ("Capture Rate", f"{capture_fps:g} fps"), ("Video", video_facts(video))]
    check, last = None, s.get("size_last")
    now = (s["file_id"], *zip(s["h"], s["s"], s["v"]), s["kernel"], s["roi"])
    if s.get("detect_key") == now:
        check = tracked_size(s["detections"], capture_fps, geom)
    elif last and last[0] == (*now, geom, capture_fps):
        check = last[1]
    if check:
        rows += [("Ball Size, Measured", f"{check.inches:.2f} in"), ("Ball Size, Expected", f"{tr.BALL_IN:.2f} in"),
                 ("Difference", f"{round(check.error, 3) + 0.0:+.1%}, {size_status(check).lower()}"),
                 ("Ball in Pixels", f"{check.px * full:.1f} px"), ("Pixels per Inch", f"{check.ppi * full:.2f} at the ball"),
                 ("Ball Sightings", f"{check.count}{' blurred' if check.blurred else ' clear'}")]
    else:
        rows.append(("Ball Size", "Not measured"))
    rows += [("Hue", f"{s['h'][0]} to {s['h'][1]}"), ("Saturation", f"{s['s'][0]} to {s['s'][1]}"),
             ("Brightness", f"{s['v'][0]} to {s['v'][1]}"), ("Closing Size", f"{s['kernel']} px"), ("Search Region", box(s["roi"])),
             ("Launch Zone", box(s["zone"]) if s["use_zone"] else "Not used"), ("Results Use", MODELS[s["model"]]),
             ("Early Window", f"{s['window']:.2f} s")]
    return rows


def report_file(live):
    """The PDF. Both report buttons call this, in either mode, so they always make the same report."""
    s = work_of(live, LAUNCH)
    geom = geometry_of(s) if "video" in s else None
    setup = (rate_of(s), geom) if geom else None
    launch = report_launch(s, geom, setup[0]) if geom and "detections" in s else None
    d, drop = live["extra"].get("drop_result"), None
    if d:
        apart = bool(live["separate"].get(LAUNCH) or live["separate"].get(DROP))
        stale = setup is not None and setup != d["setup"]
        words = ("Its frame rate or calibration differs from the launch video's" + (", which uses separate settings." if apart else
                 ", so the drop test needs to be redone.")) if stale else ""
        fall = d.get("drop")
        drop = {"g": d["g"], "off": d["off"], "name": d["name"], "words": words + (
            f" Fit error {fall.rms_in:.2f} in over {int((fall.t >= fall.release).sum())} points." if fall else "")}
        known = live["own"].get(DROP, {}).get("found")
        if known and live["own"][DROP].get("video_name") == d["name"]:
            if seen := [i["title"] for i in known["list"] if i["marked"] and i["affects"]]:
                drop["words"] += f" Marked as checked, but may still affect this result: {'; '.join(seen)}."
        if fall:
            drop.update(t=fall.t, fall=fall.fall, model=fall.model)
    rows = report_setup(s, geom, setup[0]) if geom else None
    if not launch and drop:  # only a drop test was done: show the calibration it used
        w = work_of(live, DROP)
        g = geometry_of(w) if "video" in w else None
        rows = report_setup(w, g, rate_of(w)) if g else rows
    if not launch and not drop:
        raise ValueError("There are no results to report.")
    today = datetime.date.today()
    date = f"{today:%B} {today.day}, {today.year}"
    name = s["video_name"] if launch else d["name"]
    return report.build({"date": date, "line": f"{date}  ·  Video: {name}", "launch": launch, "setup": rows, "drop": drop})


def file_stem(mode=LAUNCH):
    """A file name made from the video's name."""
    names = {m: ss.live.get("own", {}).get(m, {}).get("video_name") for m in MODES}
    name = names[mode] or names[LAUNCH] or names[DROP] or (ss.get("drop_result") or {}).get("name") or "launchlab"
    return os.path.splitext(name)[0]


def report_reason():
    """Why there is no report to save yet, or None."""
    launch = ss.live["own"].get(LAUNCH, {})
    return None if launch.get("analyzed") or ss.live["extra"].get("drop_result") else "Analyze a video first."


def save_button(key, words, reason):
    """A button that asks for a file. The click is only noted here, and give_file() answers it at the end of a run. So a
    click still counts if it interrupts a redraw. (Streamlit can drop such clicks on buttons in a fragment.)"""
    st.button(words, key=key, width="stretch", disabled=bool(reason), on_click=ss.update, kwargs={"save_asked": key})
    if reason:
        st.caption(reason)
    save_spots[key] = st.container(key=f"spot_{key}")


def report_button(key):
    """The same report from both places."""
    save_button(key, "Save Report (PDF)", report_reason())


def give_file():
    """Make the file that was asked for and send it to the browser."""
    live, key = ss.live, ss.get("save_asked")
    if key in save_spots:
        with save_spots[key]:
            try:
                with st.spinner("Preparing the file…"):
                    if key == "save_project":
                        made = project_file(live), f"{file_stem(ss.now)}.launchlab", "application/zip"
                    elif key == "save_settings":
                        made = settings_json(work_of(live, live["now"])).encode(), "launchlab_settings.json", "application/json"
                    else:
                        made = report_file(live), f"{file_stem()}_report.pdf", "application/pdf"
                ss.download = (key, *made, os.urandom(8).hex(), time.time())
            except Exception as e:  # anything else would only show a red code listing
                st.error(f"**The file could not be made.** {e}")
        ss.save_asked = None
    if ss.get("download"):
        key, *file, token, when = ss.download
        if time.time() - when > 30:
            ss.download = None
        elif key in save_spots:  # sent again if the page redraws at once; the browser takes each token only once
            with save_spots[key]:
                start_download(key, *file, token)


def row(place, key, about):
    """One line of the Save & Open section: a button, and a question mark that explains it."""
    line = place.container(key=f"line_{key}", horizontal=True, vertical_alignment="top", gap="small")
    button = line.container(key=f"button_{key}", gap="xsmall")
    line.container(key=f"help_{key}", width="content").markdown("", help=about, width="content")
    return button


def draw_save_buttons():
    """Fill in the save buttons, at the very end of each run of the whole page."""
    with project_line:
        save_button("save_project", "Save Project",
                    "This is the example. Close it to save your own work." if example else
                    None if any("video" in own for own in ss.live["own"].values()) else "Open a video first.")
    with report_line:
        report_button("save_report")
    with settings_line:
        save_button("save_settings", "Save Settings", "This is the example." if example else None if "video" in ss else "Open a video first.")


# -------------------------------------------------------------------- charts
def style(fig, xtitle, ytitle, height=340):
    fig.update_layout(template="none", height=height, margin=dict(l=58, r=10, t=10, b=54), showlegend=False, hovermode="closest",
                      paper_bgcolor=CLEAR, plot_bgcolor=CLEAR,
                      font=dict(family="system-ui, -apple-system, sans-serif", size=13))
    axis = dict(gridcolor=GRID, linecolor=NEUTRAL, zeroline=False)
    fig.update_xaxes(title=dict(text=xtitle, font_size=14), **axis)
    fig.update_yaxes(title=dict(text=ytitle, font_size=14), **axis)
    return fig


OPEN_HINT = "<br><b>Click to review</b>"


def per_shot_chart(numbers, values, errors, levels, unit, name, axis):
    """Every shot of the averages by its number, with the average and one standard deviation around it."""
    values = np.asarray(values, float)
    mean = values.mean()
    with_error = tr.angle_text if unit == "°" else tr.speed_text
    fig = go.Figure()
    for low, words in ((False, "Shot"), (True, tr.LOW)):
        rows = [r for r in zip(numbers, values.tolist(), errors, levels) if (r[3] == tr.LOW) == low]
        if rows:
            fig.add_scatter(x=[r[0] for r in rows], y=[r[1] for r in rows], mode="markers", name=words, customdata=[(with_error(r[1], r[2]), r[3]) for r in rows],
                            marker=dict(size=11 if len(values) <= 40 else 8, color=CLEAR if low else POLLEN, line=dict(color=AMBER, width=2 if len(values) <= 40 else 1.5)),
                            hovertemplate=f"<b>Shot %{{x}}</b><br>{name}: %{{customdata[0]}}<br>"
                                          "Confidence: %{customdata[1]}" + OPEN_HINT + "<extra></extra>", meta="x")
    if len(values) > 1:
        sd = values.std(ddof=1)
        fig.add_hrect(y0=mean - sd, y1=mean + sd, fillcolor=POLLEN, opacity=0.16, line_width=0, layer="below",
                      showlegend=True, name="± 1 Standard Deviation")
    fig.add_hline(y=mean, line=dict(color=NEUTRAL, width=1.5, dash="6px,4px"), showlegend=True, name=f"Average: {mean:.1f}{unit}")
    style(fig, "Shot Number", f"{name} ({axis})", 316)
    fig.update_xaxes(type="linear", tickmode="linear", tick0=0, dtick=10, tickangle=0)
    fig.update_layout(margin=dict(l=58, r=10, t=10, b=45))
    sd = values.std(ddof=1) if len(values) > 1 else 0
    _, _, low, high = review.limits_of([0], [*values, mean - sd, mean + sd], 0.12)
    return fig, [min(numbers) - 0.6, max(numbers) + 0.6, low, high]


def trajectory_chart(shots, numbers, selected, model):
    """The selected shot in full, over the early part of the others."""
    fig, shot = go.Figure(), shots[selected - 1]
    others = [n for n in numbers if n != selected and shots[n - 1].early]
    hover = "<br>%{x:.2f} ft across<br>%{y:.2f} ft up" + OPEN_HINT + "<extra></extra>"

    def line(path, name, words, number, **look):
        fig.add_scatter(x=path[:, 0], y=path[:, 1], mode="lines", name=name, line=look, hovertemplate=words + hover, meta=number)

    for n in others:
        line(shots[n - 1].curve("early"), "Other Shots", f"Shot {n}, early window", n, color=NEUTRAL, width=1.5)
        fig.data[-1].update(showlegend=n == others[0], legendgroup="others")
    many = len(shot.t) > 25
    fig.add_scatter(x=shot.xy[:, 0], y=shot.xy[:, 1], mode="markers", customdata=shot.t * 1000, name="Tracked Points", meta=selected,
                    marker=dict(size=7 if many else 8, color=POLLEN, line=dict(color=AMBER, width=1 if many else 1.5)),
                    hovertemplate=f"Shot {selected}, tracked<br>%{{customdata:.0f}} ms" + hover)
    full = shot.full_flight
    if full is not None:
        whole = model == "drag"  # then both lines are the same one
        if not whole:
            line(full, "Full Flight", f"Shot {selected}, full flight", selected, color=review.INK, width=1.3, dash="6px,4px")
        line(shot.curve(model), "Full Flight, Used for Speed and Angle" if whole else "Used for Speed and Angle",
             f"Shot {selected}, used for speed and angle", selected, color=AMBER, width=3)
    style(fig, "Distance from first clear point (ft)", "Height (ft)", 450)
    everything = np.array([[x, y] for d in fig.data for x, y in zip(d.x, d.y)], float)
    return fig, review.limits_of(*everything.T)


def drop_chart(d):
    fig = go.Figure()
    fig.add_scatter(x=d.t, y=d.fall, mode="markers", marker=dict(size=8, color=POLLEN, line=dict(color=AMBER, width=1.5)),
                    hovertemplate="%{x:.3f} s<br>%{y:.2f} ft fallen<extra></extra>")
    fig.add_scatter(x=d.t, y=d.model, mode="lines", line=dict(color=AMBER, width=2), hoverinfo="skip")
    return style(fig, "Time (s)", "Distance fallen (ft)", 380), review.limits_of([*d.t], [*d.fall, *d.model])


# ------------------------------------------------------------------- overlay
def crop_box(points, shape, margin=60):
    """Region around the track, at least a third of the frame wide."""
    h, w = shape[:2]
    lo, hi = points.min(0) - margin, points.max(0) + margin
    mid, half = (lo + hi) / 2, np.maximum((hi - lo) / 2, [w / 6, h / 6])
    x0, y0 = np.maximum(mid - half, 0).astype(int)
    x1, y1 = np.minimum(mid + half, [w, h]).astype(int)
    return x0, y0, x1, y1


def draw_shot(frame, shot, model, geom, deleted, box, upto=None, asked=None):
    """Cropped, enlarged frame with the tracked points and fitted curve. `asked` is the frame of a point to mark."""
    x0, y0, x1, y1 = box
    zoom = min(3.0, 1280 / max(x1 - x0, y1 - y0))
    yellow = cv_color("yellow-solid")
    img = cv2.resize(frame[y0:y1, x0:x1], None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)

    def place(p):
        return tuple(int(round(v)) for v in (np.asarray(p) - [x0, y0]) * zoom)

    curve = np.array([place(p) for p in shot.curve_px(geom, model) if np.isfinite(p).all()], np.int32)
    cv2.polylines(img, [curve], False, CV_INK, 5, cv2.LINE_AA)
    cv2.polylines(img, [curve], False, yellow, 2, cv2.LINE_AA)
    fit = shot.fit(model)
    used = set(shot.frames[:len(fit.used)][fit.used].tolist()) if fit else set(shot.frames.tolist())
    for f, b in zip(shot.track.frames, shot.track.blobs):
        if b[tr.EDGE] == 1 or (upto is not None and f > upto):
            continue
        p = place(b[:2])
        if f in deleted:
            cv2.drawMarker(img, p, cv_color("red-mark"), cv2.MARKER_TILTED_CROSS, 12, 2, cv2.LINE_AA)
        elif f in used:
            cv2.circle(img, p, 5, CV_INK, -1, cv2.LINE_AA)
            cv2.circle(img, p, 4, CV_WHITE, -1, cv2.LINE_AA)
        else:
            cv2.circle(img, p, 4, CV_INK, 4, cv2.LINE_AA)
            cv2.circle(img, p, 4, yellow if shot.in_flight(f) else CV_GRAY, 2, cv2.LINE_AA)
        if f == asked:
            cv2.circle(img, p, 10, CV_INK, 4, cv2.LINE_AA)
            cv2.circle(img, p, 10, yellow, 2, cv2.LINE_AA)
    cv2.circle(img, place(shot.origin), 11, CV_WHITE, 2, cv2.LINE_AA)
    return img, zoom


# ===================================================================== page
with st.sidebar:
    example = bool(ss.get("mine"))  # the example is open, and the user's own work waits
    mode = st.radio("Mode", MODES, key="mode", on_change=switch_mode, disabled=example,
                    help="Launch Analyzer measures shots. Drop Test checks your setup: Film a ball dropped from rest, and the "
                         "app compares its acceleration with gravity. Each mode keeps its own video and results.")
    st.subheader("Save & Open")
    ss.setdefault("live", {})
    ss.setdefault("project_turn", 0)
    ss.setdefault("settings_turn", 0)
    side = st.container(gap="small")
    project_line = row(side, "save_project", "Saves everything in one file, for both modes: Settings, calibration, launch zone, "
                       "tracked points, shots, your changes and results. The videos are not in it, only their names and details.")
    row(side, "open_project", "Opens a file made with Save Project and shows its results right away. The app asks for the video "
        "only when a picture or new tracking needs it. This replaces your current work in both modes.").file_uploader(
        "Open Project", type="launchlab", max_upload_size=online.PROJECT_MB if ONLINE else None, key=f"project_file_{ss.project_turn}", on_change=read_project, label_visibility="collapsed")
    if ss.get("project_waiting"):
        side.warning(f"**Replace your current work?** Opening {ss.project_waiting['name']} closes the videos and results that are "
                     "open now. Save your project first if you want to keep them.")
        side.button("Replace and Open", type="primary", width="stretch", on_click=answer_project, args=(True,))
        side.button("Keep Current Work", width="stretch", on_click=answer_project, args=(False,))
    if ss.get("project_note"):
        getattr(side, ss.project_note[0])(ss.project_note[1])
    report_line = row(side, "save_report", "Saves a PDF for printing or sharing: Averages, charts, every shot, the calibration, the "
                      "ball size check and the latest drop test. It is the same report in both modes.")
    with side.container(border=True, key="settings_group", gap="small"):
        st.markdown("Settings Only")
        settings_line = row(st, "save_settings", "Saves only this mode's calibration, color, boxes, frame rate and fit settings, to use "
                            "with another video. No tracking or results.")
        loaded = row(st, "load_settings", "Restores the calibration, color, boxes and frame rate from a settings file, old ones "
                     "included. Only reuse a calibration if the camera has not moved.").file_uploader(
            "Load Settings", type="json", key=f"settings_file_{ss.settings_turn}", label_visibility="collapsed", disabled=example)
        loaded = None if example else loaded
        reapply = loaded is not None and st.button("Apply Settings Again", width="stretch")
        settings_note = st.container()
        if loaded and "video" not in ss:
            settings_note.caption("These settings will be applied once a video is open.")
drop_mode = mode == DROP
titles, heads, notes, status, issues = STEPS[mode], {}, {}, {1: "current"}, []
# What this run of the page still has to do. "ready": the first step is complete. "setup": what steps 2 and 3
# found to check. "look", "search": slow work for the end. "again": the whole page has to be drawn again.
run = {"whole_page": True, "ready": False, "setup": [], "in_setup": False, "look": False, "search": None, "again": False}
shots = []
ss.step = min(ss.step, len(titles))

with st.container(key="top", gap="small"):
    st.html('<div class="brand"><h1>Pollen LaunchLab</h1><p>Wiffle Ball Launch Analyzer</p><p class="purpose">Film your robot\'s launcher and measure '
            'how fast, at what angle, and how consistently it shoots.</p></div>')
    with st.container(horizontal=True, vertical_alignment="center"):
        st.html(f'<div class="now"><b>{mode}</b> · ' + (f'Current Video: <b>{html.escape(ss.video_name)}</b>'
                                                        if "video" in ss else "No video open yet") + "</div>", width="stretch")
        st.toggle("Show All Steps", key="show_all", help="Off: One step at a time. On: All steps on one page.")
    if example:
        told, closer = st.columns([5, 1.35], gap="small", vertical_alignment="center")
        told.info("**This is an example.** Its video is drawn by a computer. Click through the steps and try anything: Your own work is not changed.")
        closer.button("Close Example", key="close_example", on_click=close_example, width="stretch")
strip = st.container(key="strip", horizontal=True)
with strip:
    if example:
        st.html('<span class="tag yellow">Example</span>', width="content")
    for n, title in enumerate(titles, 1):
        st.button(f"{n}\\. {title}", key=f"go_{n}", type="tertiary", on_click=go_to, args=(n,))
look = st.empty()  # drawn at once as it last was, so that the page below never jumps while it is redrawn
run["ready"] = "video" in ss and not ss.same_place
look.html(step_look(ss.get("status", {1: ("current", "")})))
review.scroll_to("scroll_to_step", ss.step, ss.get("went", 0), ss.get("aim") or {})
note_slot = st.empty()
working = st.container(key="working")  # says what the app is doing, whichever step is on the screen
page = st.container()  # cards are always placed here, even when drawn from inside another card
bottom = st.container(key="nav", horizontal=True)


def drop_note(capture_fps=None, geom=None):
    """The latest drop test result, and whether it still applies to this video's settings."""
    d = ss.get("drop_result")
    if drop_mode or not d:
        return
    text = (f"**Latest drop test:** {d['g']:.1f} ft/s², {round(d['off'], 3) + 0.0:+.1%} from gravity "
            f"({'pass' if abs(d['off']) <= 0.05 else 'more than 5% off'}). Video: {d['name']}.")
    if capture_fps:
        ss.note_stale = (capture_fps, geom) != d["setup"]
    if ss.get("note_stale") and "video" in ss:
        note_slot.info(text + " **The frame rate or calibration is different now, so the drop test needs to be redone.**")
    else:
        note_slot.caption(text)


drop_note()


def film_guide():
    """How to film, with a picture."""
    a, b = st.columns([6, 5], gap="medium", vertical_alignment="center")
    first = ("Fit the whole fall in view, 4 feet or more, and let go of the ball without a push." if drop_mode else
             "Fit the launcher and the whole arc in view.")
    a.html('<div class="film"><ul>' + "".join(f"<li><span>{t}</span></li>" for t in (
        "Put the camera on a tripod, facing the side of the ball's path.", first, "Film at 240 fps if you can.",
        "Hold a reference object in line with the ball's path for a few seconds, then take it away.", "Don't move the camera.")) + "</ul></div>")
    with b:
        review.drawing("film_picture", film_picture(drop_mode))


def film_picture(drop):
    """The camera on its tripod, and in front of it the ball's path with the reference object."""
    ball = lambda x, y: f'<circle cx="{x}" cy="{y}" r="5" style="fill: var(--yellow-solid); stroke: var(--yellow-text)"/>'
    if drop:
        path = '<path class="line" d="M180 24 V128" stroke-width="2" stroke-dasharray="6 5"/><path class="line" d="M174 120 L180 129 L186 120" stroke-width="2"/>'
        things_ = path + ball(180, 24) + ball(180, 60) + ball(180, 100) + '<text class="ink" x="192" y="40">Ball falls</text>'
        bar = '<rect class="paper" x="232" y="50" width="11" height="76" rx="1.5" stroke-width="1.5"/>' + "".join(
            f'<path d="M232 {y} h5" stroke="currentColor"/>' for y in range(58, 124, 8)) + '<text class="ink" x="250" y="92">Reference object</text>'
    else:
        path = '<path class="line" d="M62 86 Q170 -36 292 124" stroke-width="2" stroke-dasharray="6 5"/>'
        things_ = path + ball(110, 45) + ball(172, 26) + ball(240, 60) + (
            '<path class="ink" d="M34 108 h38 v20 h-38 z"/><path class="ink" d="M40 106 L58 80 L68 87 L52 110 z"/><text class="ink" x="28" y="146">Launcher</text>'
            '<text class="ink" x="250" y="48">Ball\'s path</text>')
        bar = '<rect class="paper" x="136" y="78" width="80" height="11" rx="1.5" stroke-width="1.5"/>' + "".join(
            f'<path d="M{x} 78 v5" stroke="currentColor"/>' for x in range(144, 214, 8)) + '<text class="ink" x="133" y="106">Reference object</text>'
    camera = ('<path class="ink" d="M180 158 L22 12 H338 Z" opacity=".06"/><path class="line" d="M8 129 H352" stroke-width="1.5"/>'
              '<path d="M180 172 L160 212 M180 172 L200 212 M180 172 V212" stroke="currentColor" stroke-width="3" fill="none"/>'
              '<rect class="ink" x="163" y="150" width="34" height="23" rx="4"/><rect class="ink" x="172" y="145" width="16" height="7" rx="2"/>'
              '<text class="ink" x="206" y="172">Camera on a tripod</text>')
    return ('<div class="scene" style="color: var(--ink)"><svg role="img" aria-label="A camera on a tripod faces the side of the ball\'s path. The reference object '
            f'is in line with the path." viewBox="0 0 360 218" font-family="system-ui, sans-serif" font-size="12.5">{camera}{things_}{bar}</svg></div>')


# 1 ------------------------------------------------------------------- video
with card(1):
    if "video" not in ss:
        st.html('<div class="three"><span><b>1.</b>Film from the side.</span><span><b>2.</b>Set the scale and ball color.</span>'
                '<span><b>3.</b>Get your results.</span></div>')
    left, right = st.columns([5, 2], gap="medium")
    with left:
        turn, upload = ss.setdefault("upload_turn", 0), None  # a new key empties the uploader, which frees its memory
        if example:
            st.write("This step is where you open a video.")
        else:
            box = st.container(key="video_upload")
            upload = box.file_uploader(("Replace Video" if ss.video.path else "Open the Project's Video") if "video" in ss else "Video", type=VIDEO_TYPES,
                                      key=f"upload_{ss.now}_{turn}",
                                      help=f"A clip filmed from the side, up to {online.upload_limit()}. Use the original from the phone, not a shared or "
                                           "edited copy. Each mode has its own video." + ("" if ONLINE else " Your video stays on this computer."))
            progress = box.empty() if ONLINE else None
            if ONLINE and upload is not None:  # it takes the place of "Uploading"
                progress.progress(0.0, "Getting your video ready…")
            elif ONLINE:
                with progress:
                    review.uploading(f"uploading_{turn}", receiving.VIDEO_MB * 1_000_000, online.TOO_LARGE)
        if upload is not None:
            ss.open_error = None
            open_upload(upload, progress)
            ctx = get_script_run_ctx()
            if hasattr(ctx.uploaded_file_mgr, "remove_file"):
                ctx.uploaded_file_mgr.remove_file(ctx.session_id, upload.file_id)
            upload.close()  # the copy in memory, as the video is on the disk now
            online.give_memory_back()
            ss.upload_turn += 1
            st.rerun()
        if ONLINE and not example:
            st.info("Your video is sent to Streamlit's servers to be analyzed. This app doesn't keep it after your session ends. Avoid uploading videos "
                    f"that show people's faces. For private or long videos, [download the app]({help_link()}) and run it on your own computer.")
            st.caption(f"Use a clip of up to {online.upload_limit()}, which is about {online.VIDEO_SECONDS} seconds at 240 fps. " + ("Or press **Try an Example**." if "video" not in ss else ""))
        if runs_locally() and not example:
            with st.expander("Open From This Computer"):
                st.caption("Best for large files. The video is read from where it is, without uploading or copying it. The "
                           "original is never changed.")
                row = st.container(horizontal=True, vertical_alignment="bottom")
                typed = row.text_input("Video location", key=f"path_{ss.now}", placeholder="Paste a file location here",
                                       help="The full location of the file, such as /Users/you/Movies/shots.mov. You can "
                                            "also press Choose File.")
                go_typed, go_choose = row.button("Open"), row.button("Choose File…")
                if go_choose or go_typed:
                    ss.open_error = None
                    path = choose_file() if go_choose else typed
                    if path or go_typed:
                        open_path(path)
                    st.rerun()
        if ss.open_error:
            st.error(ss.open_error)
    if not example:
        with right:
            st.html('<span class="field on-screen">No video yet?</span>' if "video" not in ss else '<span class="field on-screen">New to the app?</span>')
            st.button("Try an Example", on_click=open_example, width="stretch", help="Opens a finished sample with a drawn video, so you can see the "
                      "results and click through each step. Your own work is kept, and comes back when you close the example.")
    if "video" not in ss:
        st.subheader("How to Film", anchor=False)
        film_guide()
        st.caption(("" if ONLINE else "Your video stays on this computer. ") + "To continue earlier work, press Open Project in the sidebar.")
        finish()
    with st.expander("How to Film"):
        film_guide()
    if ss.same_place:
        with left:
            st.info(f"**Is the camera in the same place as last time?** That was for **{ss.same_place['name']}**. If so, you can use its calibration, "
                    "ball color and launch zone again.")
            choices = st.container(horizontal=True)
            choices.button("Yes, Same Place", type="primary", on_click=answer_same_place, args=(True,))
            choices.button("No, Start Fresh", on_click=answer_same_place, args=(False,))
        finish()
    video = ss.video
    if ss.get("offered"):
        chosen_video = ss.offered
        with left:
            st.warning(f"**This looks like a different video.** The project was made with **{ss.video_name}** ({video_facts(video)}). "
                       f"You chose **{chosen_video['name']}** ({video_facts(chosen_video['video'])}), and its contents do not "
                       "match. The saved tracking may not line up with it.")
            choices = st.container(horizontal=True)

            def answer(what, chosen_video=chosen_video):
                ss.offered = None
                if what == "cancel":
                    discard(chosen_video["owned"])
                elif what == "keep":
                    attach_video(chosen_video["video"], chosen_video["owned"])
                    ss.mark = chosen_video["mark"]
                else:
                    use_video(chosen_video["video"], chosen_video["name"], chosen_video["mark"], chosen_video["owned"])

            choices.button("Choose Another Video", type="primary", on_click=answer, args=("cancel",))
            if (chosen_video["video"].width, chosen_video["video"].height, chosen_video["video"].frames) == (video.width, video.height, video.frames):
                choices.button("Use It Anyway", on_click=answer, args=("keep",), help="For another copy of the same recording. The "
                               "saved results stay.")
            choices.button("Open as a New Video", on_click=answer, args=("new",), help="Closes this mode's saved results and starts "
                           "over with the video you chose.")
    elif not video.path:
        left.info(("**Your results are ready in step 5.** To see pictures, track again or make an overlay video, open " if "detections" in ss else
                   "**The video is needed again.** Your settings are kept. To continue, open ") +
                  f"**{ss.video_name}** ({video_facts(video)}) here.", icon="🎞️")
    if "fps_choice" not in ss:
        guess = video.tagged_fps or video.fps
        near = [f for f in FPS_CHOICES[:-1] if abs(f / guess - 1) < 0.01]
        ss.fps_choice = near[0] if near else "Custom"
        if not near:
            ss.fps_custom = round(min(max(guess, 1.0), 1000.0), 3)
    if loaded and (reapply or ss.get("settings_for") != loaded.file_id):
        ss.settings_for = loaded.file_id
        apply_settings(loaded.getvalue(), video)

    with right:
        choice = st.selectbox("True capture frame rate", FPS_CHOICES, key="fps_choice", filter_mode=None,
                              format_func=lambda v: v if isinstance(v, str) else f"{v} fps",
                              help="The rate the phone recorded at, not the playback rate. Speeds scale with it: If it is "
                                   "set twice too high, speeds come out twice too high.\n\n" + FPS_TIP)
        capture_fps = float(choice) if choice != "Custom" else st.number_input(
            "Custom frame rate", 1.0, 1000.0, step=0.001, format="%.3f", key="fps_custom",
            help="For exact rates such as 23.976, 29.97 or 59.94. Raise or lower it only to match how the clip was "
                 "recorded.\n\n" + FPS_TIP)
        ss.separate_now = ss.separate.get(ss.now, False)
        st.toggle("Use Separate Settings for This Video", key="separate_now", on_change=switch_separate,
                  help="Off: Launch Analyzer and Drop Test share the frame rate, calibration and ball color. On: This mode "
                       "keeps its own copy, for a video filmed differently. Turning it off brings back the shared settings, "
                       "and your separate ones are remembered.")
    timing = vid.frame_times(video, capture_fps, ss.timing)
    left.markdown(f"**{'Detected' if video.path else 'Saved Details'}: {video.fps:.4g} fps playback**, {video.frames} frames, {video.width}×{video.height}"
                  + (", variable frame rate" if timing.variable else "")
                  + (", converted with FFmpeg" if video.converted else "") + ".")
    left.markdown("Check that the capture rate on the right is how you filmed.")
    left.caption(f"The clip covers {timing.t[-1]:.2f} s of real time, using "
                 + ("the file's timestamps." if timing.source == "timestamps" else f"even spacing at {capture_fps:g} fps."))
    for k, w in enumerate(timing.warnings):
        flag(f"timing:{'abcdefgh'[k]}", "Check the Video's Timing", w, 1, ".st-key-timing", "speed", opens=".st-key-advanced_1 details")
    if other_video():
        other_mode, other, other_name = other_video()
        differences = []
        if abs(other.fps / video.fps - 1) > 0.01:
            differences.append(f"frame rate ({video.fps:.4g} fps here, {other.fps:.4g} fps there)")
        if (other.width, other.height) != (video.width, video.height):
            differences.append(f"resolution ({video.width}×{video.height} here, {other.width}×{other.height} there)")
        if differences:
            flag("modes", f"This Video Differs From the One in {other_mode}", f"Compared with {other_name}: Different " + " and ".join(differences) + ". "
                 + ("They share one frame rate and calibration, which may be wrong for one of them. Turn on Use Separate Settings for This Video "
                    "if they were filmed differently." if shares_settings() else "They use separate settings, so check each one."), 1,
                 ".st-key-separate_now", "both" if shares_settings() else "", (other_name, shares_settings()))
    with st.container(key="advanced_1"), st.expander("Advanced Settings"):
        st.selectbox("Frame timing", ["auto", "timestamps", "constant"], key="timing", filter_mode=None,
                     format_func={"auto": "Automatic", "timestamps": "File timestamps",
                                  "constant": "Even spacing"}.get,
                     help="How the time of each frame is found. Keep Automatic unless speeds look wrong. File timestamps "
                          "suits clips with an uneven frame rate. Even spacing suits slowed-down clips.")
        if not example and st.button("Remove Video", help="Closes this mode's video and clears its tracking and results. Your original file "
                     "is not deleted."):
            close_video()
            st.rerun()
status[1] = "done"

full = 1 / video.scale      # original video pixels per working pixel
frame_size = first_shape(video)[::-1]


def detect_settings():
    lower, upper = zip(ss.h, ss.s, ss.v)
    return ss.file_id, lower, upper, ss.kernel, ss.roi


# 2 and 3 ------------------------------------------------- calibration, color
def current_geometry(place):
    """The scale from the current clicks, or None. Problems are explained in `place`."""
    with place:
        if ss.cal_size and tuple(ss.cal_size) != tuple(frame_size):
            st.error("**The shared calibration does not fit this video**, because its picture has a different shape. Turn on "
                     "*Use Separate Settings for This Video* in step 1, or start over and calibrate again.")
            st.button("Start Over", key="cal_start_over", on_click=cal_start_over, help="Removes the points of the other video. The sizes you typed stay.")
            return None
        if ss.method == "Angled View":
            if len(ss.corners) < 4:
                st.info(f"{len(ss.corners)} of 4 corners set.")
                return None
            if ss.rect_w is None or ss.rect_h is None:
                st.info("**Type the real width and height** to get the scale.")
                return None
            try:
                geom = tr.geometry_from_rectangle(ss.corners, ss.rect_w, ss.rect_h)
            except ValueError as e:
                st.error(str(e))
                return None
            st.success(f"Scale: {geom.ppi * full:.2f} pixels per inch at the reference object's center.")
            return geom
        if len(ss.vertical) == 2:
            if np.hypot(*np.subtract(*ss.vertical)) < 20:
                st.error("The vertical points are too close together. Drag them apart.")
            else:
                tilt = tr.tilt_from_points(*ss.vertical)
                st.success(f"Camera tilt: {abs(tilt):.1f}°, corrected.")
                if abs(tilt) > 20:
                    flag("tilt", "Large Camera Tilt", f"The two vertical points show a tilt of {abs(tilt):.0f}°. Check that they are on something truly vertical.", 2,
                         PICTURE_2, "angle", sets={"cal_tool": "Set Vertical"})
        if len(ss.points) < 2:
            st.info(f"{len(ss.points)} of 2 distance points set.")
            return None
        px_dist = float(np.hypot(*np.subtract(*ss.points)))
        if px_dist < 5:
            st.error("The distance points are too close together. Drag them apart.")
            return None
        if ss.inches is None:
            st.info("**Type the real distance** between the two points to get the scale.")
            return None
        geom = geometry_of(ss)
        st.success(f"Scale: {geom.ppi * full:.2f} pixels per inch.")
        if px_dist < 100:
            flag("close", "The Distance Points Are Close Together", "Small click errors matter more then. Use a longer reference object if you can.", 2, PICTURE_2,
                 "speed", sets={"cal_tool": "Set Distance"})
        return geom


PICTURE_2, PICTURE_3, PICTURE_4 = (f".st-key-card_{n} .frame" for n in (2, 3, 4))
SCALE_AT = lambda: ".st-key-rect_w" if ss.method == "Angled View" else ".st-key-inches"  # the real size of the reference object
UPLOAD = '.st-key-card_1 [data-testid="stFileUploader"]'


def size_samples():
    """Pairs of nearby frames from all over the clip, to find moving balls before tracking."""
    apart, pairs, began = max(1, round(0.02 * capture_fps)), [], time.monotonic()
    for i in range(1, 17):
        place, part, n = 0.0, 0.5, i  # 1/2, 1/4, 3/4, 1/8, ...: any number of them covers the clip evenly
        while n:
            place, part, n = place + part * (n % 2), part / 2, n // 2
        got = vid.read_frames(video, int(place * max(0, video.frames - 1 - apart)), apart + 1)
        if len(got) > apart:
            pairs.append([cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 96])[1] for f in (got[0], got[-1])])
        if time.monotonic() - began > 4:
            break
    return pairs


def moving_in(a, b, key):
    a, b = (tr.detect(f, *key[1:])[2] for f in (a, b))
    return [tr.moving_blobs(a, b), tr.moving_blobs(b, a)]


def moving_balls():
    """Clear moving balls: from tracking if it is up to date, or else from a few sample frames."""
    key = detect_settings()
    if ss.get("detect_key") == key:
        apart = max(1, round(0.02 * capture_fps))
        parts = memo("size_tracked", (key, capture_fps),
                     lambda: [tr.moving_blobs(a, b) for a, b in zip(ss.detections, ss.detections[apart:])])
    else:
        if run["look"] or run["again"]:
            return np.empty((0, tr.COLUMNS))  # finish() looks at the video first
        with st.spinner("Looking for the ball in a few frames…"):
            pairs = memo("size_frames", (ss.file_id, capture_fps), size_samples)
            parts = memo("size_sampled", (key, capture_fps), lambda: [
                m for pair in pairs for m in moving_in(*(cv2.imdecode(p, cv2.IMREAD_COLOR) for p in pair), key)])
        if "color_frame" in ss:  # the user has probably put this one on a ball
            first, apart = ss.color_frame - 1, max(1, round(0.02 * capture_fps))
            got = memo("size_here", (ss.file_id, first, apart), lambda: vid.read_frames(video, first, apart + 1))
            if len(got) > apart:
                parts = parts + moving_in(got[0], got[-1], key)
    return np.concatenate([p for p in parts if len(p)] or [np.empty((0, tr.COLUMNS))])


def measure_ball(geom):
    """The one ball size measurement that every copy on the page shows, or None. Remembers what the last change did."""
    setting, last = (*detect_settings(), geom, capture_fps), "size_last"
    before, old = ss.get(last) or (None, None)
    if geom and not video.path and ss.get("detect_key") != detect_settings():
        check = old if before == setting else None  # only the video could tell
    else:
        check = tr.size_check(moving_balls(), geom) if geom else None
    was, changed, when, n = ss.get("size_change", (None, None, 0, 0))
    now = time.monotonic()
    if check and old and before != setting and before[0] == setting[0]:
        # A slider sends several changes while it is dragged. They count as one, from the size before the first.
        was, changed, when, n = was if changed == before and now - when < 1.5 else old.inches, setting, now, n + 1
        ss.size_change = (was, changed, when, n)
    ss[last], ss.size_check = (setting, check), check
    recent = check and changed == setting and now - when < 5 and f"{was:.2f}" != f"{check.inches:.2f}"
    ss.size_was = (was, n) if recent else None
    return check


def size_next_step(geom):
    """What to do when there is no ball size to show."""
    if geom:
        return "Click the ball in step 3" if video.path else "Open the video in step 1"
    if ss.cal_size and tuple(ss.cal_size) != tuple(frame_size):
        return "Calibrate again in step 2"
    if ss.method == "Angled View" and len(ss.corners) < 4:
        return "Click the 4 corners in step 2"
    if ss.method == "Angled View" and (ss.rect_w is None or ss.rect_h is None):
        return "Type the real width and height in step 2"
    if ss.method == "Side View" and (len(ss.points) < 2 or ss.inches is None):
        return "Set the distance in step 2"
    return "Fix the calibration in step 2"


def place_pictures(angled):
    """The camera, the ball's path and the reference object from above: once right, and twice wrong."""

    def one(kind, y, title, words):
        # The colors come from the page's CSS, so they change together with its theme.
        balls = "".join(f'<circle cx="{x}" cy="50" r="4.5" style="fill: var(--yellow-solid); stroke: var(--yellow-text)"/>' for x in (20, 140, 156))
        height = 6 if angled else 12
        ticks = "" if angled else "".join(f'<path class="edge" d="M{x} {y - 6} v5" stroke-width="1.5"/>' for x in range(63, 120, 9))
        drawing = (
            f'<svg role="img" aria-label="{title}: {words}" viewBox="0 0 180 138" font-family="system-ui, sans-serif" font-size="11">'
            f'<path class="ink" d="{"M46 112 L62 8 L172 8 Z" if angled else "M90 112 L22 8 L158 8 Z"}" opacity=".07"/>'
            f'<path class="line" d="M8 50 H172" stroke-width="1.5" stroke-dasharray="5 4"/>'
            f'<path class="line" d="M165 45 L172 50 L165 55" stroke-width="1.5"/>{balls}'
            f'<rect class="paper edge" x="54" y="{y - height / 2}" width="72" height="{height}" rx="1.5" stroke-width="2"/>{ticks}'
            f'<g class="ink" transform="{"translate(42 121) rotate(28)" if angled else "translate(90 121)"}"><rect x="-13" y="-7" width="26" height="15" rx="3"/>'
            f'<rect x="-5" y="-12" width="10" height="7"/></g><g class="muted"><text x="{64 if angled else 110}" y="126">Camera</text>'
            f'<text x="8" y="{38 if y == 50 else 68}">Ball’s path</text></g></svg>')
        return f'<figure class="{kind}">{drawing}<figcaption><b>{title}</b>{words}</figcaption></figure>'

    return ('<div class="where">' + one("yes", 50, "✓ Correct", "Object in line with the path")
            + one("no", 86, "✗ Wrong", "Object in front of the path") + one("no", 20, "✗ Wrong", "Object behind the path") + "</div>")


def place_help(angled):
    """Where to hold the reference object. Always shown, because it is the most common cause of wrong speeds."""
    a, b = st.columns([5, 7], gap="medium")
    kind = "Your reference object must be an upright rectangle" if angled else "Use a reference object of known length"
    a.markdown(f"**The reference object must be in line with the ball's path.** If it's closer to the camera or farther away, your speeds will be "
               f"wrong. {kind}, such as {'a door frame' if angled else 'a yardstick'} or a board you've measured.",
               help="Film it for a few seconds at the start of your video, held where the ball flies. Then take it away and launch without moving the "
                    "camera.")
    with b:
        st.html('<p class="birds-eye">Bird\'s-Eye View (Looking Down From Above)</p>')
        review.drawing("place_pictures", place_pictures(angled))


def move_frame(by):
    """Step the calibration frame forward or back. None goes to the start."""
    ss.cal_frame = 1 if by is None else min(max(1, ss.get("cal_frame", 1) + by), ss.video.frames)


def calibration_card(heads, notes):
    box = st.container(border=True, key="card_2")
    with box:
        head, tips = st.empty(), st.container(key="notes_2")
        heads[2], notes[2] = head, tips
        head.html(head_of(2, last=True))
        place_help(ss.method == "Angled View")
        img_col, ctl_col = st.columns([5, 2], gap="medium")
        with ctl_col:
            st.segmented_control("Method", ["Side View", "Angled View"], key="method", required=True,
                                 help="Side View: The camera looks straight across the flight. Angled View: The camera is off "
                                      "to one side, and the reference object is an upright rectangle, so you can click its corners.")
            angled = ss.method == "Angled View"
            if angled:
                n = len(ss.corners)
                st.markdown(f"**Click the {tr.CORNERS[n].lower()} corner of the reference object.**" if n < 4 else
                            "All 4 corners are set. Drag a corner to adjust it.",
                            help="First move the slider to a frame that shows it clearly. Then click its 4 corners in this order: "
                                 + ", ".join(c.lower() for c in tr.CORNERS) + ".")
                a, b = st.columns(2)
                a.number_input("Width (in)", 1.0, 1200.0, None, step=0.5, key="rect_w", placeholder="Type it", on_change=cal_typed, args=("corners", "rect_w"),
                               help="Real width of the reference object. Raise it if distances come out too small, lower it if too "
                                    "large. Measure it rather than guessing.")
                b.number_input("Height (in)", 1.0, 1200.0, None, step=0.5, key="rect_h", placeholder="Type it", on_change=cal_typed, args=("corners", "rect_h"),
                               help="Real height of the reference object. An error here changes the launch angle as well as the "
                                    "speed.")
            else:
                st.segmented_control("Click the picture to", ["Set Distance", "Set Vertical"], key="cal_tool", required=True,
                                     help="Set Distance gives the scale and is required. Set Vertical is optional and corrects "
                                          "a tilted camera.")
                if ss.cal_tool == "Set Distance":
                    st.markdown("**Click two points on the reference object.**", help="First move the slider to a frame that shows it clearly. Click two "
                                "points as far apart as you can, then type the real distance between them.")
                    st.number_input("Real distance (inches)", 0.1, 1200.0, None, step=0.5, key="inches", placeholder="Type the distance", on_change=cal_typed, args=("points", "inches"),
                                    help="The measured distance between your two points. Doubling it doubles every speed. A "
                                         "longer distance makes click errors matter less.")
                else:
                    st.markdown("**Click the top and bottom of something truly vertical.**", help="For example a plumb line or a door frame.")
                st.caption("Click to add a point. Drag to move it. Click it again to remove it.")
            row = st.container(horizontal=True, gap="small")
            name = cal_tool()
            what = {"points": "Distance", "vertical": "Vertical", "corners": "Corners"}[name]
            fits = not ss.cal_size or tuple(ss.cal_size) == tuple(frame_size)
            # Each part has buttons of its own, so that the page never mixes them up.
            row.button("Undo", key=f"undo_{name}", disabled=not (fits and ss.undo.get(name)), on_click=cal_step, args=(name, True))
            row.button("Redo", key=f"redo_{name}", disabled=not (fits and ss.redo.get(name)), on_click=cal_step, args=(name, False))
            row.button(f"Clear {what}", key=f"clear_{name}", disabled=not (fits and any(cal_state(name).values())), on_click=cal_clear, args=(name,))
        with img_col:
            second = max(1, round(video.fps))
            cal_frame = st.slider("Calibration Frame", 1, video.frames, key="cal_frame",
                                  help="The frame to click on. Pick one where the reference object is sharp and easy to see.")
            steps = st.container(horizontal=True, gap="small", key="frame_steps")
            for words, by in (("Start of Video", None), ("− 1 Second", -second), ("− 1 Frame", -1), ("+ 1 Frame", 1), ("+ 1 Second", second)):
                steps.button(words, key=f"step_{words}", on_click=move_frame, args=(by,),
                             disabled=cal_frame == 1 if (by or -1) < 0 else cal_frame == video.frames)
            plain = frame_or_none(video, cal_frame - 1)
            if plain is None and video.path:
                return None
            distance, vertical = f"{ss.inches:g} in" if ss.inches else "Distance", "Vertical"
            other, other_label = ("vertical", vertical) if name == "points" else ("points", distance)
            if plain is not None:
                canvas(f"cal_{ss.now}", cached_jpeg(video.path, cal_frame - 1, plain), frame_size, "points",
                       lambda edit: edit_points(name, 4 if angled else 2, edit, plain),
                       context=f"{ss.file_id}|{name}", marks=ss[name] if fits else [], disabled=not fits,
                       most=4 if angled else 2, closed=angled, removable=not angled,
                       labels=list(tr.CORNERS) if angled else [distance if name == "points" else vertical],
                       fixed=[] if angled or not fits else [{"points": ss[other], "label": other_label}])
        geom = current_geometry(ctl_col)
        if ss.carried and geom:
            flag("old_points", "Check That the Points Still Line Up", "They are from your last video. Drag them if they are not in the right place.", 2, PICTURE_2, "both",
                 sets={"cal_tool": "Set Distance"})
        if geom:
            ball_px = tr.BALL_IN * geom.ppi
            if ball_px < 8:
                flag("small", "The Ball Looks Small", f"It is only about {ball_px * full:.0f} pixels wide. Film closer for reliable results.", 1, UPLOAD)
            first = frame_or_none(video, 0) if video.path else None
            if ss.cal_ref is not None and first is not None:
                shift = memo("first_shift", (ss.file_id, ss.cal_ref.tobytes()),
                             lambda: vid.camera_shift(ss.cal_ref, vid.small_gray(first)))
                if shift is not None and shift > MOVED_PX:
                    flag("moved", "The Camera Has Moved", "This video's first frame does not line up with the picture you calibrated on. Please calibrate "
                         "again.", 2, PICTURE_2, "both", sets={"cal_tool": "Set Distance"})
                elif shift is None and (loaded or ss.carried):
                    st.caption("This video could not be compared with the picture used for calibration. Check that the "
                               "markers above still line up.")
    return geom


def set_region(box):
    ss.roi = tuple(int(v) for v in box)


def color_chosen():
    """Whether the ball's color was picked, by a click, a slider or a file."""
    return any(tuple(ss[k]) != DEFAULTS[k] for k in ("h", "s", "v"))


def reached(n):
    """Whether slow work for step n may start. A small server does nothing ahead of time, so that the current step is fast."""
    return not ONLINE or ss.show_all or ss.step >= n


def frame_used():
    """Whether the user has chosen a frame in step 3, or picked a color in one. From then on, it never moves by itself."""
    return ss.get("frame_used") or ss.get("color_frame", 1) != 1


def suggested_frames(place):
    """Frames that clearly show a ball in midair: (index, x, y, radius) each. None if this video was not searched yet.

    Each video is searched once, by itself, after the whole page is drawn (see finish). If a click interrupts the search, it goes on from
    where it was.
    """
    known = ss.get("suggested")
    if known and not known["spots"] and known["fps"] != capture_fps:
        known = None  # with a wrong frame rate, no ball seems to fall as it should
    if known or not video.path or not reached(3):
        return known and known["spots"]
    if run["whole_page"]:
        run["search"] = place
        return None
    if run["search"] is None:
        run["again"] = True  # a click interrupted the search
        return None
    if not ss.get("search") or ss.search[0] != capture_fps:
        ss.search = (capture_fps, suggest.plan(video, capture_fps, save_work=ONLINE))
    search, words = ss.search[1], "Looking for frames with a ball in midair…"
    bar = place.progress(search.progress, words)
    for _ in suggest.run(video, search, capture_fps):
        bar.progress(search.progress, words)
    bar.empty()
    ss.suggested, ss.search = {"fps": capture_fps, "spots": search.best()}, None
    return ss.suggested["spots"]


def go_to_frame(n):
    ss.update(color_frame=n, frame_used=True)


def color_slider():
    """The frame slider of step 3 with its suggestions. Returns the frame number and the likely ball in it, if any."""
    spots = suggested_frames(st.container())
    if spots and not frame_used():
        ss.color_frame = spots[0][0] + 1
    ss.setdefault("color_frame", 1)
    numbers = [s[0] + 1 for s in spots or ()]
    left, right = st.columns([1, 1], gap="medium", vertical_alignment="center")
    with left:
        now = st.slider("Frame to preview", 1, video.frames, key="color_frame", on_change=ss.update, kwargs={"frame_used": True},
                        help="Only changes the preview. Move it to a frame with a ball in flight." + (
                            " The dots are the suggested frames. Click one to go to it." if spots else ""))
        if spots:
            with st.container(key="frame_marks"):
                review.frame_marks("suggestion_marks", numbers, now, video.frames, go_to_frame, str(ss.file_id))
    if spots:
        with right.container(key="suggestions", gap="xsmall", horizontal_alignment="center"):
            st.html('<span class="which" role="status">' + (f"Suggestion {numbers.index(now) + 1} of {len(numbers)}" if now in numbers else
                    f"{len(numbers)} suggestion{'s' if len(numbers) > 1 else ''}") + "</span>", width="content")
            row = st.container(horizontal=True, horizontal_alignment="center", gap="small")
            before, after = [n for n in numbers if n < now], [n for n in numbers if n > now]
            row.button("Previous Suggestion", disabled=not before, on_click=go_to_frame, args=(before[-1] if before else now,))
            row.button("Next Suggestion", disabled=not after, on_click=go_to_frame, args=(after[0] if after else now,))
    if spots is not None and not spots:
        st.info("**No ball in midair was found.** Move the slider to a frame with a ball in flight, then click the ball.")
    return now, next((s for s in spots or () if s[0] + 1 == now), None)


def color_card(geom, heads, notes):
    """Draws step 3 and returns the place for the ball size details, which are measured last."""
    with st.container(border=True, key="card_3"):
        head, tips = st.empty(), st.container(key="notes_3")
        heads[3], notes[3] = head, tips
        head.html(head_of(3, last=True))
        if geom is None:
            for k in ("h", "s", "v", "kernel", "size", "color_tool", "color_frame"):
                if k in ss:
                    ss[k] = ss[k]  # keeps the choices made here while the calibration is done again
            st.caption(WAITING[3])
            return None
        ctl_col, img_col = st.columns([2, 5], gap="medium")
        with ctl_col:
            tool = st.segmented_control("Use the mouse to", ["Pick Color", "Draw Region"], key="color_tool",
                                        required=True, help="Pick Color samples the ball where you click. Draw Region "
                                        "limits the search to a box, which helps if other yellow things are in view.")
            if tool == "Pick Color":
                st.markdown("**Click the ball to set its color.**", help="Then the mask on the right below should show the ball as one solid white blob. "
                            "If it does not, adjust the sliders.")
            else:
                st.markdown("**Drag a box around the ball's flight.**", help="Everything outside is ignored. Drag the box to move it, or its edges to "
                            "resize it.")
            st.button("Clear Region", disabled=not ss.roi, on_click=lambda: ss.update(roi=None))
            touched = {"on_change": checked, "args": (3,)}
            st.slider("Hue", 0, 179, key="h", **touched, help="The color itself. Yellow is roughly 20 to 40. Lower the left end to "
                      "include more orange, raise the right end to include more green.")
            st.slider("Saturation", 0, 255, key="s", **touched, help="How vivid the color must be. Raise the left end to ignore pale "
                      "things such as walls. Lower it if parts of the ball are missing.")
            st.slider("Brightness", 0, 255, key="v", **touched, help="How bright the color must be. Raise the left end to ignore dark "
                      "areas. Lower it if the shaded side of the ball is missing.")
            size_place = st.container(key="size_step3")
        with img_col:
            color_frame, likely = color_slider()
            picture = st.container()
            masks = st.columns(2)
        with st.expander("Advanced Settings"):
            a, b = st.columns(2, gap="medium")
            a.slider("Closing size (pixels)", 1, 41, step=2, key="kernel", help="Fills holes and glare on the ball. Raise it "
                     "if the ball breaks into pieces. Lower it if the ball merges with other yellow things.")
            b.slider("Accepted size (× expected ball)", 0.2, 3.0, step=0.1, key="size", help="Ignores blobs that are much "
                     "smaller or larger than a 2.8-inch ball. Widen it if real balls are skipped. Narrow it if other "
                     "objects are picked up.")
        with picture:
            frame = frame_or_none(video, color_frame - 1)
        if frame is None:
            return size_place
        raw, solid, blobs = tr.detect(frame, *detect_settings()[1:])
        found = tr.ball_like(blobs, tr.BALL_IN * geom.ppi_at(blobs[:, :2]), ss.size)
        chosen, hint, rings = color_chosen(), None, [[float(b[tr.X]), float(b[tr.Y]), float(b[tr.MAJOR] / 2 + 5)] for b in found]
        if likely:  # circled lightly until a color is chosen that finds it
            other = [c for c in rings if np.hypot(c[0] - likely[1], c[1] - likely[2]) > likely[3]]
            if not chosen or len(other) == len(rings):
                hint, rings = list(likely[1:]), other
        with picture:
            drawing = tool == "Draw Region"
            canvas(f"color_{ss.now}", cached_jpeg(video.path, color_frame - 1, frame), frame_size,
                   "box" if drawing else "pick", set_region if drawing else lambda p: sample_color(frame, p),
                   context=f"{ss.file_id}|{tool}" + ("" if drawing else f"|{color_frame}"), least=20,
                   marks=ss.roi if drawing else None, shade=None if drawing else ss.roi,
                   circles=rings, hint=hint)
            if hint and not drawing:
                st.caption("**The dashed circle marks the likely ball.** Click the ball to set its color.")
            sharp = found[np.isfinite(found[:, tr.DIAM])]
            sizes = sharp[:, tr.DIAM] / geom.ppi_at(sharp[:, :2])
            st.caption((f"{len(found)} ball-like blob{'' if len(found) == 1 else 's'} in this frame (circled)."
                        if len(found) else "" if hint else "No ball found in this frame. Move the slider to a frame with a ball, then click it.")
                       + (f" Measured size: {', '.join(f'{d:.2f} in' for d in sizes[:4])}." if len(sharp) else ""))
        masks[0].image(raw, caption="Color mask", width="stretch")
        masks[1].image(solid, caption="After filling holes and glare (used for tracking)", width="stretch")
        ss.color_ok = ss.color_ok or (chosen and len(found) > 0) or "detections" in ss
        if 3 in ss.recheck:
            flag("old_color", "Check the Ball's Color", "It is from your last video. In the right mask, the ball should be one solid white blob.", 3, PICTURE_3)
    return size_place


@st.fragment
def setup_steps():
    """Steps 2 and 3. Clicks here redraw only these steps, unless later steps depend on the change. Draws nothing outside."""
    if not run["whole_page"]:
        hold_settings()
    remember()  # first, so that nothing below can skip it (clicks are already saved at this point)
    run.update(setup=[], in_setup=True, look=False, search=None, again=False)
    bar = st.container(key="size_bar")  # inside this fragment, so that every click here may redraw it
    heads, notes = {}, {}
    geom = ss.geom = calibration_card(heads, notes)
    slot = bar.empty()
    if (geom and video.path and ss.get("detect_key") != detect_settings()
            and ss.get(f"memo_{ss.now}_size_frames", (None,))[0] != (ss.file_id, capture_fps)):
        run["look" if run["whole_page"] else "again"] = True  # the first look at a video takes a moment
    place = color_card(geom, heads, notes)
    with place or st.container():
        check, next_step = measure_ball(geom), "Measuring…" if run["look"] or run["again"] else size_next_step(geom)
        if place:
            size_details(check, next_step, ss.size_was)
    draw_size_bar(slot, check, next_step)
    if check and abs(check.error) > 0.10 and ss.color_ok:
        flag("size", f"The Ball {size_status(check)}", f"It measures {check.inches:.2f} in instead of {tr.BALL_IN:.2f} in ({check.error:+.0%}). Click the Ball Size "
             "bar at the top for likely causes.", 2, SCALE_AT(), "speed", sets={"cal_tool": "Set Distance"})
    elif not check and geom and video.path and ss.color_ok and not (run["look"] or run["again"]):
        flag("no_ball", "No Moving Ball Was Found", "The app could not find a clear moving ball with this color. Click the ball in another frame.", 3, PICTURE_3)
    run["in_setup"] = False
    keep_safe()
    remember()
    tracked = "detections" in ss
    shown = (geom is None and calibration_missing(), ss.color_ok, geom if tracked or ss.get("drop_result") else None,
             (detect_settings(), ss.size, id(ss.cal_ref), check) if tracked else None, repr(run["setup"]), repr(ss.marked))
    if run["whole_page"]:
        run["whole_page"], ss.shown = False, shown
        return heads, notes
    if shown != ss.shown or run["again"]:
        st.rerun()
    for n in heads:
        heads[n].html(head_of(n))
        if status.get(n, "todo") != "todo":
            draw_notes(notes[n], n)


with page:
    setup_heads, setup_notes = setup_steps()
heads.update(setup_heads)
notes.update(setup_notes)
geom = ss.geom
if video.path and reached(4):
    vid.get_ready(video)  # in the background, so that tracking can start at once
drop_note(capture_fps, geom)
if geom is None:
    status.update({2: "current"})
    finish()
status.update({2: "done", 3: "done" if ss.color_ok else "current", 4: "current"})


def check_camera():
    """Compare pictures from the whole clip with the one used for calibration."""
    ref, stills = ss.cal_ref, ss.get("stills")
    if ref is None or stills is None:
        return
    problem = memo("camera", (ss.detect_key, ref.tobytes(), geom.ppi), lambda: camera_problem(ref, stills, geom.ppi))
    if problem:
        flag("camera", "The Camera Moved After Calibration", problem.split("** ", 1)[1], 2, PICTURE_2, "both", sets={"cal_tool": "Set Distance"})
    elif problem == "":
        st.caption("The background is too plain to check whether the camera moved.")


# 4 ---------------------------------------------------------------- tracking
def set_zone(box):
    ss.zone = tuple(int(v) for v in box)
    checked(4)


zone_run = {"whole_page": True, "zone": None}


@st.fragment
def zone_picture():
    """Draws nothing outside itself. A changed zone redraws the page once, after the mouse is released."""
    if not zone_run["whole_page"]:
        hold_settings()
    if zone_run["whole_page"]:
        zone_run.update(whole_page=False, zone=ss.zone)
    elif ss.zone != zone_run["zone"]:
        st.rerun()  # the results depend on it
    zone_frame = st.slider("Frame to draw on", 1, video.frames, key="zone_frame",
                           help="Only changes the picture. Pick a frame where the launcher is easy to see.")
    base = frame_or_none(video, zone_frame - 1)
    if base is None:
        return
    canvas(f"zone_{ss.now}", cached_jpeg(video.path, zone_frame - 1, base), frame_size, "box", set_zone,
           context=ss.file_id, marks=ss.zone)
    st.button("Clear Launch Zone", disabled=not ss.zone, on_click=lambda: ss.update(zone=None))


def find_tracks(words=""):
    """The flights in the saved ball positions. Only the first time takes a while, and then `words` are shown."""
    key = ss.detect_key

    def work():
        with st.spinner(words) if words else nullcontext():
            return tr.link_tracks(ss.detections, timing.t, geom, ss.size, key[4] or (0, 0, *frame_size), ss.split)

    return memo("tracks", (key, capture_fps, ss.timing, geom, ss.size, ss.split), work)


def find_shots(words=""):
    """(shots, rejected) from the flights. Nothing of this reads the video."""
    tracks = find_tracks(words)
    fits = memo("fits", (ss.detect_key, capture_fps, ss.timing, geom, ss.size, ss.split, ss.window), dict)

    def work():
        with st.spinner(words) if words else nullcontext():
            return tr.sort_tracks(tracks, timing.t, geom, ss.window, ss.edits, ss.min_travel, ss.min_speed, ss.zone if ss.use_zone else None, ss.added, fits)

    return memo("shots", shots_key(ss, geom, capture_fps), work)


KEPT = 4  # how many color and region settings keep their ball positions, in each mode


def use_kept():
    """Show the ball positions that were found with these color and region settings. The page starts over, because the ball size check is above."""
    found, stills = ss.kept[detect_key]
    ss.update(detections=found, detect_key=detect_key, stills=stills)
    st.rerun()


def track_video():
    """Find the balls in every frame, with one bar for everything. Any click stops it, because Streamlit then starts the page over, and
    so does Cancel, which needs nothing else. The bar moves about three times a second, which takes no time worth counting."""
    if detect_key in ss.get("kept", {}):
        use_kept()
    ss.tracking = True
    before = {k: ss[k] for k in ("detections", "detect_key", "stills", "kept") if k in ss}
    with st.container(horizontal=drop_mode, vertical_alignment="center" if drop_mode else "top", key="tracking_line"):  # narrow in Find Shots
        bar = st.progress(0.0, "Getting ready…")
        st.button("Cancel", key="cancel_track", icon=":material/close:", width="content")
    stills, start = vid.Stills(video.frames), time.monotonic()

    def moved(n):
        part, passed = n / video.frames, time.monotonic() - start
        # Connecting the flights and measuring them takes about a seventh of the time that finding the balls does.
        left = passed / part * (1.14 - part)
        bar.progress(min(0.88, part * 0.88), "Finding balls in every frame… " + (about(left) if passed > 2 else ""))

    try:
        with vid.timed("Tracking: Finding balls", frames=video.frames):
            found = tr.detect_video(video, *detect_key[1:], moved, stills)
        ss.update(detections=found, detect_key=detect_key, stills=stills, tracking=False)
        ss.kept = dict([*[(k, v) for k, v in ss.get("kept", {}).items() if k[0] == detect_key[0]], (detect_key, (found, stills))][-KEPT:])
        bar.progress(0.9, "Connecting the balls into flights… Almost done")
        find_tracks()
        if not drop_mode:
            bar.progress(0.95, "Measuring each shot… Almost done")
            find_shots()
    except Exception as e:  # Cancel and clicks elsewhere are no errors here
        print(f"Tracking failed: {type(e).__name__}", flush=True)
        for k in ("detections", "detect_key", "stills", "kept"):
            ss.pop(k, None)
        ss.update(**before, tracking=False)  # earlier results stay
        ss.track_error = ("**Tracking stopped because something in the video could not be processed.** "
                          + ("The app deleted its copy of the video. Your settings are kept. " if drop_copies() else "")
                          + "Try exporting the video again, and open it in step 1.")
        st.rerun()
    st.rerun()  # the ball size check above uses the new positions


def about(seconds):
    """How long something still takes, in round numbers that do not jump around."""
    if seconds < 8:
        return "A few seconds left"
    if seconds < 55:
        return f"About {round(seconds / 5) * 5} seconds left"
    minutes = max(1, round(seconds / 60))
    return f"About {minutes} minute{'' if minutes == 1 else 's'} left"


detect_key = detect_settings()
with card(4):
    st.markdown(f"**Press {TRACK[True]}.**" if drop_mode else f"**Draw a box around the launcher, then press {TRACK[False]}.**",
                help="The app looks for the falling ball in every frame." if drop_mode else
                "Only shots that start inside the box are counted. Leave some room on the side where the ball comes out. Drag the box to move it, its "
                "edges to resize it, or outside it to draw a new one.")
    # Everything gets its place first, in the order of the page. Tracking then only fills in its own, while the rest stays as it is.
    controls, picture = (st.container(), None) if drop_mode else st.container(key="find_shots").columns([1, 2], gap="medium")
    with controls:
        if not drop_mode:
            st.number_input("Balls launched (optional)", 1, 500, None, key="n_launched", placeholder="Not set",
                            help="How many balls you really launched. The app warns you if it counts a different number. It "
                                 "never changes the results.")
        st.checkbox("The reference object was in line with the ball's path.", key=in_line_key(ss),
                    help="It must have been as far from the camera as the ball, as in the pictures in step 2. You can continue without "
                         "checking this, but the results will then show a warning.")
        pressed = st.button(TRACK[drop_mode], key="track", type="primary", disabled=not video.path, width="content" if drop_mode else "stretch",
                            help=None if video.path else "Open the video in step 1 first.")
        track_place, found_place, seen_place = st.empty(), st.empty(), st.empty()
        if not drop_mode:
            with st.expander("Advanced Settings"):
                st.number_input("Minimum travel (inches)", 3.0, 240.0, step=1.0, key="min_travel",
                                help="Shorter paths are rejected, unless the ball was fast and seen in only a few frames. Raise it "
                                     "if small movements count as shots. Lower it if the ball crosses only a small part of the "
                                     "frame.")
                st.number_input("Minimum exit speed (ft/s)", 0.0, 100.0, step=1.0, key="min_speed",
                                help="Slower balls are rejected. Raise it to ignore rolling or tossed balls. Lower it for very "
                                     "gentle launches.")
    if not drop_mode:
        with picture:
            st.toggle("Use a Launch Zone (Recommended)", key="use_zone", help="Counts only shots that start inside a box you draw around the "
                      "launcher, so bounces, throws and balls seen twice are not counted.")
            if ss.use_zone:
                zone_picture()
        if ss.use_zone and not ss.zone and "detections" in ss:  # before tracking, there is still time to draw one
            flag("no_zone", "No Launch Zone Yet", "Bounces and balls seen twice may be counted as extra shots. Draw one, or turn the launch zone off.", 4, PICTURE_4)
        elif ss.zone and 4 in ss.recheck:
            flag("old_zone", "Check the Launch Zone", "It is from your last video. It should be around the launcher.", 4, PICTURE_4)
    if pressed:
        found_place.empty()  # the last result would look like the new one
        seen_place.empty()
        with track_place.container():
            track_video()
    elif ss.get("track_error"):
        track_place.error(ss.pop("track_error"))
    elif ss.pop("tracking", False):
        track_place.info(f"**Tracking was stopped.** Press {TRACK[drop_mode]} to start again."
                         + (" The results below are from before." if "detections" in ss else ""))
    if ss.get("detect_key") != detect_key and detect_key in ss.get("kept", {}):  # back to settings that were tracked before
        use_kept()
    if "detections" not in ss:
        finish()
    if ss.detect_key != detect_key:
        flag("stale", "The Results Are Out of Date", "The color or region settings changed after tracking. Track again to update the results.", 4, ".st-key-track", "both")
    if memo("too_much", ss.detect_key, lambda: tr.too_much(ss.detections)):
        flag("wide_color", "The Color Picks Up Too Much", "Many other things in the picture have a color in this range, which makes tracking slower and can hide a ball. The "
             "app ignores what stays still, and did not change your setting. Click the ball again in step 3, or narrow the sliders there.", 3, PICTURE_3, "both", sets={"color_tool": "Pick Color"})
    if problem := place_problem(ss):
        flag("place", "The Reference Object's Place Is Not Confirmed", problem.split("** ", 1)[1], 4, f".st-key-{in_line_key(ss)}", "speed")
    status[4] = "done"
    with working:
        tracks = find_tracks("Connecting the balls into flights…")
    n_seen = memo("seen", (ss.detect_key, geom, ss.size), lambda: sum(
        len(tr.ball_like(b, tr.BALL_IN * geom.ppi_at(b[:, :2]), ss.size)) > 0 for b in ss.detections))
    with seen_place.container():
        st.caption(f"Tracked. A ball-like blob was visible in {n_seen} of {len(ss.detections)} frames."
                   + ("" if drop_mode or all(b.shape[1] == tr.COLUMNS for b in ss.detections) else
                      " This tracking is from an older version. Track again to also filter out light flashes."))
        check_camera()
nothing = "Check step 3 on a frame with the ball in flight: It should be one solid white blob. Then check the calibration."

def check_box():
    """One closed box with everything to check. Every warning is also at the top of the step that causes it."""
    found, seen = things(), things(marked=True)
    with st.container(key="things" if found else "things_checked"):
        if not found and not seen:
            return
        title = f"{len(found)} Thing{'' if len(found) == 1 else 's'} to Check" if found else "Nothing Left to Check"
        with st.expander(title + (f" ({len(seen)} Marked as Checked)" if seen else ""), icon=":material/warning:" if found else ":material/check_circle:"):
            draw_warnings(found + seen, "box")
        st.html('<div class="paper-list">' + "".join(
            f"<b>{head}</b><ul>" + "".join(f"<li><b>{html.escape(i['title'])}.</b> {html.escape(i['words'])}</li>" for i in some) + "</ul>"
            for head, some in (("To Check", found), ("Marked as Checked", seen)) if some) + "</div>")


def doubt(kind):
    """A short note for the "speed" or the "angle", if something could make it wrong."""
    hits = lambda some: sum(i["affects"] in (kind, "both") for i in some)
    if hits(things()):
        return {"delta": "May be wrong. See Things to Check.", "delta_color": "yellow", "delta_arrow": "off"}
    if n := hits(things(marked=True)):
        return {"delta": f"{n} warning{'' if n == 1 else 's'} marked as checked", "delta_color": "gray", "delta_arrow": "off"}
    return {}


# 5a -------------------------------------------------------------- drop test
if drop_mode:
    with card(5):
        d = tr.drop_test(tracks, timing.t, geom)
        if d is None:
            st.error("**No falling ball was found.** " + nothing)
            status[5] = "current"
            finish()
        status[5] = "done"
        off = d.g / tr.G - 1
        ss.drop_result = {"g": d.g, "off": off, "name": ss.video_name, "setup": (capture_fps, geom), "drop": d}
        remember()
        a, b, c = st.columns(3)
        early = a.empty()
        b.metric("Difference From 32.2 ft/s²", f"{round(off, 3) + 0.0:+.1%}", border=True, height="stretch")
        c.metric("Fit Error", f"{d.rms_in:.2f} in", border=True, height="stretch")
        fallen = d.t >= d.release
        if fallen.sum() < tr.FEW_POINTS or d.rms_in > 0.5:
            flag("slow_drop", "Low Confidence", f"{fallen.sum()} points during the fall, {d.rms_in:.2f} in fit error. Use a higher frame rate or a longer drop.", 1, UPLOAD, "speed")
        if abs(off) <= 0.05:
            st.success("**Pass.** The scale and frame rate agree with gravity to within 5%.")
        else:
            implied = capture_fps / np.sqrt(d.g / tr.G)
            st.error(f"The result is more than 5% from gravity. Either the **scale** is off (distances would be "
                     f"{1 + off:.2f}× their true size) or the **capture rate** is (the true rate would be about "
                     f"{implied:.0f} fps). Also check that the ball was released from rest and fell straight down.")
            flag("gravity", "More Than 5% From Gravity", "The scale or the capture rate is probably wrong.", 2, SCALE_AT(), "speed", sets={"cal_tool": "Set Distance"})
        early.metric("Early Acceleration", f"{d.g:.1f} ft/s²", border=True, height="stretch", **doubt("speed"))
        check_box()
        with st.container(horizontal=True, horizontal_alignment="right").container(key="report_here", width=230):
            report_button("report_results")
        a, b = st.columns(2, gap="medium")
        with a:
            figure, limits = drop_chart(d)
            review.graph("drop_chart", figure, "Distance fallen over time", limits, ss.file_id, 380, paper=345)
        a.caption("Dots: Tracked ball. Line: Fall from rest with air drag. The acceleration shown is the value at "
                  "release, before drag builds up.")
        with b:
            still = frame_or_none(video, d.frames[len(d.frames) // 2])
        if still is not None:
            still = still.copy()
            for p in d.px:
                cv2.circle(still, whole(p), 5, CV_INK, -1, cv2.LINE_AA)
                cv2.circle(still, whole(p), 4, cv_color("yellow-solid"), -1, cv2.LINE_AA)
            b.image(cv2.cvtColor(still, cv2.COLOR_BGR2RGB), caption="Tracked positions", width="stretch")
    finish()

# 5b ---------------------------------------------------------------- results
zone = ss.zone if ss.use_zone else None


with working:
    shots, rejected = find_shots("Working out the speed and angle of each shot…")
keys = [s.key for s in shots]
ss.excluded = [k for k in ss.excluded if k in keys]
ss.analyzed = bool(shots)
results = card(5)
status.update({5: "done" if shots else "current", 6: "done" if shots else "todo"})


def previews(items):
    """Small pictures of tracks, as addresses the table can show. Each one is made only once."""
    plain, made = memo("crops", ss.detect_key, dict), memo("previews", (ss.detect_key, st.context.theme.type), dict)
    boxes = {r.key: preview_box(np.array(r.track.blobs)[:, :2], (frame_size[1], frame_size[0])) for r in items if r.key not in made}
    missing_ = [r for r in items if r.key not in plain and r.key not in made]
    old = ss.get("pictures")
    if missing_ and video.path and not (old and old.made is plain and {r.key for r in missing_} <= old.keys):
        if old:
            old.stop()
        wanted = {}
        for r in missing_:
            wanted.setdefault(int(r.track.frames[len(r.track.frames) // 2]), []).append((r.key, boxes[r.key]))
        ss.pictures = vid.Pictures(video, wanted, (240, 135), plain)
        ss.pictures.start()
        online.my_worker(ss.pictures)
    for r in items:
        if r.key in plain and r.key not in made:
            x0, y0, x1, y1 = boxes[r.key]
            path = np.round((np.array(r.track.blobs)[:, :2] - [x0, y0]) * [240 / (x1 - x0), 135 / (y1 - y0)]).astype(np.int32)
            img = plain[r.key].copy()
            cv2.polylines(img, [path], False, CV_INK, 4, cv2.LINE_AA)
            cv2.polylines(img, [path], False, cv_color("yellow-solid"), 2, cv2.LINE_AA)
            made[r.key] = "data:image/jpeg;base64," + base64.b64encode(jpeg(img)).decode()
    return made


def preview_box(points, shape):
    """A 16:9 region around a track, inside the frame if possible."""
    h, w = shape[:2]
    lo, hi = points.min(0), points.max(0)
    width = min(w, h * 16 / 9, max(160, (hi[0] - lo[0]) * 1.5, (hi[1] - lo[1]) * 1.5 * 16 / 9))
    x = np.clip((lo[0] + hi[0]) / 2 - width / 2, 0, w - width)
    y = np.clip((lo[1] + hi[1]) / 2 - width * 9 / 32, 0, h - width * 9 / 16)
    return int(x), int(y), int(x + width), int(y + width * 9 / 16)


def change_added(added):
    ss.added_undo = ss.added_undo + [ss.added]
    ss.added = added


def paper_table(table, places):
    """A copy of a table that only shows when printing: the table on screen scrolls, so it would print only the rows in view."""
    def cell(name, value):
        if isinstance(value, (bool, np.bool_)):
            return "Yes" if value else "No"
        if value is None or value != value:
            return ""
        if str(value).startswith("data:image/"):
            return f'<img src="{html.escape(value)}" alt="">'
        return html.escape(f"{value:.{places[name]}f}" if name in places else str(value))

    head = "".join(f"<th>{html.escape(name)}</th>" for name in table.columns)
    rows = "".join(f"<tr>{''.join(f'<td>{cell(n, v)}</td>' for n, v in zip(table.columns, row))}</tr>"
                   for row in table.itertuples(index=False, name=None))
    st.html(f'<table class="paper"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>')


def thin(points):
    """The same path with fewer points, for the browser. Points that lie on top of each other add nothing."""
    kept = [points[0]]
    for p in points[1:]:
        if np.hypot(*(p - kept[-1])) >= 1:
            kept.append(p)
    return np.round(kept, 1)


def act_on_tracks(what, keys_):
    if what == "add":
        change_added(ss.added + [k for k in keys_ if k not in ss.added])
    elif what == "reject":
        change_added([k for k in ss.added if k not in keys_])
    elif ss.added_undo:
        ss.update(added=ss.added_undo[-1], added_undo=ss.added_undo[:-1])


def show_rejected():
    st.caption("Everything that moved or looked like a ball but was not counted, and why. Nothing is deleted. Click the paths or "
               "rows that are real shots, then press Add Back Selected.")
    numbers = {s.key: n for n, s in enumerate(shots, 1) if s.added}
    by_key = {s.key: s for s in shots}
    # Added-back tracks stay in the list, so every track keeps its number.
    listed = sorted(rejected + [s.was for s in shots if s.was], key=lambda r: (r.track.frames[0], r.key))
    if not listed:
        st.info("Nothing is rejected.")
        return
    pictures, items = previews(listed), []
    for n, r in enumerate(listed, 1):
        path, fit = thin(np.array(r.track.blobs)[:, :2]), None
        if measured := by_key.get(r.key) or r.shot:  # once added back, the numbers are those of the shot
            fit = measured.fit(ss.model)
        speed = fit.speed if fit else r.speed
        items.append({
            "key": r.key, "id": f"R{n}", "added": r.key in numbers, "shot": f"Shot {numbers[r.key]}" if r.key in numbers else "",
            "tags": tags_of(by_key[r.key], ss.excluded, grades[numbers[r.key] - 1]) if r.key in numbers else [], "preview": pictures.get(r.key),
            "time": float(timing.t[r.track.frames[0]]), "reason": r.reason, "kind": r.kind, "travel": f"{r.travel_in:.1f}",
            "speed": "–" if not np.isfinite(speed) else tr.speed_text(speed, fit.speed_err) if fit else f"about {speed:.1f} ft/s",
            "angle": tr.angle_text(fit.angle, fit.angle_err) if fit else "–", "points": len(r.track.frames), "frame": int(r.track.frames[0]) + 1,
            "x": path[:, 0].tolist(), "y": path[:, 1].tolist()})
    base = frame_or_none(video, listed[0].track.frames[0])
    review.track_review("track_review", items, first_shape(video)[::-1], None if base is None else jpeg(base), zone,
                        bool(ss.added_undo), act_on_tracks, f"{ss.file_id}|{ss.detect_key}")
    st.caption("“About” marks a rough speed. If you add a track back, it is measured like any other shot, with its likely error. If the "
               "error is more than half of the speed, or it hardly moved, it is marked Needs Review and stays out of the averages.")


def flag_count(count):
    problem = count_problem(ss.n_launched, count)
    if problem:
        less = count < ss.n_launched  # too many without a launch zone: that is the cause
        flag("count", f"{count} of {ss.n_launched} Launched Balls Counted" if less else f"{count} Shots Counted, but {ss.n_launched} Launched", problem, 5 if less else 6 if ss.zone else 4,
             REJECTED_TAB if less else ".st-key-excluded" if ss.zone else PICTURE_4 if ss.use_zone else ".st-key-use_zone", extra=count)


REJECTED_TAB = '.st-key-results_tabs [role="tab"]:nth-of-type(4)'
if not shots:
    with results:
        st.error("**No shots were found.** " + (f"{len(rejected)} track{'s were' if len(rejected) > 1 else ' was'} "
                                                "rejected, listed below. " if rejected else "") + nothing)
        check_box()
        show_rejected()
    finish()

grades = grades_of(shots, ss)
shared = shared_problems(shots, grades, capture_fps, ss.window)

# 6 ----------------------------------------------------------------- review
with card(6):
    tags = [tags_of(s, ss.excluded, g) for s, g in zip(shots, grades)]
    counted = [k not in ss.excluded for k in keys]  # an excluded shot is left out of every count, and has one of its own
    counts = [(sum(c and g.level == level for c, g in zip(counted, grades)), level) for level in LEVELS]
    others = [(len(shots) - sum(counted), "excluded"), (sum(s.added and c for s, c in zip(shots, counted)), "of them added back by you")]
    st.button("Back to Results", icon=":material/arrow_back:", on_click=go_to, args=(5, ".st-key-results_tabs"), help="Goes back to the same tab and zoom.")
    st.markdown("**Pick a shot and check that the white dots follow the ball.**", help="If a dot is wrong, click it to delete it. If something is not a "
                "real shot, exclude it.")
    st.markdown(f"**{sum(counted)} shot{'' if sum(counted) == 1 else 's'}**" + (": " if any(n for n, _ in counts) else "")
                + ", ".join(f"{n} {t}" for n, t in counts if n) + "." + "".join(f" {n} {t}." for n, t in others if n))
    a, b = st.columns(2, gap="medium")
    if ss.get("pick_key") in keys:  # the same shot, even if adding one back changed its number
        ss.pick = keys.index(ss.pick_key) + 1
    elif ss.get("pick", 1) not in range(1, len(shots) + 1):
        ss.pick = 1
    pick = ss.setdefault("pick", 1)
    ss.setdefault("point_tool", "check")
    ss.pick_key = keys[pick - 1]
    with a.container(gap=None):
        st.markdown('<span class="field">Shot</span>', unsafe_allow_html=True,
                    help="The shot to check here. It is also highlighted in the Trajectories tab. The first tag is its confidence: How "
                         "accurate the measurement is. Other tags show what you changed.")
        review.shot_picker("shot_picker", "Shot", [{"value": k, "name": f"Shot {n}", "tags": t} for n, (k, t) in enumerate(zip(keys, tags), 1)],
                           keys[pick - 1], lambda k: ss.update(pick_key=k), str(ss.file_id))
    b.multiselect("Excluded shots", keys, key="excluded", format_func=lambda k: f"Shot {keys.index(k) + 1}", filter_mode=None,
                  placeholder="None. Choose shots to leave out.",
                  help="Leaves shots out of the averages and charts. They stay in the table, and you can bring them back.")
    shot = shots[pick - 1]
    edit = ss.edits.get(shot.key, {})
    deleted = set(edit.get("deleted", ()))

    def exclude(out):
        ss.excluded = [k for k in keys if (k in ss.excluded or k == shot.key) and (out or k != shot.key)]

    walk = ss.get("walk")
    if walk and (list_ := [k for k in keys if k in walk["keys"]]):  # the shots of one warning, one at a time
        def end_walk(mark):
            issue = next((i for i in things() if i["name"] == walk["name"]), None)
            if mark and issue:
                mark_checked(issue)
            ss.walk = None

        at = list_.index(shot.key) + 1 if shot.key in list_ else 0
        earlier, later = ([k for k in list_ if sign * (keys.index(k) + 1 - pick) > 0] for sign in (-1, 1))
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key="walk"):
            st.markdown(f"**Reviewing {len(list_)} {walk['title']}:** " + (f"{at} of {len(list_)}" if at else "This shot is not one of them"), width="content")
            st.space("stretch")
            st.button("Back One", key="walk_back", disabled=not earlier, on_click=ss.update, kwargs={"pick_key": earlier[-1] if earlier else None})
            if later:
                st.button("Next One", key="walk_next", type="primary", on_click=ss.update, kwargs={"pick_key": later[0]})
            else:
                st.button("Mark as Checked", key="walk_done", type="primary", on_click=end_walk, args=(True,),
                          help="You have seen them all. This puts the warning away. It comes back if a related setting changes.")
            st.button("Stop", key="walk_stop", on_click=end_walk, args=(False,), help="Ends this list. The warning stays.")
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="shot_line"):
        st.html(f'<div class="tagged shot-name{' out' if shot.key in ss.excluded else ''}"><b>Shot {pick}</b>{review.tag_html(tags[pick - 1], reason_of(shot, grades[pick - 1]))}</div>', width="content")
        out = shot.key in ss.excluded
        st.button("Include This Shot" if out else "Exclude This Shot", key="exclude_shot", on_click=exclude, args=(not out,),
                  help="Puts this shot back into the averages and charts." if out else "Leaves this shot out of the averages and charts. It stays in the table.")
        st.space("stretch")
        for words, other in (("Previous Shot", pick - 2), ("Next Shot", pick)):
            there = 0 <= other < len(keys)
            st.button(words, key=words.lower().replace(" ", "_"), disabled=not there, on_click=ss.update, kwargs={"pick_key": keys[other] if there else None})
    img_col, ctl_col = st.columns([5, 2], gap="medium")
    seen = [(f, p) for f, p in zip(shot.track.frames, shot.track.blobs) if f <= tr.last_measured(shot.track)]
    track_frames = [f for f, p in seen if p[tr.EDGE] != 1]
    box = crop_box(np.array([p[:2] for _, p in seen]), first_shape(video))
    measured, grade = shot.early is not None, grades[pick - 1]
    first, last = shot.span or (int(shot.frames[0]), int(shot.frames[-1]))

    def change_edit(**new):
        """Change what the user set for this shot, and remember what it was."""
        was = ss.edits.get(shot.key)
        now = {"deleted": deleted, "release": edit.get("release"), "last": edit.get("last"), **new}
        ss.edits_undo = (ss.get("edits_undo") or []) + [(shot.key, was)]
        ss.edits = {**ss.edits, shot.key: now}
        if not now["deleted"] and now["release"] is None and now["last"] is None:
            ss.edits.pop(shot.key)
        ss.asked = None

    def undo_edit():
        i = max(i for i, (k, _) in enumerate(ss.edits_undo) if k == shot.key)
        was = ss.edits_undo[i][1]
        ss.edits_undo = ss.edits_undo[:i] + ss.edits_undo[i + 1:]
        ss.edits = {k: e for k, e in ss.edits.items() if k != shot.key} | ({shot.key: was} if was else {})
        ss.asked = None

    def set_ends(a, b):
        """Set the first and last flight point by their frames. None if one stays as it is."""
        a, b = first if a is None else a, last if b is None else b
        if sum(a <= f <= b for f in track_frames) < tr.MIN_POINTS:
            ss.asked = (shot.key, None, f"**The flight would be too short.** It needs at least {tr.MIN_POINTS} points.")
            return
        change_edit(**({"release": a} if a != first else {}), **({"last": b} if b != last else {}))

    ends_key = f"flight_{shot.key}_{first}_{last}"  # a new one whenever the ends change, so that it always shows them

    def ends_moved():
        a, b = ss[ends_key]
        if (a, b) != (first, last):
            set_ends(a, b)

    with ctl_col:
        if measured:
            st.select_slider("First and last flight point", track_frames, (first, last), key=ends_key, format_func=lambda f: str(f + 1), on_change=ends_moved,
                             help="The flight goes from the release until the ball lands, bounces, hits something or leaves the picture. The app "
                                  "finds both ends by itself. Move an end if it is wrong, or choose it by clicking a point in the picture.")
            by_hand = [w for w, k in (("first", "release"), ("last", "last")) if edit.get(k) is not None]
            st.caption(f"Frames {first + 1} to {last + 1}. " + (f"You set the {' and '.join(by_hand)} point." if by_hand else "Found automatically.")
                       + (f" {len(deleted)} point{'' if len(deleted) == 1 else 's'} deleted." if deleted else ""))
        elif shot.added:
            st.caption("The flight's first and last point are found automatically.")
        a, b = st.columns(2, gap="small")
        a.button("Undo", disabled=not any(k == shot.key for k, _ in ss.get("edits_undo") or ()), width="stretch", on_click=undo_edit,
                 help="Takes back your last change to this shot.")
        b.button("Reset", key="reset_edits", disabled=not edit, width="stretch", on_click=change_edit,
                 kwargs={"deleted": set(), "release": None, "last": None}, help="Removes all your changes to this shot. Undo brings them back.")
        make_clip = st.button("Make Overlay Video", width="stretch", disabled=not video.path,
                              help=None if video.path else "Open the video in step 1 first.")
        if shot.joins:
            gaps = " and ".join(f"{a + 1}–{b + 1}" for a, b in shot.joins)
            if shot.unsure_joins:
                st.warning(f"**Joined Shot: Check This.** The ball was out of sight between frames {gaps}. The pieces seem to be one ball, but "
                           "the app is not sure. Split the shot if they are different balls.")
            else:
                st.caption(f"Joined: The ball was out of sight between frames {gaps}. Both pieces lie on the same path, so this is one ball.")
            if st.button("Split This Shot", width="stretch"):
                ss.split |= {shot.key}
                st.rerun()
        elif shot.came_back or shot.track.until is not None:
            st.info("**Seen again.** This ball left the picture and came back. It counts as one shot, and only the launch "
                    "is measured. Split it if they are different balls." if shot.came_back else
                    "**Looked bigger for a moment.** The ball looked too big in a few frames, for example in front of something dark. Split "
                    "the shot if there are two balls.")
            if st.button("Split This Shot", width="stretch"):
                ss.split |= {shot.key}
                st.rerun()
        elif shot.key in ss.split:
            st.info("You split this shot.")
            if st.button("Join Again", width="stretch"):
                ss.split -= {shot.key}
                st.rerun()
        if shot.added:
            st.info("You added this one back.")
            st.button("Reject Again", width="stretch", on_click=change_added,
                      args=([k for k in ss.added if k != shot.key],))
        if not measured:
            st.markdown("Exit Speed: **Not Available**  \nLaunch Angle: **Not Available**")
            st.warning(f"**Needs Review.** {shot.note}. It counts as a shot but is left out of the averages. Exclude it above "
                       "if it is not a real shot.")
        else:
            fit = shot.fit(ss.model)
            st.markdown(f"Exit Speed: **{tr.speed_text(fit.speed, fit.speed_err)}**  \n"
                        f"Launch Angle: **{tr.angle_text(fit.angle, fit.angle_err)}**", help=tr.ERROR_HELP)
        why = " ".join(f"{t}." for t in grade.problems.values())
        if grade.level == tr.LOW:
            st.warning(f"**Low Confidence.** {why}")
        elif grade.level == tr.FAIR:
            st.caption(f"Fair accuracy. {why}")
        elif measured and grade.level == tr.NEEDS_REVIEW:
            st.warning(f"**Needs Review.** {why} It counts as a shot but is left out of the averages.")
        for k, t in grade.notes.items():
            if k not in shared:
                st.caption(f"{t}.")
    with img_col:
        lo, hi = max(0, seen[0][0] - 3), min(video.frames - 1, seen[-1][0] + 3)
        if measured:
            click = st.segmented_control("Clicking a point will", list(CLICKS), key="point_tool", required=True, format_func=CLICKS.get,
                                         help="Check or Delete: Click a white or yellow point to delete it, and again to bring it back. Click a gray one "
                                              "to see why it is outside the flight. The other two choose where the flight starts and ends.")
        view = st.slider("Video frame", lo + 1, hi + 1, int(shot.frames[len(shot.frames) // 2]) + 1, key=f"view_{shot.key}",
                         help="Steps through the flight. It only changes the picture, not the measurement.")
        asked = ss.asked if ss.get("asked") and ss.asked[0] == shot.key else None
        base = frame_or_none(video, view - 1)
        if base is not None:
            img, zoom = draw_shot(base, shot, ss.model, geom, deleted, box, asked=asked and asked[1])

        def click_point(at):
            at = np.array(at) / zoom + box[:2]
            dist, f = min((np.hypot(*(p[:2] - at)), f) for f, p in seen if p[tr.EDGE] != 1)
            if dist * zoom > 20:
                ss.asked = None
            elif click == "first":
                set_ends(f, None)
            elif click == "last":
                set_ends(None, f)
            elif f in deleted or f in shot.frames:
                change_edit(deleted=deleted ^ {f})
            else:
                inside = shot.in_flight(f)
                ss.asked = (shot.key, f, f"**Frame {f + 1} is {'in the flight, but not measured' if inside else 'outside the flight'}.** {shot.reason(f)}."
                            + ("" if inside else " If the ball is in midair here, make it the first or last flight point."))

        if asked:
            a, b = st.columns([5, 1], gap="small", vertical_alignment="center")
            a.info(asked[2])
            if asked[1] is not None and not shot.in_flight(asked[1]):
                early = asked[1] < first
                b.button("Start Here" if early else "End Here", on_click=set_ends, args=(asked[1], None) if early else (None, asked[1]), width="stretch")
        if base is not None:
            canvas("review", jpeg(img), img.shape[1::-1], "pick", click_point, context=f"{ss.file_id}|{shot.key}",
                   disabled=not measured)
            st.caption("White: Used for speed and angle. Yellow ring: In flight, but not used. Gray ring: Outside the flight, click it to see why. "
                       "Red cross: Deleted. Large ring: First flight point." if measured else
                       "White dots: Where the ball was seen.")
    if make_clip:
        first, count = lo, min(hi - lo + 1, 600)
        bar = img_col.progress(0.0, "Drawing the overlay video…")

        def drawn():
            for i, f in enumerate(vid.stream_frames(video, first, count)):
                bar.progress(min(1.0, (i + 1) / count), f"Drawing the overlay video: Frame {i + 1} of {count}")
                yield draw_shot(f, shot, ss.model, geom, deleted, box, upto=first + i)[0]

        try:
            with tempfile.TemporaryDirectory(dir=online.my_folder()) as folder:
                out = os.path.join(folder, "overlay.mp4")
                vid.write_clip(drawn(), out, max(5, min(30, capture_fps / 6)))
                with open(out, "rb") as fh:
                    ss.clip = (shot.key, pick, fh.read())
        except (vid.VideoError, OSError) as e:
            img_col.error(f"**The overlay video could not be made.** {e}")
        bar.empty()
    if ss.get("clip") and ss.clip[0] == shot.key:
        img_col.video(ss.clip[2])
        img_col.download_button("Download Overlay Video", ss.clip[2], f"shot_{pick}_overlay.mp4", "video/mp4")

# -------------------------------------------------------- results, filled in
stem = os.path.splitext(ss.video_name)[0]
levels = [g.level for g in grades]
table = shot_table(shots, grades, ss.excluded, ss.include_low, ss.model)
used = table[table["Included"]]
number = st.column_config.NumberColumn


total = sum(counted)
found_place.success(f"**Found {total} shot{'' if total == 1 else 's'}.** " + ("See them in step 5." if ss.show_all else "Press Next to see the results."))
flag_count(total)
SHARED_AT = {"points": ("Few Points in Most Shots", 1, UPLOAD, ""), "blur": ("Motion Blur in Most Shots", 1, UPLOAD, ""),
             "scatter": ("Rough Paths in Most Shots", 3, PICTURE_3, ""), "size": ("The Ball Looks the Wrong Size", 2, SCALE_AT(), "speed"),
             "differ": ("The Two Fits Disagree", 2, SCALE_AT(), "speed")}
for kind, words in shared.items():
    if kind != "extended":  # good to know, but nothing is wrong
        title, step, aim, affects = SHARED_AT.get(kind, ("The Same Problem in Most Shots", 6, ".st-key-shot_picker", ""))
        # The ball size check may have found the same problem. Then there is one warning for both.
        flag("size" if kind == "size" else "shared:" + kind, title, words.split("** ", 1)[-1] if words.startswith("**") and "** " in words else words, step, aim, affects,
             sets={"cal_tool": "Set Distance"} if step == 2 else None)
few = [n for n, (level, c) in enumerate(zip(levels, counted), 1) if level == tr.NEEDS_REVIEW and c]
# Without the ones that a warning above already explains, so that one problem is not listed under two steps.
low = [n for n, (g, c) in enumerate(zip(grades, counted), 1) if g.level == tr.LOW and c and not set(g.problems) <= set(shared)]
others_low = len(low) < sum(level == tr.LOW and c for level, c in zip(levels, counted))
joined = [n for n, (shot_, c) in enumerate(zip(shots, counted), 1) if shot_.unsure_joins and c]
def flag_shots(name, title, words, numbers):
    """A warning about some shots. Its button goes through them in step 6, and it comes back if another shot joins them."""
    if numbers:
        title += "" if len(numbers) == 1 else "s"
        few_ = f"Shot{'' if len(numbers) == 1 else 's'} {' and '.join(map(str, numbers))}: " if len(numbers) < 3 else ""  # a longer list helps nobody
        flag(name, f"{len(numbers)} {title}", few_ + words, 6, ".st-key-shot_line", shots_=[keys[n - 1] for n in numbers],
             sets={"pick_key": keys[numbers[0] - 1], "walk": {"name": name, "title": title, "keys": [keys[n - 1] for n in numbers]}})


flag_shots("few", "Unclear Shot", "There is too little to give a reliable speed or angle. "
           f"{'They count as shots, but are' if len(few) > 1 else 'It counts as a shot, but is'} left out of the averages.", few)
flag_shots("low", ("Other " if others_low else "") + "Low Confidence Shot", f"{'Included in' if ss.include_low else 'Left out of'} the averages. Step 6 shows why for each one.", low)
flag_shots("joined", "Joined Shot", "Put together from separate pieces, and the app is not sure that they fit. Check that each is one ball.", joined)

def review_shot(key):
    """A shot was clicked in a graph."""
    if key in keys:
        ss.pick_key = key
        go_to(6)


with results:
    remember()
    angles, speeds = used["Launch angle (°)"], used["Exit speed (ft/s)"]

    def show(value, unit, ok):
        return f"{value:.1f}{unit}" if ok else "–"

    a, b, c = st.columns(3)
    a.metric("Average Launch Angle", show(angles.mean(), "°", len(used)), border=True, height="stretch",
             help="How steeply the ball leaves the launcher. 0° is level, and 90° is straight up.", **(doubt("angle") if len(used) else {}))
    b.metric("Average Exit Speed", show(speeds.mean(), " ft/s", len(used)), border=True, height="stretch",
             help="How fast the ball leaves the launcher, at the first frame that shows the whole ball.", **(doubt("speed") if len(used) else {}))
    c.metric("Shot Count", total, border=True, height="stretch",
             help=f"Includes shots that need review, but not excluded ones. {len(used)} of them {'is' if len(used) == 1 else 'are'} in the averages.")
    spread_help = "Shows how much your shots vary compared to the average. Lower means more consistent."
    a, b, c = st.columns(3)
    a.metric("Launch Angle Std. Deviation", spread(angles, "°"), border=True, help=spread_help)
    b.metric("Exit Speed Std. Deviation", spread(speeds, " ft/s"), border=True, help=spread_help)
    c.metric("Rejected Tracks", len(rejected), border=True,
             help="Things that moved or looked like a ball but were not counted. See the Rejected tab.")
    with st.container():  # in a box of their own: a message that comes or goes must not make the tabs below start over
        check_box()
        with st.container(horizontal=True, vertical_alignment="center"):
            st.toggle("Include Low Confidence Shots in the Averages", key="include_low",
                      help="Low Confidence shots have a large likely error or another problem, listed in the Shot Table tab. They are "
                           "still real shots. Turn this off to average only the more accurate ones.")
            st.space("stretch")
            with st.container(key="report_here", width=230):
                report_button("report_results")
        if "extended" in shared:
            st.caption(shared["extended"].replace("**", ""))
        if used.empty:
            st.info("No shot is included in the averages. Bring some back in step 6, or include Low Confidence shots above.")
    charts_tab, table_tab, path_tab, rejected_tab = st.container(key="results_tabs").tabs(["Charts", "Shot Table", "Trajectories", "Rejected"])
    with charts_tab:
        if used.empty:
            st.caption("Nothing to chart while no shot is included.")
        else:
            numbers, sure = used["Shot"].tolist(), used["Confidence"].tolist()
            for place, key, name, unit, axis, values, errors in (
                    (0, "angle", "Launch Angle", "°", "degrees", angles, used["± Angle (°)"]),
                    (1, "speed", "Exit Speed", " ft/s", "ft/s", speeds, used["± Speed (ft/s)"])):
                if not place:
                    sides = st.columns(2, gap="medium")
                with sides[place]:
                    st.markdown(f"**{name} by Shot**")
                    figure, limits = per_shot_chart(numbers, values, errors, sure, unit, name, axis)
                    review.graph(f"chart_{key}", figure, f"{name} by shot", limits, ss.file_id, 316, numbers=True, paper=345, shots=keys, on_pick=review_shot)
            st.caption("Point at a dot for details. Click it to review that shot."
                       + (" Excluded shots, and shots that need review, are not shown." if len(used) < len(shots) else ""))
    with table_tab:
        brief = shot_table(shots, grades, ss.excluded, ss.include_low, ss.model, shared)
        draw_shot_table(brief, tags)
        a, b, _ = st.columns([2, 2, 3])
        a.download_button("Download Shots (CSV)", table.to_csv(index=False), f"{stem}_shots.csv", "text/csv",
                          width="stretch")
        if not used.empty:
            summary = pd.DataFrame([{"Measure": c, "Mean": v.mean(), "Std. deviation (sample)": v.std(ddof=1),
                                     "Std. deviation (% of average)": "Not Available" if (p := tr.percent_of(v.std(ddof=1), v.mean(), len(v))) is None else f"{p:.2f}",
                                     "Min": v.min(), "Max": v.max(), "Shots": len(v)}
                                    for c, v in ((c, used[c]) for c in ("Launch angle (°)", "Exit speed (ft/s)"))])
            paper_table(summary, dict.fromkeys(("Mean", "Std. deviation (sample)", "Min", "Max"), 2))
            st.dataframe(summary, hide_index=True, width="stretch", column_config={
                c: number(format="%.2f") for c in ("Mean", "Std. deviation (sample)", "Min", "Max")})
            b.download_button("Download Summary (CSV)", summary.to_csv(index=False), f"{stem}_summary.csv",
                              "text/csv", width="stretch")
    with path_tab:
        shown = sorted(set(used["Shot"]) | {pick})
        figure, limits = trajectory_chart(shots, shown, pick, ss.model)
        review.graph("chart_paths", figure, f"Trajectories, with Shot {pick} in full", limits, ss.file_id, 450, equal=True, shots=keys, on_pick=review_shot)
        if shot.full_flight is not None:
            st.caption(f"Shot {pick}, chosen in step 6. " + (
                "The line is the drag model over the whole flight, which sets the speed and angle." if ss.model == "drag" else
                "The dashed line is the drag model over the whole flight. The solid line is the early window, which sets the speed and angle."))
        elif shot.early is None:
            st.info(f"**Only points are shown for Shot {pick}.** There are too few to fit a curve.")
        else:
            st.info(f"**Only points are shown for Shot {pick}.** The drag model " + (
                "could not fit its whole flight." if not shot.drag else "does not follow its whole flight closely enough.")
                + (" Its speed and angle come from the early window, so this does not change them." if ss.model == "early" or not shot.drag else
                   " Its speed and angle use this model, so check them against the early window under Advanced Settings."))
    with rejected_tab:
        show_rejected()
    with st.expander("Advanced Settings"):
        a, b = st.columns(2, gap="medium")
        a.radio("Results use", list(MODELS), format_func=MODELS.get, horizontal=True, key="model",
                help="Early-window fit uses only the start of the flight and assumes nothing about drag. Choose the drag "
                     "model, which uses the whole flight, for low frame rates or long, clean flights.")
        b.slider("Early window (seconds)", 0.03, 0.5, step=0.01, key="window",
                 help="How much of the flight, after the first clear point, sets the angle and speed. Raise it to smooth "
                      "out jitter. Lower it to stay closer to the release. At least 6 points are always used, and a "
                      "window with fewer than 8 grows a little if that makes the result more certain.")
        st.markdown("**Confidence Limits**", help="How large a shot's likely error may be for each level. Anything worse than Fair is "
                    "Low Confidence. These limits never reject a shot.")
        a, b = st.columns(2, gap="medium")
        for place, key, label in ((a, "good_speed", "Good: Speed within (%)"), (b, "good_angle", "Good: Angle within (°)"),
                                  (a, "fair_speed", "Fair: Speed within (%)"), (b, "fair_angle", "Fair: Angle within (°)"),
                                  (a, "differ_note", "Note if the fits disagree by (%)"),
                                  (b, "differ_low", "Low Confidence if the fits disagree by (%)")):
            low, high = project.RANGES[key]
            place.number_input(label, float(low), float(high), step=0.5, key=key, format="%.1f")
finish()
