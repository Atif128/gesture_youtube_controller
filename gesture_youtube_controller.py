"""
Real-Time YouTube Gesture Controller + Screenshot-to-AI Tool
=============================================================

Control YouTube playback with hand gestures and draw a region on screen
to capture it straight to your clipboard for pasting into ChatGPT/Gemini.

GESTURES
    Fist          -> Play / Pause toggle (sends 'k' to the browser)
    Peace sign    -> Draw on screen (only while "Draw" mode is armed
                     from the toolbar)

TOOLBAR (small floating window, top-right, draggable)
    Draw       -> arm/disarm gesture-drawing
    Erase      -> clear everything you've drawn
    Screenshot -> hides the drawing, grabs just the region you drew
                  around from the real screen, copies it to the
                  clipboard, then restores the drawing
    Quit       -> close everything cleanly

REQUIREMENTS (Windows only - see requirements.txt)
    pip install opencv-python mediapipe pyautogui PyQt5 Pillow pywin32 numpy

USAGE
    1. Open YouTube in your browser and start a video.
    2. Run:  python gesture_youtube_controller.py
    3. Hold your hand up to the webcam. Make a fist to play/pause.
    4. Click "Draw" on the toolbar, then hold up a peace sign and move
       your hand to draw a box/scribble around whatever you want to
       capture on screen.
    5. Click "Screenshot". The region is copied to your clipboard.
    6. Switch to ChatGPT or Gemini and paste (Ctrl+V) into the chat box.
"""

import sys
import time
import io

import cv2
import mediapipe as mp
import numpy as np
import pyautogui

from PIL import ImageGrab

import win32clipboard
import win32con

from PyQt5.QtWidgets import QApplication, QWidget, QPushButton, QVBoxLayout, QLabel
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt5.QtGui import QPainter, QPen, QColor

# ----------------------------------------------------------------------
# Tunables
# ----------------------------------------------------------------------
PLAY_PAUSE_KEY = "k"          # YouTube's universal play/pause shortcut
PLAY_PAUSE_COOLDOWN = 1.2     # seconds between fist toggles
CAM_INDEX = 0
STROKE_PADDING = 25           # px padding added around the drawn bbox
STROKE_COLOR = QColor(255, 60, 60, 230)
STROKE_WIDTH = 6

# Landmark ids (MediaPipe Hands, 21 points per hand)
TIP_IDS = {"index": 8, "middle": 12, "ring": 16, "pinky": 20}
PIP_IDS = {"index": 6, "middle": 10, "ring": 14, "pinky": 18}

pyautogui.FAILSAFE = False  # this app doesn't use the mouse; avoid surprise aborts


# ----------------------------------------------------------------------
# Gesture helpers
# ----------------------------------------------------------------------
def fingers_up(landmarks):
    """Return dict of {finger_name: bool} for index/middle/ring/pinky.
    Thumb is intentionally skipped - its up/down logic depends on
    handedness and is unreliable for a quick fist/peace classifier."""
    up = {}
    for name, tip_id in TIP_IDS.items():
        pip_id = PIP_IDS[name]
        # Smaller y = higher on the image. Extended finger's tip is
        # above (smaller y than) its pip joint.
        up[name] = landmarks[tip_id].y < landmarks[pip_id].y
    return up


def classify_gesture(landmarks):
    """Returns 'fist', 'peace', or None."""
    up = fingers_up(landmarks)
    if not any(up.values()):
        return "fist"
    if up["index"] and up["middle"] and not up["ring"] and not up["pinky"]:
        return "peace"
    return None


