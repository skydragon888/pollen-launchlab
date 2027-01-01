# Pollen LaunchLab

**Wiffle Ball Launch Analyzer** · Version 3.0

Film your robot's launcher and measure how fast, at what angle, and how consistently it shoots.

1. **Film from the side.**
2. **Set the scale and ball color.**
3. **Get your results.**

The app is made for bright yellow 2.8-inch wiffle balls. It finds every shot in a video and measures its **launch angle** and **exit speed**.
When you run it on your own computer, your videos stay there and are not uploaded anywhere. There is also an
[online copy](#use-it-online), which works differently.

**New here?** Start the app and press **Try an Example**. It opens a finished sample, so you can see the results and click through each step.

## Start the app on your computer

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
.venv/bin/streamlit run app.py --server.address localhost
```

The first two lines are only needed once. You can also start it from another
folder, with the full location of `app.py`. The address tells the app that it runs on your own computer, and keeps it private. On Windows, use `.venv\Scripts\` instead of `.venv/bin/`.
FFmpeg is included through the `imageio-ffmpeg` package, so there is nothing else to install.

## Use it online

The same app can run on Streamlit Community Cloud, with nothing to install. A few things are different there:

- **Your video is sent to Streamlit's servers** to be analyzed. Avoid uploading videos that show people's faces.
- **It is deleted when you are done.** Your video and results are removed about 2 minutes after you close the page, and your video also when you
  open another one or when tracking fails. Press *Save Project* first if you want to keep your results.
- **Nobody else can see your work.** Every open page is separate.
- **Use clips of up to 400 MB,** which is about 50 seconds at 240 fps. If yours is larger, trim it to just the launches, or use the app on your own
  computer, where the limit is 2 GB. *Open From This Computer* is not available online.
- **You upload a video once.** It stays there while you change steps or settings. If you reload the page, you start over.
- **It is slower,** because visitors share a small computer. The page shows *Uploading* while your video is being sent, and then *Getting your video
  ready*. Ball suggestions come from short samples, when you reach step 3.
- **You can test the upload by itself.** Add `?uploadtest=1` to the end of the address. That page only receives a video, and shows its size, the time
  and the memory in use. It doesn't open or keep the video.

For private or long videos, run the app on your own computer.

**To put your own copy online,** choose these in Streamlit Community Cloud:

| Setting | Value |
|---|---|
| Branch | `main` |
| Main file path | `app.py` |
| Python version (in *Advanced settings*) | 3.12 or newer |

There is nothing else to set up. `requirements.txt` has everything, FFmpeg included.

**If your online copy is slow,** open *Manage app* at the bottom right of its page. The log has lines that start with `LAUNCHLAB`. They say how long each
part took and how much memory was in use, and for an upload also how much of the time the app was only waiting for data. They never have video names or personal information.

## Film it well

1. **Put the camera on a tripod**, facing the side of the ball's path.
2. **Fit the launcher and the whole arc in view.**
3. **Film at 240 fps if you can.** The app then sees the ball more often in each flight, and the ball blurs less.
4. **Hold a reference object in line with the ball's path** for a few seconds, then take it away. A reference object is anything of known
   length, such as a yardstick or a board you've measured.
5. **Don't move the camera.**

**The reference object must be as far from the camera as the ball.** If it is closer or farther away, all speeds are wrong. This is the most
common mistake.

More tips:

- Use bright light. At slow shutter speeds the ball smears into a faint streak that the app cannot find.
- Keep other bright yellow things out of the picture.
- Use the **original** video, by cable or by AirDrop with *All Photos Data* on. Edited or shared slow-motion copies often lose frames.
- If you can only film from an angle, use *Angled View* in step 2.

The app shows this list before you open a video. Later, open **How to Film** in the Video step.

## Use it

The app shows **one step at a time**. Use **Back** and **Next**, or click a step's name at the top. Your work is kept when you switch. If you
cannot press *Next* yet, the message beside it says what is missing. **Show All Steps** puts all steps on one page.

| Mark | Meaning |
|---|---|
| **Green check mark, Done** | Nothing needs your attention |
| **Yellow exclamation mark, Check This** | Something may be wrong. The step shows what |
| **Beige circle with a dot, To Do** | This step is not finished |
| **Gray circle, Not Ready Yet** | Finish an earlier step first |

1. **Video.** Upload a .mov, .mp4, .m4v, .avi or .mkv file (up to 2 GB on your own computer). For larger files, *Open From This Computer* reads the
   video where it is, without copying it. Then check the *true capture frame rate*: the rate the phone recorded at, not the rate the
   file plays at.
2. **Calibration.** Click two points on the reference object and type the real distance between them. It starts empty for a new video, and
   the app needs it before tracking.
   - Move the *Calibration Frame* slider, or use the buttons below it, to find a frame that shows the reference object.
   - *Set Vertical* (optional) corrects a tilted camera: click the top and bottom of something upright.
   - *Angled View* is for a camera that is off to one side. The reference object must then be an upright rectangle. Click its 4 corners in the
     order shown, and enter its width and height.
   - In *Set Distance* and *Set Vertical*, click to add a point, drag to move it, and click it again to remove it.
   - The distance and the vertical are separate. Each has its own *Undo*, *Redo* and *Clear*, and changing one never changes the other.
3. **Ball Color.** Click the ball. Then the right-hand mask should show it as one solid white blob. If not, adjust the sliders.
   - The app looks for frames with a ball in midair and starts on the first one. A dashed circle marks the likely ball.
   - Up to 5 such frames are marked with dots under the slider. Click a dot, or use *Previous Suggestion* and *Next Suggestion*.
   - The search takes a few seconds, up to half a minute for a long video. You can keep working meanwhile.
   - Once you move the slider yourself, the frame never moves by itself.
   - *Draw Region* limits the search to a box. You don't need it for speed.
4. **Find Shots.** Draw a box around the launcher, then press *Track All Shots*.
   - The controls are on the left, and the picture is on the right. In a narrow window, the picture comes first.
   - Only shots that start inside this **launch zone** count. Without one, bounces and balls seen twice may be counted too.
   - Check the box if the reference object was in line with the ball's path.
   - Optionally enter how many balls you launched. The app warns you if it counts a different number.
   - A bar shows the time left. **Cancel** stops tracking and keeps your earlier results. Changing something else on the page stops it too.
   - See [How long tracking takes](#how-long-tracking-takes).
5. **Results.** The averages come first, then **Things to Check**, charts, a table and trajectories.
   - Open *Things to Check* to see every warning in one place.
   - If something could make the speeds or angles wrong, a note under that average says so.
   - Click a shot in any graph to open it in step 6.
   - If a warning is about several shots, **Review These** goes through them one at a time.
6. **Review and Correct.** Pick a shot and check that the white dots follow the ball. You can delete a point, set where the flight starts and
   ends, split a joined shot, or make an overlay video.
   - *Previous Shot* and *Next Shot* go through the shots one by one.
   - *Exclude This Shot* leaves a shot out of the averages and charts. *Include This Shot* puts it back.
   - *Back to Results* returns to the same tab and zoom.

The **Ball Size** bar in steps 2, 3 and 5 compares the ball in the video with a real 2.80-inch ball. If they agree, the scale is right. Click it
for details. After you change a setting, it shows the old and new size for a few seconds.

### When a step says Check This

Each warning is shown in the step that causes it, with two buttons:

- **Go Fix This** opens the exact setting. Once the problem is fixed, the warning goes away by itself.
- **Mark as Checked** is for when you looked and it is fine. Press **Undo** to bring the warning back.

When no warnings are left, the step turns to *Done*.

- **A warning comes back** if you change a related setting or the video.
- **If it could affect speeds or angles,** a small note stays beside the results and in the PDF report, even after you mark it as checked.
- **Your marks are saved** with the project.

### Try an example

**Try an Example** in step 1 opens a finished sample. Its video is drawn by a computer, so its six launches are known exactly. A yellow
**Example** label shows while it is open. You can change anything in it. Your own work is put aside, and comes back when you press **Close
Example**. The example cannot be saved as a project.

### Another video from the same place

When you open another video, the app asks: **Is the camera in the same place as last time?**

- **Yes, Same Place** uses the last calibration, ball color and launch zone again. Each of those steps then shows *Check This*. Look
  at the picture, then press *Mark as Checked* if it still lines up.
- **No, Start Fresh** starts those steps again. If your other mode's video shares the calibration, that video keeps it, and this one gets
  separate settings.

The app only asks if the last video was calibrated and both videos have the same picture size.

### Good to know

Drag a box to move it, its edges or corners to resize it, or outside it to draw a new one. Press Esc to cancel a drag.

Less common options are under *Advanced Settings* in each step, and every setting has a **?** with an explanation.
The three-dot menu switches between light and dark colors.

### Save, open and print

These buttons are in the sidebar, under **Save & Open**, in both modes. A button that cannot be used yet says why below it.

| Button | What it does |
|---|---|
| **Save Project** | Saves all your work in both modes to one `.launchlab` file: settings, calibration, launch zone, tracked points, shots, your corrections and the results. Videos are not included, only their names and details |
| **Open Project** | Shows the saved results right away. The app asks for a video only when it needs one, such as to show pictures, track again or make an overlay, and warns you if you pick a different video |
| **Save Report (PDF)** | Downloads a letter-size report to print or share: averages, charts, every shot, calibration, ball size check and the latest drop test. The same button is in step 5 |
| **Save Settings**, **Load Settings** | Only the calibration, color, boxes and frame rate, to reuse with another video. Files saved by earlier versions still load |

Save the project before you close the app, because unsaved work is not kept.

*Print* in the three-dot menu prints all steps, without the controls. It prints the results tab that is open. For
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
| **Zoom by scrolling** | Click an empty place in the graph first. It gets a yellow outline until the mouse leaves it. Otherwise, scrolling moves the page |
| **Go back** | Double-click, or press **Reset** |
| **Review a shot** | Click its dot or line. In the *Rejected* tab, a click selects a path to add back instead |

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
| **Yellow ring** | In the flight, but not used for the speed and angle. Most are simply later than the early window |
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
- **Same problem on most shots?** If more than half of the shots share one, one message under *Things to Check* gives the likely cause.
- **Some problems cannot be put in the ±**, so they always give Low Confidence: fits that disagree by more than 15%, sudden speed changes,
  repeated frames, or a ball far outside the reference object in *Angled View*.
- **The ± cannot see every mistake.** It assumes that the calibration and frame rate are right. The ball's size reliably
  shows scale errors above 15%, but can miss smaller ones. So measure the distance where the balls fly, and do a Drop Test.

A shot is never rejected only because it has few points. Something seen in just one frame cannot be told apart from a speck, so
it is not listed.

Two more tags show what you changed: **Added Back** (green outline) and **Excluded** (red). They come after the confidence, such as
"Shot 12 · Good · Added Back".

**Shot counts** are the same everywhere: every shot except the ones you excluded. The line above the shot list says how many are excluded.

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

### How long tracking takes

A 2-minute phone video at 60 fps (6,903 frames, HDR) takes about 1 minute on a Mac with an M4 chip. Slower computers need longer.

- **No frame is skipped.** The app checks a small copy of every frame for movement, then measures the ball at full size only where something moved.
- **Yellow things that stay still are ignored,** such as wood, desks or a robot. A ball that passes in front of them is still followed.
- **Only a new color or region needs the video again.** Changing the launch zone, minimum travel, exit speed or fit settings reuses the ball
  positions. The app also remembers the last 4 color and region settings until you close it.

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
  piece is where gravity and drag say it should be. If both pieces
  clearly lie on one path, the shot only gets a small note. If the app is not sure, it asks you to check the shot, and the table says "Check".
  You can split any joined shot in step 6. A ball that bounces while out of sight is not joined, because its motion no longer matches.
- **Balls seen again.** A ball can leave over the top of the picture and come back. The app follows it, so it counts once, and measures only
  the launch. The table says "Seen again", and you can split it in step 6. A ball that looks bigger in front of something dark, such as a TV, is
  followed too, and its flight goes on. A bounce that is found later can still count as a shot, so draw a launch zone.
- **Shot count.** You get a warning if the count differs from the number of balls you entered.
- **Color too wide.** You get a warning if the color setting picks up so much that a ball could be missed. The app never changes the setting itself.
- **Moved camera.** The background is compared with the picture you calibrated on. A very plain background cannot be
  checked, and the app says so.
- **Scale.** The ball size check shows the middle value of several clear frames, and warns you, with likely causes, if the ball is more
  than 10% off. A reference object in the wrong place is the first one to check. Blurred balls are measured across their narrow side. In Angled View, the scale at the ball's position is used.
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
| 30 fps, no drag | 4 of 4 | 0.0% | 0.05° | 0.1% | 0.01° |
| 30 fps, drag | 4 of 4 | 0.6% | 0.10° | 0.0% | 0.01° |
| 60 fps, no drag | 4 of 4 | 0.1% | 0.03° | 0.0% | 0.01° |
| 60 fps, drag | 4 of 4 | 0.6% | 0.07° | 0.0% | 0.00° |
| 240 fps, no drag | 4 of 4 | 0.2% | 0.02° | 0.0% | 0.00° |
| 240 fps, drag | 4 of 4 | 0.9% | 0.10° | 0.0% | 0.00° |
| 60 fps, 3 balls in the air | 3 of 3 | 0.4% | 0.08° | 0.0% | 0.00° |
| 240 fps, 3 balls in the air | 3 of 3 | 0.5% | 0.09° | 0.0% | 0.00° |
| 60 fps, frames missing (VFR) | 4 of 4 | 0.6% | 0.06° | 0.0% | 0.00° |
| 60 fps, camera tilted 6° | 4 of 4 | 0.6% | 0.08° | 0.0% | 0.01° |
| 60 fps, heavy blur (1/120 s) | 4 of 4 | 0.7% | 0.06° | 0.0% | 0.01° |
| 240 fps played at 30, HEVC | 4 of 4 | 0.9% | 0.09° | 0.1% | 0.00° |
| 60 fps, angled view (30°) | 4 of 4 | 1.6% | 0.09° | 1.2% | 0.04° |
| 60 fps, leaves and re-enters | 2 of 2 | 0.4% | 0.04° | 0.0% | 0.00° |
| 60 fps, floor bounce | 2 of 2 | 0.2% | 0.01° | 0.0% | 0.00° |
| 60 fps, hidden behind a post | 2 of 2 | 0.3% | 0.02° | 0.0% | 0.01° |
| 240 fps, angled view (30°) | 4 of 4 | 1.7% | 0.15° | 1.2% | 0.04° |
| 240 fps, leaves and re-enters | 2 of 2 | 0.9% | 0.10° | 0.0% | 0.00° |
| 240 fps, floor bounce | 2 of 2 | 0.2% | 0.10° | 0.1% | 0.01° |
| 240 fps, hidden behind a post | 2 of 2 | 0.4% | 0.08° | 0.0% | 0.00° |
| 60 fps, flicker and glare | 4 of 4 | 0.6% | 0.10° | 0.0% | 0.01° |
| 240 fps, flicker and glare | 4 of 4 | 0.9% | 0.07° | 0.1% | 0.00° |

The angled view uses corners clicked to the nearest pixel, which causes most of its larger error.

Drop test (true value 32.2): 32.1 ft/s² at 30 fps, 32.1 ft/s² at 60 fps, 32.2 ft/s² at 240 fps.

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
| `app.py` | The page and its steps |
| `colors.py` | The one green, yellow and red used everywhere |
| `canvas.py`, `canvas.js` | Drawing on the video frame in the browser |
| `graph.js`, `chart.js` | Moving and zooming every graph, and drawing the charts |
| `review.py`, `picker.js`, `shottable.js`, `tracks.js`, `marks.js`, `outbox.js` | The shot list and shot table with tags, the Rejected tab, and the suggested frames |
| `uploading.js` | Online, how much of a video was sent, and the message for one that is too large |
| `video.py` | Fast decoding, FFmpeg conversion, frame timing |
| `online.py` | What is different online, and deleting the files of closed pages |
| `receiving.py` | Online, receiving uploads, the 400 MB limit and the timing log |
| `uploadtest.py` | The upload test page |
| `suggest.py` | Finding frames with a ball in midair |
| `tracker.py` | Detection, tracking, fits, drop test |
| `project.py` | Saving and opening project files |
| `report.py` | The PDF report |
| `synth.py`, `verify.py` | Synthetic videos and the accuracy check |
| `example/`, `make_example.py` | The example: a drawn video with its project, and the script that made them |
| `tests/` | Unit tests |
| `.streamlit/config.toml` | The upload limit on your own computer, and the light and dark colors |
| `.venv/`, `static/` | Created by the app. Safe to delete while it is stopped |
