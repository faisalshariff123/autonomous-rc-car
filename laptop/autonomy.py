"""Runs on the MAC. Finds the RC car with YOLO, steers toward it, stops when close.
Click the video window, then:  1 = steering only   2 = steering + throttle
                               SPACE = stop        +/- = speed      q = quit"""
import socket, threading, time
from pathlib import Path
import cv2
import torch
from ultralytics import YOLO

PI = "10.42.0.1"
CONF = 0.5            # ignore detections below this confidence
KP, KD = 0.8, 0.08    # steering gains: KP = how hard it turns, KD = damping
SMOOTH = 0.5          # 1 = no smoothing, lower = smoother but slower to react
DEADBAND = 0.05       # close enough to center, go straight
STOP_SIZE = 0.55      # stop when the box is this tall (fraction of the picture)
LOST_AFTER = 0.4      # seconds without seeing the car before stopping
CENTER, SPAN = 1600, 400              # steering: 2000 = full left, 1200 = right
NEUTRAL, SPEED, SPEED_MAX = 1500, 1580, 1650

latest, stamp = None, 0.0


def camera():
    """Always keep only the newest frame, so the car never reacts to old video."""
    global latest, stamp
    while True:
        cap = cv2.VideoCapture(f"http://{PI}:8000/video")
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            latest, stamp = frame, time.time()
        cap.release()
        time.sleep(0.5)


model = YOLO(str(Path(__file__).with_name("best.pt")))   # sits next to this script
device = "mps" if torch.backends.mps.is_available() else "cpu"
car_ids = [i for i, n in model.names.items() if "car" in n.lower()] or None
threading.Thread(target=camera, daemon=True).start()
print("waiting for video...")
while latest is None:
    time.sleep(0.1)
model(latest, device=device, verbose=False)            # first run is slow, get it done now

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
mode, speed = 0, SPEED
error = prev_error = size = 0.0
seen, last_stamp = 0.0, 0.0
steer_us, thr_us, state, view = CENTER, NEUTRAL, "STOPPED", latest

try:
    while True:
        now = time.time()
        if stamp != last_stamp:                        # new frame: look for the car
            frame, dt, last_stamp = latest, max(stamp - last_stamp, 0.02), stamp
            h, w = frame.shape[:2]
            res = model(frame, conf=CONF, classes=car_ids, device=device, verbose=False)[0]
            view = res.plot()
            steer = 0.0
            if len(res.boxes):
                x1, y1, x2, y2 = res.boxes.xyxy[int(res.boxes.conf.argmax())].tolist()
                raw = ((x1 + x2) / 2 - w / 2) / (w / 2)        # -1 = left edge, +1 = right edge
                fresh = now - seen > LOST_AFTER
                error = raw if fresh else SMOOTH * raw + (1 - SMOOTH) * error
                rate = 0.0 if fresh else (error - prev_error) / dt
                prev_error, size, seen = error, (y2 - y1) / h, now
                if abs(error) > DEADBAND:
                    steer = max(-1.0, min(1.0, KP * error + KD * rate))
                steer_us = int(CENTER - SPAN * steer)          # target on the right -> smaller pulse

        if mode == 0:
            state, out = "STOPPED", (CENTER, NEUTRAL)
        elif now - stamp > LOST_AFTER:
            state, out = "NO VIDEO", (CENTER, NEUTRAL)
        elif now - seen > LOST_AFTER:
            state, out = "NO CAR SEEN", (CENTER, NEUTRAL)
        elif size >= STOP_SIZE:
            state, out = "REACHED IT", (steer_us, NEUTRAL)
        else:
            state, out = "FOLLOWING", (steer_us, speed if mode == 2 else NEUTRAL)
        sock.sendto(f"{out[0]},{out[1]}".encode(), (PI, 5005))

        shown = view.copy()
        label = ["OFF", "STEER ONLY", "DRIVE"][mode]
        cv2.putText(shown, f"{label} | {state}", (10, 28), 0, 0.8, (0, 255, 0), 2)
        cv2.putText(shown, f"err {error:+.2f} size {size:.2f} steer {out[0]} thr {out[1]} speed {speed}",
                    (10, 56), 0, 0.55, (0, 255, 0), 2)
        cv2.imshow("rescue rover", shown)
        key = cv2.waitKey(10) & 0xFF
        if key == ord("q"):
            break
        elif key == ord(" "):
            mode = 0
        elif key in (ord("1"), ord("2")):
            mode = key - ord("0")
        elif key in (ord("+"), ord("=")):
            speed = min(SPEED_MAX, speed + 10)
        elif key == ord("-"):
            speed = max(NEUTRAL, speed - 10)
finally:
    for _ in range(5):
        sock.sendto(f"{CENTER},{NEUTRAL}".encode(), (PI, 5005))
        time.sleep(0.02)