# ----------------------------------------------------------------------
# Worker thread: webcam capture + MediaPipe hand tracking
# ----------------------------------------------------------------------
class GestureWorker(QThread):
    play_pause_signal = pyqtSignal()
    draw_point_signal = pyqtSignal(int, int)   # screen-space x, y
    draw_end_signal = pyqtSignal()             # break the current stroke
    quit_signal = pyqtSignal()

    def __init__(self, screen_w, screen_h, parent=None):
        super().__init__(parent)
        self.screen_w = screen_w
        self.screen_h = screen_h
        self._running = True
        self.draw_mode_enabled = False   # toggled by the toolbar's Draw button

    def stop(self):
        self._running = False

    def run(self):
        mp_hands = mp.solutions.hands
        mp_draw = mp.solutions.drawing_utils

        hands = mp_hands.Hands(
            static_image_mode=False,
            max_num_hands=1,
            min_detection_confidence=0.7,
            min_tracking_confidence=0.6,
        )

        cap = cv2.VideoCapture(CAM_INDEX)
        last_fist_time = 0.0
        was_drawing = False  # so we know when a peace-sign stroke has ended

        while self._running and cap.isOpened():
            ok, frame = cap.read()
            if not ok:
                continue

            frame = cv2.flip(frame, 1)  # mirror for a natural feel
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = hands.process(rgb)

            gesture = None
            if result.multi_hand_landmarks:
                hand_landmarks = result.multi_hand_landmarks[0]
                mp_draw.draw_landmarks(frame, hand_landmarks, mp_hands.HAND_CONNECTIONS)
                gesture = classify_gesture(hand_landmarks.landmark)

                if gesture == "peace" and self.draw_mode_enabled:
                    tip = hand_landmarks.landmark[TIP_IDS["index"]]
                    # tip.x is already mirror-corrected because we flipped the frame
                    sx = int(tip.x * self.screen_w)
                    sy = int(tip.y * self.screen_h)
                    self.draw_point_signal.emit(sx, sy)
                    was_drawing = True
                else:
                    if was_drawing:
                        self.draw_end_signal.emit()
                    was_drawing = False

                if gesture == "fist":
                    now = time.time()
                    if now - last_fist_time > PLAY_PAUSE_COOLDOWN:
                        self.play_pause_signal.emit()
                        last_fist_time = now
            else:
                if was_drawing:
                    self.draw_end_signal.emit()
                was_drawing = False

            # small debug/preview window
            cooldown_left = max(0.0, PLAY_PAUSE_COOLDOWN - (time.time() - last_fist_time))
            status = f"Gesture: {gesture or '-'}  |  Draw mode: {'ON' if self.draw_mode_enabled else 'off'}  |  cooldown: {cooldown_left:0.1f}s"
            cv2.putText(frame, status, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            cv2.putText(frame, "Press 'q' in this window to quit", (10, frame.shape[0] - 15),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
            cv2.imshow("Gesture Controller - webcam preview", frame)

            if cv2.waitKey(1) & 0xFF == ord("q"):
                self._running = False
                self.quit_signal.emit()
                break

        cap.release()
        cv2.destroyAllWindows()
        hands.close()


# ----------------------------------------------------------------------
# Full-screen, click-through drawing overlay
# ----------------------------------------------------------------------
class DrawingOverlay(QWidget):
    """Transparent full-screen window used only to render what the user
    draws with the peace-sign gesture. WA_TransparentForMouseEvents makes
    it click-through, so it never blocks clicks on YouTube/the browser
    underneath - only the gesture (or the toolbar) can affect it."""

    def __init__(self, screen_w, screen_h):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(0, 0, screen_w, screen_h)

        self.strokes = [[]]  # list of strokes; each stroke is a list of (x, y)

    def add_point(self, x, y):
        self.strokes[-1].append((x, y))
        self.update()

    def end_stroke(self):
        if self.strokes[-1]:
            self.strokes.append([])

    def clear(self):
        self.strokes = [[]]
        self.update()

    def has_content(self):
        return any(len(s) >= 2 for s in self.strokes)

    def bounding_box(self):
        """Bounding box (x1, y1, x2, y2) around everything drawn, padded
        and clipped to the screen."""
        xs, ys = [], []
        for stroke in self.strokes:
            for x, y in stroke:
                xs.append(x)
                ys.append(y)
        if not xs:
            return None
        x1 = max(0, min(xs) - STROKE_PADDING)
        y1 = max(0, min(ys) - STROKE_PADDING)
        x2 = min(self.width(), max(xs) + STROKE_PADDING)
        y2 = min(self.height(), max(ys) + STROKE_PADDING)
        if x2 <= x1 or y2 <= y1:
            return None
        return (x1, y1, x2, y2)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(STROKE_COLOR, STROKE_WIDTH, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        for stroke in self.strokes:
            for i in range(1, len(stroke)):
                painter.drawLine(stroke[i - 1][0], stroke[i - 1][1], stroke[i][0], stroke[i][1])

        bbox = self.bounding_box()
        if bbox:
            painter.setPen(QPen(QColor(255, 60, 60, 130), 2, Qt.DashLine))
            x1, y1, x2, y2 = bbox
            painter.drawRect(x1, y1, x2 - x1, y2 - y1)


# ----------------------------------------------------------------------
# Small floating, draggable toolbar
# ----------------------------------------------------------------------
class Toolbar(QWidget):
    def __init__(self, overlay: DrawingOverlay, worker: GestureWorker):
        super().__init__()
        self.overlay = overlay
        self.worker = worker
        self._drag_pos = None

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet("""
            QWidget#panel {
                background-color: rgba(30, 30, 30, 220);
                border-radius: 10px;
            }
            QPushButton {
                background-color: rgba(60, 60, 60, 230);
                color: white;
                border-radius: 6px;
                padding: 6px;
                font-size: 12px;
            }
            QPushButton:hover { background-color: rgba(90, 90, 90, 230); }
            QLabel { color: white; font-size: 11px; }
        """)

        self.panel = QWidget(self)
        self.panel.setObjectName("panel")

        self.draw_btn = QPushButton("Draw: OFF")
        self.erase_btn = QPushButton("Erase")
        self.screenshot_btn = QPushButton("Screenshot")
        self.quit_btn = QPushButton("Quit")
        self.status_label = QLabel("")

        self.draw_btn.clicked.connect(self.toggle_draw_mode)
        self.erase_btn.clicked.connect(self.erase)
        self.screenshot_btn.clicked.connect(self.take_screenshot)
        self.quit_btn.clicked.connect(self.quit_app)

        layout = QVBoxLayout(self.panel)
        layout.addWidget(self.draw_btn)
        layout.addWidget(self.erase_btn)
        layout.addWidget(self.screenshot_btn)
        layout.addWidget(self.quit_btn)
        layout.addWidget(self.status_label)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.panel)

        self.resize(160, 190)
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(lambda: self.status_label.setText(""))

    def flash(self, text, ms=2500):
        self.status_label.setText(text)
        self._flash_timer.start(ms)

    def toggle_draw_mode(self):
        self.worker.draw_mode_enabled = not self.worker.draw_mode_enabled
        self.draw_btn.setText(f"Draw: {'ON' if self.worker.draw_mode_enabled else 'OFF'}")

    def erase(self):
        self.overlay.clear()
        self.flash("Cleared")

    def take_screenshot(self):
        if not self.overlay.has_content():
            self.flash("Draw a region first!")
            return

        bbox = self.overlay.bounding_box()
        if bbox is None:
            self.flash("Draw a region first!")
            return

        # Hide overlay + toolbar so the drawing itself isn't in the shot
        self.overlay.hide()
        self.hide()
        QApplication.processEvents()
        time.sleep(0.15)

        try:
            img = ImageGrab.grab(bbox=bbox)
            self._copy_image_to_clipboard(img)
            ok = True
        except Exception as e:
            ok = False
            print(f"Screenshot failed: {e}")
        finally:
            self.overlay.show()
            self.show()

        self.flash("Copied! Paste (Ctrl+V) into ChatGPT/Gemini" if ok else "Screenshot failed - see console")

    @staticmethod
    def _copy_image_to_clipboard(img):
        output = io.BytesIO()
        img.convert("RGB").save(output, "BMP")
        data = output.getvalue()[14:]  # strip the 14-byte BMP file header -> raw DIB
        output.close()

        win32clipboard.OpenClipboard()
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_DIB, data)
        win32clipboard.CloseClipboard()

    def quit_app(self):
        self.worker.stop()
        self.worker.wait(1500)
        QApplication.instance().quit()

    # --- make the toolbar draggable by its background ---
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_pos)


# ----------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------
def main():
    app = QApplication(sys.argv)

    screen = app.primaryScreen()
    geo = screen.geometry()
    screen_w, screen_h = geo.width(), geo.height()

    overlay = DrawingOverlay(screen_w, screen_h)
    worker = GestureWorker(screen_w, screen_h)
    toolbar = Toolbar(overlay, worker)

    # position toolbar top-right with a small margin
    toolbar.move(screen_w - toolbar.width() - 30, 30)

    worker.draw_point_signal.connect(overlay.add_point)
    worker.draw_end_signal.connect(overlay.end_stroke)
    worker.play_pause_signal.connect(lambda: pyautogui.press(PLAY_PAUSE_KEY))
    worker.quit_signal.connect(toolbar.quit_app)

    overlay.show()
    toolbar.show()
    worker.start()

    exit_code = app.exec_()
    worker.stop()
    worker.wait(1500)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
