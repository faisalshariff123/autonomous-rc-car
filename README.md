# Rescue Rover

An autonomous RC car that finds a stuck RC car and pushes it free. A YOLOv8 model finds the stuck car in the camera feed, a PD controller steers toward it, and a forward-facing TF-Luna LiDAR measures the distance to decide when to slow down and push.

> **Status: in progress.**
> - Done: drive-by-wire (laptop → Pi → servo/ESC), tested on the car. RC-car detector trained (YOLOv8n). TF-Luna LiDAR wired to the Pi and reading distances.
> - Next: connect detection + LiDAR to the control loop, dry-run without the car, then end-to-end on the car.

## System architecture

```
                 ┌──────────────────────── Laptop ────────────────────────┐
                 │  YOLOv8n detector ──► box center error ──► PD steering │
 Pi camera ──────►  (best.pt)          box size (fallback) ┐              │
 (video stream)  │                                          ├─► throttle   │
                 │  LiDAR distance (when on target) ───────┘   + state    │
                 │                    SEARCH → APPROACH → PUSH  machine   │
                 └───────────────▲──────────────────────────┬─────────────┘
                 dist,strength   │ UDP :5006          UDP :5005 │ steer_us,throttle_us
                                 │                              ▼
                 ┌──────────────────── Raspberry Pi Zero 2W ──────────────┐
                 │  lidar.py  ◄── UART /dev/serial0 ── TF-Luna             │
                 │  receiver.py ──► PCA9685 (I²C 0x40) ──► servo + ESC     │
                 │  safety: timeout → neutral; obstacle < 20 cm → stop     │
                 └────────────────────────────────────────────────────────┘
```

**Why it's split this way:** the Pi Zero 2W is too slow to run YOLOv8n at a useful frame rate, so detection and control run on the laptop. The Pi handles I/O (camera, LiDAR, PWM) plus the safety checks that must not depend on WiFi latency.

### Control loop (per frame)

