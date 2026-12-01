# Rescue Rover

An autonomous RC car that finds a stuck RC car and pushes it free. A YOLOv8 model detects the stuck car, and a PD controller steers the rover toward it.

> **Status: in progress.** The drive-by-wire layer (laptop → Pi → servo/ESC) works and has been tested on the car. An RC-car detector has been trained (YOLOv8n in Colab, plus a larger YOLOv8s in Roboflow) and runs on still images, but it isn't connected to the control loop yet. Autonomous driving is the next milestone.

## How it works

```
 Pi camera ──stream──▶ Laptop
                        ├─ YOLOv8n detection (Roboflow-trained)
                        ├─ PD steering on box-center error
                        └─ throttle from box height (distance)
                               │
                          UDP :5005
                               ▼
                    Raspberry Pi Zero 2W
                               │ I²C
                               ▼
                    PCA9685 PWM driver
                     ├─ ch0 → steering servo
                     └─ ch1 → Hobbywing ESC → brushless motor
```

The Pi Zero 2W is too slow to run YOLOv8n at a useful frame rate, so detection runs off-board on a laptop and only drive commands go back to the Pi.

**Control plan:**
- **Steering:** the horizontal offset of the detected car's bounding box from the center of the frame feeds a PD controller.
- **Throttle:** the box's height, as a fraction of the frame, estimates distance. The rover drives faster when the target is far and eases off as it closes in to push.
- Both outputs are clamped and converted to pulse widths (1000–2000 µs at 50 Hz) for the PCA9685.

## Detection model

Labeled in Roboflow (single class: `RC Car`) and trained two ways:

| | YOLOv8n (Colab / Ultralytics) | YOLOv8s (Roboflow-hosted) |
|---|---|---|
| Dataset version | v2: 17 train / 4 val images | v3: 199 train / 56 val / 29 test images |
| Training | COCO-pretrained `yolov8n.pt`, 100 epochs, 640 px, AdamW (auto) | Roboflow Train |
| Validation | mAP50 **0.995**, mAP50-95 **0.871** (P 0.996, R 1.0) | mAP50 **90.1%**, mAP50-95 **84.1%** |
| Test | — | mAP50 100%, mAP50-95 95.8% (see caveat) |
| Weights | `best.pt`, 3.0M params, 8.1 GFLOPs, 6.3 MB | Roboflow hosted inference |

A quick check of the YOLOv8n weights on a still photo detected the car at 0.97 confidence. Inference took 0.8–5.8 ms per image on a datacenter GPU (Colab) and 13.5 ms in a single-image run. Laptop numbers are still to be measured.

**How to read these numbers:**
- The YOLOv8n validation score comes from **4 images**, so it is not a reliable estimate. Across training epochs, val mAP50-95 swung between 0.07 and 0.87.
- The YOLOv8s **test** score is inflated by **train/test leakage**: the dataset was split by frame, so adjacent frames from the same video ended up in both train and test. The 84.1% validation mAP50-95 is the more honest figure, and it may be inflated by leakage too.
- The still-image check used a photo from the same capture session as the training data, so it doesn't show how the model does on new scenes.
- **Next step:** re-split by recording/session and evaluate on freshly recorded footage that the model has never seen.

## Hardware

| Part | Notes |
|---|---|
| Raspberry Pi Zero 2W | Runs the receiver; I²C to the PCA9685 |
| PCA9685 16-ch PWM driver | I²C address `0x40`, 50 Hz |
| Steering servo | Channel 0; centers at ~1600 µs on this car (not 1500) |
| Hobbywing ESC + brushless motor | Channel 1; neutral 1500 µs |
| Laptop | Runs the controller (and later, detection) |

## Repository contents

| File | What it does |
|---|---|
| `laptop_controller.py` | Manual teleop. pygame window, WASD keys, sends `steering,throttle` (`L/R/N`, `F/B/N`) over UDP at 50 Hz. |
| `pi_receiver.py` | Runs on the Pi. Arms the ESC, listens on UDP 5005, maps commands to servo/ESC pulses, and logs every command to `dataset.csv`. |
| `hobbywing_setup.py` | ESC endpoint calibration (neutral → full forward → full reverse). Run with wheels off the ground. |
| `pca_min_test.py` | Minimal PCA9685 sanity check: sweeps duty cycle on channel 0. |
| `dataset.csv` | About 11 minutes of logged manual-driving commands (`timestamp,steering,throttle`, values in PCA9685 duty-cycle units). |

## Setup

On the Pi (enable I²C first via `raspi-config`):

```bash
pip install adafruit-circuitpython-pca9685 adafruit-blinka
i2cdetect -y 1          # should show 0x40
python3 pca_min_test.py # optional sanity check
python3 hobbywing_setup.py   # first time only, wheels off the ground
python3 pi_receiver.py
```

On the laptop:

```bash
pip install pygame
# set UDP_IP in laptop_controller.py to the Pi's IP
python3 laptop_controller.py
```

## Roadmap

- [x] PCA9685 bring-up and ESC calibration
- [x] Manual teleop over UDP with command logging
- [x] Label dataset and train YOLOv8 model in Roboflow
- [x] Train YOLOv8n in Colab and run inference on still images
- [ ] Re-split the dataset by recording session and evaluate on unseen footage
- [ ] Run the trained model on the laptop against a webcam/video feed
- [ ] PD steering + distance-based throttle controller
- [ ] Switch the UDP protocol from `L/R/F/B` to proportional pulse widths
- [ ] Failsafe: return to neutral if no packet arrives within a timeout
- [ ] Dry-run mode for `pi_receiver.py` (log pulses without a PCA9685 attached)
- [ ] Stream the Pi camera to the laptop
- [ ] End-to-end test on the car; tune PD gains
- [ ] Port the onboard code to C/C++

## Known issues

- `pi_receiver.py` opens `dataset.csv` in write mode, so each run overwrites the previous log.
- Steering and throttle are all-or-nothing (full left/right, fixed forward/reverse) until the proportional protocol lands.
- The detection metrics aren't trustworthy yet: the validation set is tiny, and there is frame-level train/test leakage (see [Detection model](#detection-model)).
- Training notebooks and weights aren't in this repo yet.
