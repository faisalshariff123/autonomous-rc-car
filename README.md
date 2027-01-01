# Rescue Rover
<img width="454" height="741" alt="Screenshot 2026-12-28 at 12 03 33 AM" src="https://github.com/user-attachments/assets/1686280f-43bf-4648-9312-bba846c3d2b4" />


https://github.com/user-attachments/assets/1e35943f-0cf4-41cc-bc0e-ff1863ca63ec



An autonomous RC car that finds a stuck RC car, drives to it and pushes it free. A Raspberry Pi on the car streams video to a laptop, YOLOv8 finds the target, and a PD controller steers the rover to it.

> **Status: in progress.**
> - **Working on the real car:** object detection, pushing a stuck car free, the autonomous follow loop (detect, steer, drive to the target, stop), manual WASD driving, steering over WiFi, ESC calibration, live camera stream, TF-Luna LiDAR readings.
> - **Not built yet:** using the LiDAR while driving, searching for the target.

## How it works

```
 Raspberry Pi Zero 2W (on the car)              Laptop
 ┌──────────────────────────────┐     ┌──────────────────────────────┐
 │ pi_streamer  Pi camera ──────┼────►│ autonomy.py                  │
 │ (service)   HTTP :8000/stream│     │   YOLOv8s finds the RC car   │
 │                              │     │   PD controller ► steering   │
 │ pi_drive.py ◄────────────────┼─────┤   box size ► drive or stop   │
 │   │          UDP :5005       │     └──────────────────────────────┘
 │   │     "steer_us,throttle_us"
 │   └► PCA9685 ► servo + ESC   │
 │                              │
 │ TF-Luna LiDAR (reads, not    │
 │ used by the driving code yet)│
 └──────────────────────────────┘
```

The Pi Zero 2W is too slow to run YOLO at a useful rate, so detection and control run on the laptop. The Pi handles the camera, the motor signals, and the one safety check that can't depend on WiFi: if commands stop arriving, it stops the car.

### The control loop (`autonomy.py`)

1. **Grab the newest frame.** A custom MJPEG reader keeps only the newest complete JPEG, so the car never reacts to stale video.
2. **Detect.** Run YOLO (CUDA, with test-time augmentation) and pick a target:
   - a new target needs confidence 0.25 (`ACQUIRE_CONF`); the one already being followed is kept down to 0.20 (`TRACK_CONF`)
   - boxes that overlap the last target (IoU) are preferred, so it doesn't hop between cars
   - boxes taller than they are wide, or that don't reach the bottom half of the picture, are rejected (doors, walls, furniture)
   - when YOLO misses, an OpenCV MIL tracker follows the last box for up to 1 s (`TRACK_HOLD`)
3. **Measure the error.** `error = (box_center - frame_center) / (frame_width / 2)`, from -1 (left edge) to +1 (right edge), smoothed between frames.
4. **Steer.** `steer = KP * error + KD * d(error)/dt`, clamped to ±1 and mapped to 1200-2000 µs around a 1600 µs center.
5. **Drive or stop.** Drive forward at a fixed speed (1640 µs) until the box fills 80% of the frame height (`STOP_SIZE`), then stop. The rover bumps into the car before it comes to a stop, and that bump is what pushes it free. There is no separate push step in the code.
6. **Send** `steer_us,throttle_us` to the Pi on every pass, even when stopped.

### Safety stops

| Condition | Where | Result |
|---|---|---|
| Space bar, or not started yet | Laptop | Neutral |
| No new video for 1 s | Laptop | Neutral |
| Target not seen for 0.4 s | Laptop | Neutral |
| Target is close | Laptop | Motor off, wheels stay on target |
| No command for 0.4 s | Pi | Neutral |
| Throttle above 1750 µs (50%) | Pi | Clamped |

There is **no obstacle detection yet**. The rover only reacts to its target.

## Hardware

| Part | Role | Connection |
|---|---|---|
| Raspberry Pi Zero 2W | Camera, motor signals, WiFi hotspot | |
| Pi camera (budget CSI module) | Video, 640x480 at 15 fps | CSI ribbon |
| PCA9685 PWM driver | Servo and ESC pulses at 50 Hz | I²C `0x40`: Pi pins 1 (3V3), 3 (SDA), 5 (SCL), 6 (GND) |
| Steering servo | Steering, centers at ~1600 µs on this car | PCA9685 channel 0 |
| Hobbywing ESC + brushless motor | Drive, neutral at 1500 µs | PCA9685 channel 1 |
| Benewake TF-Luna LiDAR | Distance, 0.2-8 m | UART: sensor 1→Pi 4 (5V), 2→Pi 8, 3→Pi 10, 4→Pi 9 (GND) |
| Laptop | Detection and control | Joins the Pi's hotspot |

The PCA9685 chip runs on 3.3 V from the Pi. The servo is powered separately by the ESC's 5-6 V output through the board's V+ rail, so the car battery must be connected and the ESC switched on.

## Files

```
laptop/                    run on the laptop
├── autonomy.py            detection, tracking, steering, throttle, manual mode, recording, overlay
├── laptop_controller.py   standalone manual WASD driving
├── prelabel.py            draws first-guess boxes on recorded frames for labelling
├── train.py               local retraining (Colab is used instead, see below)
└── best.pt                YOLOv8s weights used by autonomy.py
colab/
└── train_colab.ipynb      retrains best.pt on Google Colab
pi/                        run on the Raspberry Pi
├── cam.py                 standalone camera stream (the Pi normally runs the pi-streamer service instead)
├── pi_drive.py            UDP commands to servo and ESC pulses, with timeout and speed cap
├── esc_calibrate.py       step-by-step ESC throttle calibration
├── pca_min_test.py        PCA9685 sanity check
└── throttle_test.py       steps the throttle up to find the motor's dead zone
data/
└── dataset.csv            logged manual-driving commands
legacy/                    replaced, kept for reference
├── pi_receiver.py         older receiver, replaced by pi/pi_drive.py
└── hobbywing_setup.py     older ESC calibration, replaced by pi/esc_calibrate.py
```

