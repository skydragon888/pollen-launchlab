# Pollen LaunchLab

**Wiffle Ball Launch Analyzer**

A local Streamlit app that measures the **launch angle** and **exit speed** of bright yellow 2.8-inch wiffle balls
from video. It finds every shot in a clip, fits its flight, and reports how consistent the shots are.
Videos are processed on your computer and are not uploaded anywhere.

## Start the app

Keep all the files together in one folder. It can be anywhere on your computer.

### Mac (macOS 15 or later)

1. Install Python 3.12 to 3.15 if you do not have it: open https://www.python.org/downloads/macos/, download the
   *macOS 64-bit universal2 installer* for Python 3.15, open it and follow the steps.
2. Double-click **Start Pollen LaunchLab.command**.
3. The first start installs what the app needs. This takes a few minutes and needs the internet. Later starts are quick.
4. The app opens in your browser. Keep the Terminal window open while you use it, and close it to stop the app.

**If your Mac shows a security warning** ("Apple could not verify..."):

1. Close the warning with *Done*. Do not choose *Move to Trash*.
2. Open *System Settings > Privacy & Security* and scroll down to *Security*.
3. Next to the message about "Start Pollen LaunchLab.command", choose **Open Anyway**, and confirm.

If it says you do not have permission to open the file, open Terminal, type `chmod +x ` with a space after it, drag the start file
into the window, and press Return. If your Mac asks whether Terminal may use the folder, choose *Allow*.

### Windows (64-bit Windows 10 or 11)

1. Install Python 3.12 to 3.15 if you do not have it: open https://www.python.org/downloads/windows/, download the
   *Windows installer (64-bit)* for Python 3.15, open it, tick **Add python.exe to PATH**, and choose *Install Now*.
2. If you got the app as a ZIP file, right-click it and choose **Extract All** first.
3. Double-click **Start Pollen LaunchLab.bat**. The first start installs what the app needs, as on a Mac.
4. Keep the black window open while you use the app, and close it to stop the app.

**If Windows shows a security warning** ("Windows protected your PC"): choose **More info**, then **Run anyway**. If the firewall asks
about Python, you can choose *Cancel*, because the app is only used from your own computer.

Only skip these warnings for a copy that came from someone you trust.

If something goes wrong, the window stays open and says why. Starting the app twice is fine: the second time only opens the page.

### Or start it from a terminal

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

