# Rescue Rover

An autonomous RC car that finds a stuck RC car and, eventually, pushes it free. A Raspberry Pi on the car streams video to a laptop, YOLOv8 finds the target, and a PD controller steers the rover to it.

> **Status: in progress.**
> - **Working on the hardware:** steering over WiFi, ESC calibration, live camera stream, TF-Luna LiDAR readings.
> - **Written, tested only in simulation:** the autonomous follow loop (detect, steer, approach, stop).
> - **Not built yet:** using the LiDAR while driving, searching for the target, pushing it free.

## How it works

```
 Raspberry Pi Zero 2W (on the car)              Laptop
 ┌──────────────────────────────┐     ┌──────────────────────────────┐
 │ cam.py       Pi camera ──────┼────►│ autonomy.py                  │
 │              HTTP :8000/video│     │   YOLOv8s finds the RC car   │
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

1. **Grab the newest frame.** Older frames are dropped so the car never reacts to stale video.
2. **Detect.** Run YOLO and keep the most confident RC car box.
3. **Measure the error.** `error = (box_center - frame_center) / (frame_width / 2)`, from -1 (left edge) to +1 (right edge), smoothed between frames.
4. **Steer.** `steer = KP * error + KD * d(error)/dt`, clamped to ±1 and mapped to 1200-2000 µs around a 1600 µs center.
5. **Drive or stop.** Drive forward at a fixed speed until the box fills 55% of the frame height, then stop.
6. **Send** `steer_us,throttle_us` to the Pi on every pass, even when stopped.

### Safety stops

| Condition | Where | Result |
|---|---|---|
| Space bar, or not started yet | Laptop | Neutral |
| No new video for 0.4 s | Laptop | Neutral |
| Target not seen for 0.4 s | Laptop | Neutral |
| Target is close | Laptop | Motor off, wheels stay on target |
| No command for 0.4 s | Pi | Neutral |
| Throttle above 1650 µs (30%) | Pi | Clamped |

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
├── autonomy.py            detection, steering, throttle, on-screen overlay
├── laptop_controller.py   manual WASD driving
└── best.pt                YOLOv8s weights used by autonomy.py
pi/                        run on the Raspberry Pi
├── cam.py                 camera stream on port 8000
├── pi_drive.py            UDP commands to servo and ESC pulses, with timeout and speed cap
├── esc_calibrate.py       step-by-step ESC throttle calibration
└── pca_min_test.py        PCA9685 sanity check
data/
└── dataset.csv            logged manual-driving commands
legacy/                    replaced, kept for reference
├── pi_receiver.py         older receiver, replaced by pi/pi_drive.py
└── hobbywing_setup.py     older ESC calibration, replaced by pi/esc_calibrate.py
```

## Setup

**Laptop** (install while online, the Pi's hotspot has no internet):

```bash
pip install ultralytics opencv-python pygame
```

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

1. Pi, terminal 1: `python3 pi/cam.py`. The video is served at `http://<pi-ip>:8000/video`.
2. Pi, terminal 2: `python3 pi/pi_drive.py`. Wait for `Armed!`, then switch the ESC on.
3. Laptop, on the Pi's hotspot: `python3 laptop/autonomy.py`. The Pi's address is set by `PI` at the top (default `10.42.0.1`).
4. Click the video window and use the keys:

| Key | Action |
|---|---|
| `1` | Steering only, motor off |
| `2` | Steering and throttle |
| `Space` | Stop |
| `+` / `-` | Speed up / down by 2% |
| `q` | Quit |

After pressing `2` the rover drives itself.

To drive by hand instead, set `UDP_IP` in `laptop/laptop_controller.py` to the Pi's address and run it in place of `laptop/autonomy.py`.

### Tuning

Constants are at the top of `autonomy.py`.

| Symptom | Change |
|---|---|
| Weaves left and right | Lower `KP` |
| Turns too slowly | Raise `KP` |
| Stops too early / too late | Raise / lower `STOP_SIZE` |
| Chases things that aren't RC cars | Raise `CONF` |
| Steers away from the target | Flip the sign of `SPAN * steer` |

## Detection model

`best.pt` is a YOLOv8s (11.1M parameters, 28.6 GFLOPs, 22.5 MB) trained on Roboflow in September 2026 with three classes: `RC Car`, `RC_Car_Stuck` and `toy-car`. The follow loop currently accepts all three.

**It isn't reliable yet.** The metrics stored in the file are near perfect (mAP50 0.995, mAP50-95 0.981), but a spot check on photos from outside the dataset shows false positives:

| Image | Result |
|---|---|
| RC car | `RC Car`, 0.97 |
| Bicycle, two photos | `RC Car`, 0.89-0.93 |
| Bedroom with no RC car, from the rover's camera | `RC Car`, 0.66 |

The likely causes are that the model has seen few or no images without a car, and that the scores come from frames very similar to the training set. An earlier dataset version (199 train / 56 val / 29 test) was split frame by frame, so neighbouring video frames landed in both train and test.

**Until it is retrained,** set `CONF` to about 0.85 and keep bicycles out of view.

An earlier YOLOv8n (3.0M parameters) was trained in Colab on 17 images. It is smaller and faster, but its validation set had only 4 images.

## Roadmap

- [x] PCA9685 bring-up and manual driving over UDP
- [x] ESC calibration
- [x] TF-Luna LiDAR reading on the Pi
- [x] Live camera stream to the laptop
- [x] Proportional steering and throttle commands with a timeout failsafe
- [x] Follow loop: detect, PD steering, approach, stop (simulation)
- [ ] Follow loop on the car, tune the gains
- [ ] Retrain with car-free images, split by recording session
- [ ] LiDAR distance in the loop, plus obstacle stop
- [ ] Search when no target is visible
- [ ] Follow only `RC_Car_Stuck`, then push it free
- [ ] Port the Pi-side code to C/C++

## Known issues

- `best.pt` mistakes bicycles and some indoor scenes for RC cars (see above).
- `laptop_controller.py` still has an old hard-coded Pi address.
- `legacy/pi_receiver.py` has no timeout and sends full throttle on `W`. Use `pi/pi_drive.py` for driving.
- The TF-Luna can't measure below about 20 cm, so the final push will need fixed timing or another sensor.