## Setup

**Laptop** (install while online, the Pi's hotspot has no internet):

```bash
./install_laptop.sh
```

This installs `ultralytics`, `opencv-python` and `pygame-ce`. YOLO uses CUDA if an NVIDIA GPU is available. Don't enable FP16: on a GTX 1650 it stops the model detecting anything.

**Pi:** enable I²C in `sudo raspi-config`, check that `i2cdetect -y 1` shows `40`, then install the PCA9685 library:

```bash
pip install adafruit-circuitpython-pca9685 adafruit-blinka
```

**ESC, first time only.** Keep the wheels off the ground and follow the prompts:

```bash
python3 pi/esc_calibrate.py
```

## Running it

Keep the wheels off the ground until steering and stopping are verified.

1. Pi: the `pi-streamer` systemd service starts the camera at boot and serves 640x480 at 15 fps on `http://<pi-ip>:8000/stream`. Higher resolutions lag over the Pi's WiFi.
2. Pi: `python3 pi_drive.py`. Wait for `Armed!`, then switch the ESC on.
3. Laptop, on the Pi's hotspot: `python3 laptop/autonomy.py`. The Pi's address is set by `PI` at the top (default `10.42.0.1`).
4. Click the video window and use the keys:

| Key | Action |
|---|---|
| `1` | Steering only, motor off |
| `2` | Steering and throttle (drives itself) |
| `3` | Manual driving with `W` `A` `S` `D`, works without video |
| `Space` | Stop |
| `+` / `-` | Speed up / down by 2% |
| `R` | Start / stop recording training frames to `dataset/raw/` |
| `X` | Test-time augmentation on / off |
| `E` | Low-light boost on / off (lowers confidence with this model) |
| `F` | Rotate the video 180° |
| `q` | Quit |

The overlay shows the mode and state, steering error and output, video fps and worst frame gap, YOLO time, and how often the target was seen by YOLO versus the tracker. Green boxes are YOLO, yellow is the tracker, grey are rejected detections.

`laptop/laptop_controller.py` still works for plain manual driving.

### Tuning

Constants are at the top of `autonomy.py`.

| Symptom | Change |
|---|---|
| Weaves left and right | Lower `KP` |
| Turns too slowly | Raise `KP` |
| Stops too early / too late | Raise / lower `STOP_SIZE` |
| Chases things that aren't RC cars | Raise `ACQUIRE_CONF` |
| Loses the car between detections | Raise `TRACK_HOLD`, lower `TRACK_CONF` |
| Steers away from the target | Flip the sign of `SPAN * steer` |

## Detection model

`best.pt` is a YOLOv8s (11.1M parameters, 22.5 MB) with three classes: `RC Car`, `RC_Car_Stuck` and `toy-car`. The follow loop accepts all three.

**Retrained in December 2026.** The first model was trained mostly on top-down photos and missed the car about 80% of the time from the rover's floor-level camera. To fix it:

1. Frames were recorded from the rover's own camera with `R` in `autonomy.py`.
2. `prelabel.py` drew first-guess boxes with the old model.
3. The boxes were corrected in Roboflow and merged with the old data: 429 images, split 70/20/10 (313 train / 77 valid / 39 test). Polygon labels were converted to boxes.
4. `colab/train_colab.ipynb` fine-tuned the old weights on old and new data together, with a low learning rate (`lr0=0.001`) so the model keeps what it already knew. 50 epochs on a T4.

Test split, mAP50-95:

| Class | Old model | New model |
|---|---|---|
| RC Car | 0.27 | 0.87 |
| RC_Car_Stuck | 0.63 | 0.93 |
| toy-car | 0.99 | 0.98 |
| **All** | **0.63** | **0.93** |

The new scores are optimistic: neighbouring frames from the same recordings land in both train and test. The real check is the overlay's `seen: yolo X%` line on live runs. The previous model is in git history.

To retrain: record frames, run `prelabel.py`, label in Roboflow, export YOLOv8, zip it with `best.pt` and run the Colab notebook.

## Roadmap

- [x] PCA9685 bring-up and manual driving over UDP
- [x] ESC calibration
- [x] TF-Luna LiDAR reading on the Pi
- [x] Live camera stream to the laptop
- [x] Proportional steering and throttle commands with a timeout failsafe
- [x] Follow loop: detect, PD steering, approach, stop
- [x] Follow loop on the car
- [x] Target tracking, false-positive filters, manual mode, frame recording
- [x] Retrain on floor-level frames from the rover's camera
- [ ] Tune the gains, record the other cars
- [ ] Add car-free images, split by recording session
- [ ] LiDAR distance in the loop, plus obstacle stop
- [ ] Search when no target is visible
- [x] Push the stuck car free
- [ ] Follow only `RC_Car_Stuck`
- [ ] Port the Pi-side code to C/C++

## Known issues

- The new `best.pt` has only been tested on one car, and the test split is optimistic (see above).
- `legacy/pi_receiver.py` has no timeout and sends full throttle on `W`. Use `pi/pi_drive.py` for driving.
- The TF-Luna can't measure below about 20 cm, so it can't measure the last stretch before the bump.
