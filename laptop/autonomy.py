"""Runs on the laptop. Finds the RC car with YOLO, steers toward it, stops when close.
Click the video window, then:  1 = steering only   2 = steering + throttle   3 = manual (WASD)
                               SPACE = stop   +/- = speed   F = flip video   E = low-light boost
                               X = extra-accurate mode   R = record training frames   q = quit"""
import socket, threading, time, urllib.request
from pathlib import Path
import cv2
import numpy as np
import torch
from ultralytics import YOLO

PI = "10.42.0.1"
STREAM = f"http://{PI}:8000/stream"   # the Pi's streamer service (MJPEG)

# --- detection ---
ACQUIRE_CONF = 0.25   # confidence needed to lock onto a NEW target (shape + floor filters remove doors/furniture)
TRACK_CONF = 0.20     # lower confidence accepted while it stays near the target it's already following
BASE_CONF = 0.15      # YOLO's own floor; everything above this is a candidate
TALL_RATIO = 1.0      # reject boxes taller than they are wide: from floor level the car is always wide,
                      # while doorways/doors/suitcases are tall (tested: car 0.6, doorways 1.0-3.3)
FLOOR_LINE = 0.5      # the car sits on the floor: its box must reach below this fraction of the picture
TRACK_HOLD = 1.0      # when YOLO misses, a visual tracker keeps following the last box for up to this long
IMGSZ = 640           # YOLO input size (matches the 640x480 stream)
ENHANCE = False       # low-light boost (CLAHE). Tested: LOWERS confidence with this model. Press E to compare.
AUGMENT = True        # test-time augmentation: tested +0.14 confidence on the real car, ~40 ms on the 1650. X toggles.

# --- control ---
KP, KD = 0.8, 0.08    # steering gains: KP = how hard it turns, KD = damping
SMOOTH = 0.5          # 1 = no smoothing, lower = smoother but slower to react
DEADBAND = 0.05       # close enough to center, go straight
STOP_SIZE = 0.25       # stop when the box is this tall (fraction of the picture); original was 0.55
LOST_AFTER = 0.4      # seconds without seeing the car before stopping
VIDEO_LOST_AFTER = 1.0  # seconds without a new frame before stopping (WiFi video stutters)
CENTER, SPAN = 1600, 400              # steering: 2000 = full left, 1200 = right
NEUTRAL, SPEED, SPEED_MAX = 1500, 1640, 1750
REVERSE = 1300        # manual mode: S key (same as laptop_controller.py)
FIRST_HOLD, REPEAT_HOLD = 0.2, 0.2   # manual mode: how long one key press lasts / once auto-repeat kicks in
RECORD_DIR = Path(__file__).resolve().parent.parent / "dataset" / "raw"   # R saves training frames here
RECORD_EVERY = 0.5    # seconds between saved frames while recording
FLIP = False          # True = rotate the video 180°. Press F in the window to toggle live.

latest, stamp = None, 0.0
out_thr = 1500            # last throttle sent, for the gap log
fps, max_gap = 0.0, 0.0   # video health, shown on screen
times = []                # arrival times of recent frames, for fps


def camera():
    """Reads the MJPEG stream directly and keeps only the newest frame.
    No OpenCV/FFmpeg buffering, so the picture is as close to live as the WiFi allows."""
    global latest, stamp, fps, max_gap
    while True:
        try:
            with urllib.request.urlopen(STREAM, timeout=3) as r:
                buf = b""
                while chunk := r.read1(65536):
                    buf += chunk
                    end = buf.rfind(b"\xff\xd9")                 # end of the newest complete JPEG
                    if end < 0:
                        if len(buf) > 4_000_000:
                            buf = b""
                        continue
                    start = buf.rfind(b"\xff\xd8", 0, end)       # its start; older frames are skipped
                    jpg, buf = (buf[start:end + 2] if start >= 0 else None), buf[end + 2:]
                    if jpg is None:
                        continue
                    frame = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                    if frame is None:
                        continue
                    t = time.time()
                    times.append(t)
                    while times and t - times[0] > 2.0:
                        times.pop(0)
                    fps = (len(times) - 1) / max(t - times[0], 1e-3) if len(times) > 1 else 0.0   # real frames/s over 2 s
                    if stamp:
                        gap = t - stamp
                        max_gap = max(max_gap * 0.995, gap)      # slowly forgets old spikes
                        if gap > 0.4:
                            print(f"video gap {gap:.2f}s (throttle {out_thr})", flush=True)
                    latest, stamp = (cv2.rotate(frame, cv2.ROTATE_180) if FLIP else frame), t
        except Exception as e:
            print("video reconnecting:", type(e).__name__, flush=True)
        time.sleep(0.5)


clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))