1. **Detect.** Pick the highest-confidence `RC Car` box, smoothed with an EMA.
2. **Steer.** `error = (box_cx − W/2) / (W/2)` → PD controller → clamp → pulse width (center 1600 µs, full left 2000 µs, full right ~1200 µs).
3. **Range.** If the frame center is inside the box and LiDAR strength > 100, use the LiDAR distance. Otherwise estimate from box height.
4. **Throttle + state.**
   - **SEARCH:** no target, so spin slowly. After a full turn, drive forward and stop before walls (LiDAR).
   - **APPROACH:** cruise when far, slow when close.
   - **PUSH:** at about 25 cm (the edge of the TF-Luna's 20 cm blind zone), commit to a fixed push throttle for a set time.
5. **Send** `steer_us,throttle_us` to the Pi at 50 Hz.

## Hardware

| Part | Role | Connection |
|---|---|---|
| Raspberry Pi Zero 2W | Onboard I/O, safety, WiFi hotspot | — |
| Pi camera module (budget CSI camera) | Video for detection | CSI ribbon (22-pin) |
| Benewake TF-Luna LiDAR | Forward range to target / obstacles (0.2–8 m, 2° FOV) | UART: sensor 1→Pi 4 (5V), 2→Pi 8 (TX), 3→Pi 10 (RX), 4→Pi 9 (GND); pins 5/6 unused |
| PCA9685 16-ch PWM driver | Servo + ESC pulses at 50 Hz | I²C 0x40: Pi pins 1 (3V3), 3 (SDA), 5 (SCL), 6 (GND) |
| Steering servo | Steering | PCA9685 ch0; centers at ~1600 µs on this car |
| Hobbywing ESC + brushless motor | Drive | PCA9685 ch1; neutral 1500 µs |
| Laptop | Detection + control | WiFi (joined to the Pi's hotspot) |

## Tech stack

| Layer | Tools |
|---|---|
| Detection | Ultralytics YOLOv8n, PyTorch, OpenCV |
| Dataset & training | Roboflow (labeling, versions), Google Colab (GPU training) |
| Control | Python: PD controller, EMA smoothing, state machine |
| Pi I/O | `adafruit-circuitpython-pca9685` + Blinka (I²C), raw `termios`/`os` serial for the TF-Luna (no pyserial; the Pi is offline as a hotspot) |
| Transport | UDP sockets: commands on :5005, LiDAR telemetry on :5006 |
| OS | Raspberry Pi OS (Debian trixie), Bluetooth disabled so the PL011 UART drives GPIO14/15 |
| Planned | Port the Pi-side code to C/C++ |

## Repository layout

Current files are at the repo root. The planned layout as the project grows:

```
autonomous-rc-car/
├── pi/
│   ├── receiver.py        # UDP commands → PCA9685, timeout failsafe (from pi_receiver.py)
│   ├── lidar.py           # TF-Luna frame parser + UDP telemetry
│   └── safety.py          # obstacle stop, neutral on link loss
├── laptop/
│   ├── detector.py        # YOLOv8n wrapper, target selection, smoothing
│   ├── controller.py      # PD steering, range fusion, throttle, state machine
│   ├── main.py            # camera in → control out, debug overlay
│   └── teleop.py          # manual WASD driving (from laptop_controller.py)
├── tools/
│   ├── hobbywing_setup.py # ESC calibration
│   ├── pca_min_test.py    # PCA9685 sanity check
│   ├── luna_test.py       # TF-Luna serial test
│   └── lidar_scan/        # servo-sweep 2D scanner experiment
├── data/
│   └── dataset.csv        # logged manual-driving commands
└── README.md              # model weights live in Drive, not in git
```

## Detection model

Labeled in Roboflow (single class: `RC Car`) and trained two ways:

| | YOLOv8n (Colab / Ultralytics) | YOLOv8s (Roboflow-hosted) |
|---|---|---|
| Dataset version | v2: 17 train / 4 val images | v3: 199 train / 56 val / 29 test images |
| Training | COCO-pretrained `yolov8n.pt`, 100 epochs, 640 px, AdamW (auto) | Roboflow Train |
| Validation | mAP50 **0.995**, mAP50-95 **0.871** (P 0.996, R 1.0) | mAP50 **90.1%**, mAP50-95 **84.1%** |
| Test | — | mAP50 100%, mAP50-95 95.8% (see caveat) |
| Weights | `best.pt`, 3.0M params, 8.1 GFLOPs, 6.3 MB | Roboflow hosted inference |

**How to read these numbers:**
- The YOLOv8n validation score comes from **4 images**, so it isn't a reliable estimate. Across training epochs, val mAP50-95 swung between 0.07 and 0.87.
- The YOLOv8s **test** score is inflated by **train/test leakage**: the dataset was split by frame, so adjacent frames from the same video ended up in both train and test. The 84.1% validation mAP50-95 is the more honest figure.
- **Next step:** re-split by recording session and evaluate on freshly recorded footage.

## Setup

On the Pi:

```bash
# I²C (PCA9685) and UART (TF-Luna)
sudo raspi-config        # Interface Options: enable I2C; Serial Port: login shell No, hardware Yes
echo "dtoverlay=disable-bt" | sudo tee -a /boot/firmware/config.txt
sudo systemctl disable hciuart && sudo reboot
ls -l /dev/serial0       # should point to ttyAMA0
i2cdetect -y 1           # should show 0x40

stty -F /dev/serial0 115200 raw -echo
python3 luna_test.py     # TF-Luna distances
python3 hobbywing_setup.py   # first time only, wheels off the ground
python3 pi_receiver.py
```

On the laptop:

```bash
pip install pygame ultralytics opencv-python
python3 laptop_controller.py   # manual driving; set UDP_IP to the Pi's IP
```

## Roadmap

- [x] PCA9685 bring-up and ESC calibration
- [x] Manual teleop over UDP with command logging
- [x] Label dataset and train a YOLOv8 model (Roboflow + Colab)
- [x] TF-Luna LiDAR wired and reading on the Pi
- [ ] Stream the Pi camera to the laptop
- [ ] LiDAR telemetry over UDP + Pi-side obstacle stop
- [ ] Proportional pulse-width protocol (replace `L/R/F/B`) with a timeout failsafe
- [ ] Dry-run mode for the receiver (log pulses, no PCA9685)
- [ ] PD steering + LiDAR/box-size throttle + SEARCH/APPROACH/PUSH state machine
- [ ] Re-split the dataset by session and evaluate on unseen footage
- [ ] End-to-end test on the car; tune gains
- [ ] Port the Pi-side code to C/C++
- [ ] v2: 360° LiDAR + SLAM for room-scale search

## Known issues

- `pi_receiver.py` opens `dataset.csv` in write mode, so each run overwrites the previous log.
- Steering and throttle are all-or-nothing until the proportional protocol lands.
- The detection metrics aren't trustworthy yet (tiny validation set, frame-level leakage).
- The TF-Luna can't read under ~20 cm, so the push phase is open-loop.
- Training notebooks and weights aren't in this repo yet.
