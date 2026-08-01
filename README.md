# YouTube Gesture Controller + Screenshot-to-AI Tool

Control YouTube with hand gestures, and draw a box around anything on your
screen to instantly copy it to the clipboard for pasting into ChatGPT or
Gemini. Built with OpenCV, MediaPipe, PyQt5, and PyAutoGUI. **Windows only**
(the clipboard image code uses `pywin32`).

## 1. Install

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

> If `mediapipe` fails to install, make sure you're on a 64-bit Python
> between 3.8 and 3.11 (mediapipe support for very new Python versions
> lags behind releases).

## 2. Run

1. Open YouTube in your browser and start playing a video.
2. Run:
   ```bash
   python gesture_youtube_controller.py
   ```
3. Two things appear:
   - A small **webcam preview window** (for debugging/calibration — shows
     the detected gesture, draw-mode state, and cooldown timer).
   - A small **toolbar** in the top-right of your screen: `Draw`, `Erase`,
     `Screenshot`, `Quit`. Drag it anywhere by its background.

## 3. Gestures

| Gesture      | Effect                                            |
|--------------|----------------------------------------------------|
| ✊ Fist       | Play / Pause toggle (sends `k` to the browser)     |
| ✌️ Peace sign | Draws on screen, tracing your index fingertip — **only while "Draw" mode is armed** on the toolbar |

The fist gesture has a ~1.2s cooldown so holding it doesn't spam toggles.

## 4. Capturing a region for AI feedback

1. Click **Draw** on the toolbar to arm gesture-drawing.
2. Hold up a peace sign and move your hand to trace a scribble/box around
   whatever's on screen you want AI feedback on (a chart, a paused video
   frame, some code, etc.).
3. Click **Screenshot**. The tool:
   - hides the drawing overlay so your scribble isn't in the image,
   - grabs just the bounding box around what you drew from the real
     screen,
   - copies that image to your clipboard,
   - restores the drawing.
4. Switch to ChatGPT or Gemini and paste with **Ctrl+V** into the chat box.
5. Click **Erase** to clear the drawing before starting a new capture.

## Notes & troubleshooting

- **Click-through overlay**: the full-screen drawing layer is
  click-through, so your mouse always reaches YouTube/the browser
  normally — only the toolbar itself captures clicks.
- **Multi-monitor / display scaling**: coordinates are mapped using your
  primary monitor's resolution. If Windows display scaling is set above
  100%, drawing may be slightly offset from your hand position — set
  scaling to 100% for best accuracy, or adjust `screen_w`/`screen_h` in
  `main()`.
- **Play/pause not working**: make sure the YouTube tab/player has focus
  (click it once) — `pyautogui.press('k')` sends a real keypress to
  whatever window is focused.
- **Nothing detected in the webcam window**: check `CAM_INDEX` at the top
  of the script (try `1` if you have multiple cameras), and make sure
  no other app is holding the webcam.
- Press **`q`** in the webcam preview window, or click **Quit** on the
  toolbar, to close everything cleanly.

## Roadmap ideas (from the original project)

- Swipe gesture recognition (e.g. seek forward/back)
- Custom gesture training module
- Browser extension for tighter YouTube integration