The first two lines are only needed once. On Windows, use `.venv\Scripts\` instead of `.venv/bin/`.
FFmpeg is included through the `imageio-ffmpeg` package, so there is nothing else to install.

## Film it well

- Put the phone **side-on** to the flight, still and level, and as far back as practical. If you can only film from an
  angle, use *Angled View* (below).
- **Use slow motion (120 or 240 fps).** Higher fps is more accurate, because the app sees the ball more often in each flight and the ball
  blurs less.
- Use bright light. A fast shutter matters: at slow shutter speeds the ball smears into a faint streak
  that the color mask cannot find.
- Hold a ruler or yardstick (or stand the rectangle, for *Angled View*) **where the ball flies**, at the same distance from the camera
  as the ball. If it is closer or farther away, all speeds are wrong. This is the most common mistake.
- Film the ruler for a few seconds at the start of the video. Then take it away and launch without moving the camera.
- Keep the release point in the frame, and other bright yellow objects out of it.
- Transfer the **original** clip, by cable or by AirDrop with *All Photos Data* on. Edited or shared slow-motion copies often
  lose frames or contain speed ramps.

## Use it

1. **Video.** Upload a .mov, .mp4, .m4v, .avi or .mkv file (up to 2 GB). For larger files, *Open From This Computer* reads the
   video where it is, without copying it. Then confirm the *true capture frame rate*, which is the rate the phone
   recorded at, not the rate the file plays at.
2. **Calibration.** Choose a method:
   - **Side View.** *Set Distance*: click two points and enter the real distance in inches. *Set Vertical* (optional): click the
     top and bottom of something plumb to correct a tilted camera.
   - **Angled View.** Stand an upright rectangle, such as a board or door frame, in the ball's flight plane. Click its
     corners in the order shown, then enter its width and height. This replaces both Side View tools.

   Pictures at the top of this step show where the ruler or rectangle must be. Use the slider, or the buttons below it, to find a frame
   that shows it. Drag any point to adjust it. *Undo* and *Redo* step through your changes.

   The **Ball Size** bar at the top of the page then compares the ball in the video with a real 2.80-inch ball. It stays
   visible while you scroll. Click it for the full details, which are also shown beside the masks in step 3. After you change a
   setting, it shows the old and new size for a few seconds. If there is no size yet, it says what to do next.
3. **Ball Color.** The app looks for clear frames with a ball in midair and starts on the first one. A dashed circle marks the likely
   ball. **Click the ball** to set its color, then adjust the sliders until the right-hand mask shows one solid blob per ball.
   *Draw Region* limits the search to a box.
   - Up to 5 such frames are marked with dots under the slider. Click a dot to go to its frame, or use *Previous Suggestion* and
     *Next Suggestion*. The yellow dot is the one you are looking at.
   - The search starts by itself. It takes a few seconds, up to half a minute for a long video with few balls. It runs once per video, and
     the project file keeps the result.
   - The slider still works as usual. Once you use it, the frame never moves by itself. If no ball is found, the app says so and starts on
     the first frame.
4. **Find Shots.**
   - **Draw a launch zone** around the launcher (recommended). Only shots that start inside it count. You can skip it, but then bounces and
     balls seen twice may be counted as extra shots.
   - Optionally enter how many balls you launched.
   - **Check the box** if the ruler was in line with the ball's path. If you leave it empty, the results show a warning.
   - Press *Track All Shots*.
5. **Results.** Averages, standard deviations (also as a percent of the average), charts, a table with CSV export, and trajectories.
6. **Review and Correct.** Pick a shot from the list, where a tag shows the confidence of each one. Click a tracked point to delete or restore it, set where the flight
   starts and ends, exclude shots, split a joined shot, or make an overlay video.

Drag a box to move it, its edges or corners to resize it, or outside it to draw a new one. Press Esc to cancel a drag.

Less common options are under *Advanced Settings* in each step, and every setting has a **?** with an explanation.
The three-dot menu switches between light and dark colors.

### Save, open and print

These buttons are in the sidebar, under **Save & Open**, in both modes. A button that cannot be used yet says why below it.

| Button | What it does |
|---|---|
| **Save Project** | Saves all your work in both modes to one `.launchlab` file: settings, calibration, launch zone, tracked points, shots, your corrections and the results. Videos are not included, only their names and details |
| **Open Project** | Shows the saved results right away. The app asks for a video only when it needs one, such as to show pictures, track again or make an overlay, and warns you if you pick a different video |
| **Save Report (PDF)** | Downloads a letter-size report to print or share: averages, charts, every shot, calibration, ball size check and the latest drop test. The same button is beside the results |
| **Save Settings**, **Load Settings** | Only the calibration, color, boxes and frame rate, to reuse with another video. Files saved by earlier versions still load |

Save the project before you close the app, because unsaved work is not kept.

*Print* in the three-dot menu prints the page itself, without the controls. It prints the results tab that is open. For
sharing results, the PDF report is the better choice.

### Two modes, two videos

*Launch Analyzer* and *Drop Test* each keep their own video, tracking and results, so you can switch between them freely. They
share the frame rate, calibration and ball color. If the two videos were filmed differently, turn on **Use Separate Settings for
This Video** in step 1. The search region is always separate, because a drop and a launch cross different parts of the picture.

### Moving and zooming a graph

Every graph works the same way, and none of it needs the keyboard:

| To do this | Do this |
|---|---|
| **Move** | Drag |
| **Zoom** | Pinch on a trackpad, or press **+** and **−** |
| **Zoom by scrolling** | Click the graph first. It gets a yellow outline until the mouse leaves it. Otherwise, scrolling moves the page |
| **Go back** | Double-click, or press **Reset** |

A graph stops at the edge of its data, so you cannot get lost.

### Charts by shot

Every shot in the averages is a dot at its own number. Point at a dot to see its shot number, value and confidence. The axis labels as many shot numbers as fit, and adds more when you zoom in. The dashed line is the average,
and the shaded band is one standard deviation above and below it. Hollow dots are Low Confidence. The PDF report has the same charts.

### Shot table and trajectories

- **Shot Table.** It has the same tags as the shot list in step 6. Click a column title to sort: up, down, then back to shot order.
- **Trajectories.** The shot chosen in step 6 is highlighted. The solid line, *Used for Speed and Angle*, is the early window. The thin dashed
  line, *Full Flight*, is the drag model over the whole flight. Other shots show only their early window. Across and up have
  the same scale, so the arcs have their true shape.
- **Only points?** Then the drag model does not follow that shot well: more than 1 in 10 points are over a ball's width (2.8 in) away from it.
  Spin, or flight toward or away from the camera, can cause this. It does not change the speed or angle.

### Where a flight starts and ends

A flight goes from the release until the ball lands, bounces, hits something or leaves the picture. The picture in step 6 shows every point:

| Point | Meaning |
|---|---|
| **White** | Used for the speed and angle |
| **Orange ring** | In the flight, but not used for the speed and angle. Most are simply later than the early window |
| **Gray ring** | Outside the flight. **Click it to see why** |
| **Red cross** | Deleted by you |

- **Is an end wrong?** Choose *Set First Point* or *Set Last Point* and click a point. You can also move the two ends of the *First and last
  flight point* slider, or click a gray point and press *Start Here* or *End Here*.
- **Undo** takes back your last change to the shot. **Reset** removes all of them.
- **A ball may look bigger or smaller for a moment**, because of blur or a dark background. It stays in the flight as long as its center is
  on the path. If its center is off the path, it is probably half hidden or touching another ball, so it is not measured.
- **A short gap or a bad point or two does not end a flight.**
- A ball cut off by the edge of the picture is not drawn, because its center cannot be measured.

### Standard deviation as a percent

The standard deviation shows how much your shots vary. Beside it is the same number as a percent of the average, such as
**± 1.2 ft/s (4.8%)**. Lower means more consistent.

- **Formula:** standard deviation ÷ average × 100.
- **Not Available** means that there are fewer than 2 shots, or that the average is too close to 0 (below 1° or 1 ft/s).
- It is also in the PDF report and in the summary CSV.

### Confidence: how accurate is each shot?

Every speed and angle comes with its likely error:

> Exit Speed: **20.4 ± 0.3 ft/s**<br>
> Launch Angle: **63.5° ± 0.4°**

The ± number is the likely measurement error for this one shot. It is not the standard deviation, which shows how much your shots vary
from each other. About 9 times in 10, the true value is inside the ±.
The app works the error out from the number of points, the time they cover, their scatter and the blur. It also gets larger if the
ball's size shows that the scale is off.

| Level | Speed within | Angle within | What you see | In the averages |
|---|---|---|---|---|
| **Good** | 5% | 2° | Green tag | Yes |
| **Fair** | 10% | 4° | Gray tag | Yes |
| **Low Confidence** | Worse than that | Worse than that | Yellow tag | Yes, unless you turn off *Include Low Confidence Shots* |
| **Needs Review** | – | – | Yellow tag. There is too little for a speed or angle, or to tell whether it flies like a ball. Or a shot you added back hardly moved or has a ± above half of its speed | No |

- **Every shot has one of these tags:** in the shot list, above its picture in step 6, and in the *Shot Table* tab. The PDF report and the
  shots CSV include it too.
- **Want to know why?** In step 6, point at the tag above the picture. For anything but Good, it shows the reason.
- **Confidence never rejects a shot.** It only says how accurate the measurement is.
- **You can change the limits** under *Advanced Settings* in step 5.
- **Same problem on most shots?** If more than half of the shots share one, a single message at the top of step 5 gives the likely cause.
- **Some problems cannot be put in the ±**, so they always give Low Confidence: fits that disagree by more than 15%, sudden speed changes,
  repeated frames, or a ball far outside the calibration rectangle.
- **The ± cannot see every mistake.** It assumes that the calibration and frame rate are right. The ball's size reliably
  shows scale errors above 15%, but can miss smaller ones. So measure the distance where the balls fly, and do a Drop Test.

A shot is never rejected only because it has few points. Something seen in just one frame cannot be told apart from a speck, so
it is not listed.

Two more tags show what you changed: **Added Back** (green outline) and **Excluded** (red). They come after the confidence, such as
"Shot 12 · Good · Added Back". The line above the shot list counts all tags.

### Lighting, glare and reflections

The app checks that each shot moves like a flying ball.

| What it checks | What fails |
|---|---|
| **Smooth path** | A reflection that jumps around. One bounce is fine |
| **Gravity** | A path that does not curve down, or curves far too much. The limits are wide, to allow for air drag, small calibration errors and balls that fly toward or away from the camera |
| **Steady size** | A blob that keeps changing its size suddenly |

- **Clear failures** move to the *Rejected* tab with the reason **Doesn't Move Like a Ball**. You can add them back like any other track.
- **Too few points to tell?** The shot stays, marked **Needs Review**. It is never rejected for having few points.
- **Flashes are ignored completely.** If a ball-colored spot appears but the picture there hardly changes, or it blinks at one place, it is
  light and not a ball. Things that sit still, such as wood close to the ball's color, cannot form a shot either.
- **Gravity looks wrong in every shot?** Then the frame rate or calibration is probably wrong, so the shots stay and are marked Needs Review.

Projects from version 2.4 or earlier get most of this right away. Track the video again to also filter out the flashes.

### Rejected tracks

The *Rejected* tab shows every track that was not counted, drawn over the video and listed in a table with the reason.

- **Point** at a path to see its ID, time, reason, distance, speed and number of points. If several paths run through the same spot, the
  message names the others too.
- **Click** paths or table rows to select them, as many as you like. Then press *Add Back Selected*. *Undo* takes it back.
- **Filter** by reason or time, or turn on *Show Selected Only*.
- **Tracks you add back are measured like any other shot**, with a ± and flight points you can change in step 6. If the ball waited in the
  launcher first, only the flight is used. With 2 or 3 points, the app assumes normal gravity and marks the shot Low Confidence.
  Only a track with fewer than 2 clear points has no result.
- Tracks you added back turn green and stay in the list, so every track keeps its ID. Select one and press *Reject Again* to remove it.

### Checks the app makes for you

- **Joined shots.** If a ball leaves the frame and comes back, or is hidden for a moment, the pieces become one shot when the later
  piece is where gravity and drag say it should be. Joined shots are marked "Check", and you can split them. A ball that
  bounces while out of sight is not joined, because its motion no longer matches.
- **Balls seen again.** A ball can leave over the top of the picture and come back. The app follows it, so it counts once, and measures only
  the launch. The table says "Seen again", and you can split it in step 6. A ball that looks bigger in front of something dark, such as a TV, is
  followed too, and its flight goes on. A bounce that is found later can still count as a shot, so draw a launch zone.
- **Shot count.** You get a warning if the count differs from the number of balls you entered.
- **Moved camera.** The background is compared with the picture you calibrated on. A very plain background cannot be
  checked, and the app says so.
- **Scale.** The ball size check shows the middle value of several clear frames, and warns you, with likely causes, if the ball is more
  than 10% off. A ruler in the wrong place is the first one to check. Blurred balls are measured across their narrow side. In Angled View, the scale at the ball's position is used.
- **Different videos.** You get a warning if the two modes' videos differ in frame rate or resolution.

### Drop Test

Choose *Drop Test* in the sidebar and film a ball released from rest, ideally falling 4 feet or more. The app checks that its early
acceleration is within 5% of 32.2 ft/s². If not, it shows what scale error or frame rate would explain the difference.
It is the best single check of your setup, because it tests the calibration and frame rate together. *Launch Analyzer* shows
the latest result, and tells you to redo it if the frame rate or calibration has changed since.

## How speed and angle are measured

Both are measured at the **first clear point**: the first frame after release in which the whole ball is visible. The
angle is relative to horizontal in the direction of travel, and negative means downward. There are two fits:

| Fit | What it does | When to use it |
|---|---|---|
| **Early window** (default) | Separate quadratics for x(t) and y(t) over the first 0.15 s, or at least 6 points | General use. It assumes nothing about drag |
| **Drag model** | Gravity plus drag proportional to speed squared, up to the first impact | Low frame rates, or long clean flights |

Both ignore outliers. Curving flight from spin (lift) is not modeled.

- **Few points.** If the early window has fewer than 8 usable points, it grows by up to 60%, but only if that makes the result more certain.
  The app says so when it happens. At 30 fps, 0.15 s holds only 6 points.
- **Fits that disagree.** If the two speeds differ by more than 7%, you see a note. Above 15%, the shot is Low Confidence. If one fit is
  higher every time, the cause is usually shared: a moved camera, balls flying toward or away from it, or a wrong scale or frame rate.
- **No speed or angle.** This happens with fewer than 4 clear points, if the ball's size changes too much from frame to frame, or if the
  likely error is more than half the speed.

## Accuracy on synthetic video

`verify.py` renders videos with known launches and runs the full pipeline on them, using exact calibration points. The
balls have holes, glare, motion blur and floor bounces, and start hidden behind a launcher. These are the worst errors in each case:

| Case | Shots counted | Early window: speed | angle | Drag model: speed | angle |
|---|---|---|---|---|---|
| 30 fps, no drag | 4 of 4 | 0.2% | 0.07° | 0.0% | 0.01° |
| 30 fps, drag | 4 of 4 | 0.6% | 0.11° | 0.0% | 0.01° |
| 60 fps, no drag | 4 of 4 | 0.2% | 0.10° | 0.0% | 0.01° |
| 60 fps, drag | 4 of 4 | 0.6% | 0.20° | 0.0% | 0.00° |
| 240 fps, no drag | 4 of 4 | 0.2% | 0.06° | 0.0% | 0.00° |
| 240 fps, drag | 4 of 4 | 0.9% | 0.14° | 0.0% | 0.00° |
| 60 fps, 3 balls in the air | 3 of 3 | 0.4% | 0.12° | 0.1% | 0.01° |
| 240 fps, 3 balls in the air | 3 of 3 | 0.5% | 0.05° | 0.0% | 0.00° |
| 60 fps, frames missing (VFR) | 4 of 4 | 0.6% | 0.20° | 0.0% | 0.01° |
| 60 fps, camera tilted 6° | 4 of 4 | 0.6% | 0.21° | 0.1% | 0.01° |
| 60 fps, heavy blur (1/120 s) | 4 of 4 | 0.5% | 0.19° | 0.1% | 0.01° |
| 240 fps played at 30, HEVC | 4 of 4 | 0.9% | 0.07° | 0.1% | 0.00° |
| 60 fps, angled view (30°) | 4 of 4 | 1.7% | 0.18° | 1.2% | 0.04° |
| 60 fps, leaves and re-enters | 2 of 2 | 0.5% | 0.10° | 0.0% | 0.00° |
| 60 fps, floor bounce | 2 of 2 | 0.3% | 0.21° | 0.1% | 0.00° |
| 60 fps, hidden behind a post | 2 of 2 | 0.4% | 0.10° | 0.0% | 0.01° |
| 240 fps, angled view (30°) | 4 of 4 | 1.9% | 0.20° | 1.2% | 0.04° |
| 240 fps, leaves and re-enters | 2 of 2 | 1.0% | 0.09° | 0.0% | 0.00° |
| 240 fps, floor bounce | 2 of 2 | 0.2% | 0.19° | 0.0% | 0.01° |
| 240 fps, hidden behind a post | 2 of 2 | 0.4% | 0.15° | 0.0% | 0.00° |
| 60 fps, flicker and glare | 4 of 4 | 0.7% | 0.20° | 0.0% | 0.01° |
| 240 fps, flicker and glare | 4 of 4 | 0.8% | 0.08° | 0.0% | 0.00° |

The angled view uses corners clicked to the nearest pixel, which causes most of its larger error.

Drop test (true value 32.2): 32.4 ft/s² at 30 fps, 32.4 ft/s² at 60 fps, 32.2 ft/s² at 240 fps.

The ± was checked too, on 157 random launches in synthetic videos at 30 to 240 fps with different blur, over a third of them noisy and very
short. The true speed was inside the ± in 92% of them, and the true angle in 96%.

Real footage will do worse, because calibration clicks, lens distortion, lighting and flight toward or away from the
camera all add error. The drag model looks nearly perfect here partly because the simulator uses the same drag law.

## Tests

```
.venv/bin/python verify.py            # accuracy table, a minute or more
.venv/bin/python verify.py angled     # only some cases
.venv/bin/pip install pytest          # once
.venv/bin/python -m pytest tests      # unit tests
```

## Files

| File | Purpose |
|---|---|
| `Start Pollen LaunchLab.command`, `.bat` | Start the app with a double-click, on a Mac or on Windows |
| `start.py` | What both start files run: first-time setup, then the app |
| `app.py` | Interface |
| `canvas.py`, `canvas.js` | Drawing on the video frame in the browser |
| `graph.js`, `chart.js` | Moving and zooming every graph, and drawing the charts |
| `review.py`, `picker.js`, `shottable.js`, `tracks.js`, `marks.js`, `outbox.js` | The shot list and shot table with tags, the Rejected tab, and the suggested frames |
| `video.py` | Decoding, FFmpeg conversion, frame timing |
| `suggest.py` | Finding frames with a ball in midair |
| `tracker.py` | Detection, tracking, fits, drop test |
| `project.py` | Saving and opening project files |
| `report.py` | The PDF report |
| `synth.py`, `verify.py` | Synthetic videos and the accuracy check |
| `tests/` | Unit tests |
| `.streamlit/config.toml` | Upload limit, and the light and dark colors |
| `.venv/`, `static/` | Created by the app. Safe to delete while it is stopped |