def enhance(img):
    """Brighten dark areas without blowing out bright ones (works on the lightness channel only)."""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[..., 0] = clahe.apply(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def pick_target(xyxy, confs, last_box, tracking, h):
    """Choose the box to follow. A new target needs ACQUIRE_CONF; a box overlapping the one
    we're already following only needs TRACK_CONF, so it doesn't flicker in and out."""
    best, best_score, rejected = None, -1.0, []
    for box, c in zip(xyxy, confs):
        x1, y1, x2, y2 = box
        if (y2 - y1) > TALL_RATIO * (x2 - x1) or y2 < FLOOR_LINE * h:
            rejected.append((box, c))
            continue
        near = tracking and last_box is not None and iou(box, last_box) > 0.1
        if c < (TRACK_CONF if near else ACQUIRE_CONF):
            rejected.append((box, c))
            continue
        score = c + (0.5 if near else 0.0)          # prefer staying on the same target
        if score > best_score:
            best, best_score = (box, float(c)), score
    return best, rejected


model = YOLO(str(Path(__file__).with_name("best.pt")))   # sits next to this script
device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
car_ids = [i for i, n in model.names.items() if "car" in n.lower()] or None
threading.Thread(target=camera, daemon=True).start()
print(f"YOLO on {device}. waiting for video...")   # FP32: FP16 finds nothing on the GTX 1650
while latest is None:
    time.sleep(0.1)
model(latest, device=device, imgsz=IMGSZ, augment=AUGMENT, verbose=False)   # first run is slow, get it done now

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
mode, speed = 0, SPEED
error = prev_error = size = 0.0
seen, last_stamp, infer_ms = 0.0, 0.0, 0.0
last_box = None
tracker, yolo_seen = None, 0.0
recording, rec_count, rec_last = False, 0, 0.0
held = {}                        # manual mode: key -> [last press time, press count]
hits = trk = frames = 0          # detection-rate stats
steer_us, thr_us, state, view = CENTER, NEUTRAL, "STOPPED", latest

try:
    while True:
        now = time.time()
        if stamp != last_stamp:                        # new frame: look for the car
            frame, dt, last_stamp = latest, max(stamp - last_stamp, 0.02), stamp
            if recording and now - rec_last >= RECORD_EVERY:   # save the raw frame (no boxes/text) for training
                cv2.imwrite(str(RECORD_DIR / time.strftime(f"%Y%m%d_%H%M%S_{int(now * 1000) % 1000:03d}.jpg")),
                            frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
                rec_count, rec_last = rec_count + 1, now
            if ENHANCE:
                frame = enhance(frame)
            h, w = frame.shape[:2]
            t0 = time.time()
            res = model(frame, conf=BASE_CONF, classes=car_ids, device=device,
                        imgsz=IMGSZ, augment=AUGMENT, verbose=False)[0]
            xyxy = res.boxes.xyxy.cpu().numpy() if len(res.boxes) else []
            confs = res.boxes.conf.cpu().numpy() if len(res.boxes) else []
            infer_ms = 0.8 * infer_ms + 0.2 * (time.time() - t0) * 1000
            target, rejected = pick_target(xyxy, confs, last_box, now - seen <= LOST_AFTER, frame.shape[0])

            source = None
            if target:                                 # YOLO found it: (re)lock the visual tracker on it
                (x1, y1, x2, y2), c = target
                yolo_seen, source = now, "yolo"
                bx1, by1 = max(0, int(x1)), max(0, int(y1))
                bw, bh = min(w, int(x2)) - bx1, min(h, int(y2)) - by1
                tracker = None
                if 8 <= bw and 8 <= bh and bw * bh < 0.6 * w * h:   # MIL needs background around the box
                    try:
                        tracker = cv2.TrackerMIL_create()
                        tracker.init(frame, (bx1, by1, bw, bh))
                    except cv2.error:
                        tracker = None                 # box too big / at the edge: skip tracking this time
            elif tracker is not None and now - yolo_seen <= TRACK_HOLD:
                try:
                    ok, (bx, by, bw, bh) = tracker.update(frame)   # YOLO missed: follow it visually
                except cv2.error:
                    ok = False
                if ok and bw > 0 and bh > 0:
                    target, source = ((bx, by, bx + bw, by + bh), 0.0), "tracker"
                else:
                    tracker = None
            else:
                tracker = None
            frames += 1
            hits += source == "yolo"
            trk += source == "tracker"
            if frames >= 150:                          # rolling window of ~10 s
                frames, hits, trk = frames // 2, hits // 2, trk // 2

            view = frame.copy()
            for (x1, y1, x2, y2), c in rejected:       # candidates it ignored: thin grey, with confidence
                cv2.rectangle(view, (int(x1), int(y1)), (int(x2), int(y2)), (160, 160, 160), 1)
                cv2.putText(view, f"{c:.2f}", (int(x1) + 3, int(y2) - 5), 0, 0.45, (160, 160, 160), 1)
            steer = 0.0
            if target:
                (x1, y1, x2, y2), c = target
                color = (0, 255, 0) if source == "yolo" else (0, 220, 255)   # green = YOLO, yellow = tracker
                cv2.rectangle(view, (int(x1), int(y1)), (int(x2), int(y2)), color, 3)
                cv2.putText(view, f"target {c:.2f}" if source == "yolo" else "tracking", (int(x1), max(15, int(y1) - 8)), 0, 0.6, color, 2)
                raw = ((x1 + x2) / 2 - w / 2) / (w / 2)        # -1 = left edge, +1 = right edge
                fresh = now - seen > LOST_AFTER
                error = raw if fresh else SMOOTH * raw + (1 - SMOOTH) * error
                rate = 0.0 if fresh else (error - prev_error) / dt
                prev_error, size, seen, last_box = error, (y2 - y1) / h, now, (x1, y1, x2, y2)
                if abs(error) > DEADBAND:
                    steer = max(-1.0, min(1.0, KP * error + KD * rate))
                steer_us = int(CENTER - SPAN * steer)          # target on the right -> smaller pulse

        def down(k):                                   # is this key still held? (OpenCV only sees presses + auto-repeat)
            if k not in held:
                return False
            t, n = held[k]
            return now - t < (FIRST_HOLD if n == 1 else REPEAT_HOLD)

        if mode == 0:
            state, out = "STOPPED", (CENTER, NEUTRAL)
        elif mode == 3:                                # manual: like laptop_controller.py, works without video
            st = CENTER + SPAN if down("a") else CENTER - SPAN if down("d") else CENTER
            th = speed if down("w") else REVERSE if down("s") else NEUTRAL
            state, out = "WASD", (st, th)
        elif now - stamp > VIDEO_LOST_AFTER:
            state, out = "NO VIDEO", (CENTER, NEUTRAL)
        elif now - seen > LOST_AFTER:
            state, out = "NO CAR SEEN", (CENTER, NEUTRAL)
        elif size >= STOP_SIZE:
            state, out = "REACHED IT", (steer_us, NEUTRAL)
        else:
            state, out = "FOLLOWING", (steer_us, speed if mode == 2 else NEUTRAL)
        sock.sendto(f"{out[0]},{out[1]}".encode(), (PI, 5005))
        out_thr = out[1]

        shown = view.copy()
        label = ["OFF", "STEER ONLY", "DRIVE", "MANUAL"][mode]
        flags = (" | FLIPPED" if FLIP else "") + (" | BOOST" if ENHANCE else "") + (" | ACCURATE" if AUGMENT else "")
        cv2.putText(shown, f"{label} | {state}{flags}", (10, 28), 0, 0.8, (0, 255, 0), 2)
        cv2.putText(shown, f"err {error:+.2f} size {size:.2f} steer {out[0]} thr {out[1]} speed {speed}",
                    (10, 56), 0, 0.55, (0, 255, 0), 2)
        cv2.putText(shown, f"video {fps:4.1f} fps  worst gap {max_gap:.2f}s  yolo {infer_ms:.0f} ms", (10, 82),
                    0, 0.55, (0, 255, 0) if max_gap < 0.4 else (0, 0, 255), 2)
        cv2.putText(shown, f"seen: yolo {100 * hits / max(frames, 1):.0f}%  + tracker {100 * trk / max(frames, 1):.0f}%",
                    (10, 108), 0, 0.55, (0, 255, 0), 2)
        if recording:
            cv2.circle(shown, (shown.shape[1] - 20, 20), 8, (0, 0, 255), -1)
            cv2.putText(shown, f"REC {rec_count}", (shown.shape[1] - 110, 27), 0, 0.6, (0, 0, 255), 2)
        cv2.imshow("rescue rover", shown)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        elif key == ord("f"):
            FLIP = not FLIP
            print("video flip:", "ON" if FLIP else "OFF", flush=True)
        elif key == ord("e"):
            ENHANCE = not ENHANCE
        elif key in (ord("w"), ord("a"), ord("s"), ord("d")):
            k = chr(key)
            t, n = held.get(k, (0.0, 0))
            held[k] = [time.time(), n + 1 if time.time() - t < FIRST_HOLD else 1]
            for other in ("ad" if k in "ad" else "ws").replace(k, ""):
                held.pop(other, None)                  # pressing A cancels D, W cancels S
        elif key == ord("r"):
            recording = not recording
            if recording:
                RECORD_DIR.mkdir(parents=True, exist_ok=True)
            print(f"recording {'ON' if recording else 'OFF'}: {rec_count} frames in {RECORD_DIR}", flush=True)
        elif key == ord("x"):
            AUGMENT = not AUGMENT
        elif key == ord(" "):
            mode = 0
        elif key in (ord("1"), ord("2"), ord("3")):
            mode = key - ord("0")
            held.clear()
        elif key in (ord("+"), ord("=")):
            speed = min(SPEED_MAX, speed + 10)
        elif key == ord("-"):
            speed = max(NEUTRAL, speed - 10)
finally:
    for _ in range(5):
        sock.sendto(f"{CENTER},{NEUTRAL}".encode(), (PI, 5005))
        time.sleep(0.02)
