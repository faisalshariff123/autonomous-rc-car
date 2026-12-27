# AGENTS.md

Rescue Rover: an autonomous RC car that finds a stuck RC car, drives to it and bumps it free. A Raspberry Pi Zero 2W on the car streams video and drives the servo and ESC; a laptop runs YOLOv8 and the control loop. See `README.md` for the full picture.

## Dev environment tips

- **Two machines.** `laptop/` runs on the laptop, `pi/` runs on the Pi. On the Pi the files sit flat in `~/auto_car/autonomous-rc-car/` (no `pi/` folder), so copy changes with e.g. `scp pi/pi_drive.py <user>@10.42.0.1:~/auto_car/autonomous-rc-car/`.
- **Network.** The laptop joins the Pi's WiFi hotspot, which has no internet. The Pi is `10.42.0.1`. Install packages before joining the hotspot.
- **Laptop setup:** `./install_laptop.sh` (installs `ultralytics`, `opencv-python`, `pygame-ce` with `--break-system-packages`). Python 3.14 needs `pygame-ce`, not `pygame`.
- **GPU.** YOLO runs on CUDA (GTX 1650, 4 GB). Never enable FP16 / `half=True`: on this GPU the model then detects nothing. Leave `ENHANCE` (CLAHE) off: tested, it lowers confidence.
- **Video.** The Pi's `pi-streamer` systemd service serves MJPEG at `http://10.42.0.1:8000/stream`, 640x480 at 15 fps. Don't start `pi/cam.py` while the service runs (port 8000 is taken). Higher resolutions lag.
- **Commands.** The laptop sends `steer_us,throttle_us` over UDP to port 5005; `pi/pi_drive.py` turns them into PCA9685 pulses (servo on channel 0, ESC on channel 1).
- **Pulse values.** Steering centre 1600 µs (2000 = full left, 1200 = full right). Throttle neutral 1500 µs; the motor doesn't move below about 1600, cruise is 1640, 1700 is already too fast, and the Pi clamps at 1750.
- **Video orientation.** Don't rotate or flip the video in code unless the user asks. `FLIP = False` is the default; `F` toggles it live.
- **Model.** `laptop/best.pt` is YOLOv8s with exactly three classes: `RC Car`, `RC_Car_Stuck`, `toy-car`. Never add the Roboflow project-name class (`RC-Cars-Obstacles-Walls`).
- **Training happens on Google Colab, not on this laptop.** Use `colab/train_colab.ipynb`: fine-tune from the current `best.pt` on old and new data together with `lr0=0.001`, so the model doesn't forget what it learnt before.
- **Data flow for retraining:** record frames with `R` in `autonomy.py` → `laptop/prelabel.py` → label in Roboflow (workspace `rescue-rover`) → export YOLOv8 → Colab.

## Testing instructions

- **Wheels off the ground** for any change to steering, throttle or the control loop, until steering and stopping are checked.
- **Syntax check before handing anything over:** `python3 -m py_compile laptop/*.py pi/*.py`.
- **Without the car:** `autonomy.py` can be tested against a fake MJPEG server on localhost (point `STREAM` at it) and a UDP listener on port 5005 to see the commands it sends.
- **Without the Pi:** `pi/pca_min_test.py` checks the PCA9685 (`i2cdetect -y 1` should show `40`). `pi/throttle_test.py` steps the throttle to find the dead zone.
- **Safety stops must keep working:** the Pi goes neutral after 0.4 s with no command; the laptop goes neutral after 1 s without video or 0.4 s without the target, and sends neutral on exit. Check these after touching the loop.
- **Model changes:** compare old vs new on the test split (the Colab notebook does this), then check the overlay's `seen: yolo X%` line on a live run. Test-split scores are optimistic because neighbouring frames end up in both train and test.
- Measure, don't guess. If a setting is meant to improve detection or lag, test it and report the numbers.

## PR instructions

- Commit as `faisalshariff123 <recoveryyyyy03@gmail.com>` (set in this repo's git config). Other emails link to a different GitHub account.
- Push over SSH (`git@github.com:faisalshariff123/autonomous-rc-car.git`). Run `git pull` first; changes are sometimes pushed from elsewhere.
- Don't commit `dataset/`, `runs/`, `colab/*.zip` or `laptop/best_old.pt` (all in `.gitignore`). `laptop/best.pt` is committed; replace it only with a model that has been compared against the old one.
- Keep `README.md` in sync: status, controls, file list, roadmap and the model section.
- Don't force-push or rewrite history unless the user asks.

## Security

- Make sure that the Raspberry Pi has a password-secured hotspot (WPA2/WPA3, not open). Anyone on the hotspot can send UDP commands to port 5005 and drive the car.
- Change the Pi's default login password and keep SSH to the hotspot only.
- Never commit keys, tokens or passwords: the AnythingLLM API key, GitHub tokens and SSH private keys stay out of the repo.
- Keep the throttle clamp in `pi/pi_drive.py` and the command timeout on the Pi; they are the safety net when WiFi drops.
