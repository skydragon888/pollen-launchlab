"""The example that comes with the app: drawn, complete, and with the right results."""
import zipfile

import numpy as np

import make_example
import project
import tracker as tr
import video as vid

FILM, FILE = make_example.FOLDER / "example.mp4", make_example.FOLDER / "example.launchlab"


def test_the_example_belongs_to_its_video_and_names_no_folder():
    own = project.load(FILE.read_bytes())["state"]["own"]["Launch Analyzer"]
    assert own["file_id"] == vid.fingerprint(FILM) and own["video_name"] == make_example.NAME
    assert b"/Users/" not in zipfile.ZipFile(FILE).read("project.json")


def test_the_example_measures_its_known_launches():
    state = project.load(FILE.read_bytes())["state"]
    own, shared = state["own"]["Launch Analyzer"], state["settings"]["shared"]
    geom = tr.Geometry(float(np.hypot(*np.subtract(*shared["points"]))) / shared["inches"], 0.0)
    t = vid.frame_times(own["video"], shared["fps_choice"]).t
    tracks = tr.link_tracks(own["detections"], t, geom, shared["size"], own["zone"])
    shots, rejected = tr.sort_tracks(tracks, t, geom, zone=own["zone"])
    balls, _ = make_example.balls()
    assert len(shots) == len(balls) and len(rejected) == 1
    for shot, ball in zip(shots, balls):
        _, _, vx, vy = ball.state(t[shot.frames[0]])
        assert abs(shot.early.speed / np.hypot(vx, vy) - 1) < 0.02
        assert abs(shot.early.angle - np.degrees(np.arctan2(vy, vx))) < 1
        assert shot.grade().level == tr.GOOD
