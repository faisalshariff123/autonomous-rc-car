"""Runs on the PI. Replaces pi_receiver.py.
Accepts "steer_us,throttle_us" (autonomy.py) and the old "L,F" letters (laptop_controller.py).
If commands stop arriving, the car goes to neutral by itself."""
import socket, time
import board, busio, adafruit_pca9685

STEER_CENTER, STEER_MIN, STEER_MAX = 1600, 1000, 2000
THR_NEUTRAL, THR_MIN, THR_MAX = 1500, 1300, 1650      # THR_MAX is the hard speed limit
TIMEOUT = 0.4                                         # seconds without a command -> stop
STEER_KEYS = {"L": 2000, "R": 1000, "N": STEER_CENTER}
THR_KEYS = {"F": 1580, "B": 1300, "N": THR_NEUTRAL}

pwm = adafruit_pca9685.PCA9685(busio.I2C(board.SCL, board.SDA))
pwm.frequency = 50


def drive(steer_us, thr_us):
    steer_us = max(STEER_MIN, min(STEER_MAX, steer_us))
    thr_us = max(THR_MIN, min(THR_MAX, thr_us))
    pwm.channels[0].duty_cycle = int(steer_us / 20000 * 65535)
    pwm.channels[1].duty_cycle = int(thr_us / 20000 * 65535)


drive(STEER_CENTER, THR_NEUTRAL)
time.sleep(2)
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 5005))
sock.settimeout(TIMEOUT)
print("Armed! Waiting for commands (Ctrl+C to stop)", flush=True)

connected = False
try:
    while True:
        try:
            s, t = sock.recvfrom(64)[0].decode().strip().split(",")
            s = STEER_KEYS[s] if s in STEER_KEYS else int(s)
            t = THR_KEYS[t] if t in THR_KEYS else int(t)
        except socket.timeout:
            drive(STEER_CENTER, THR_NEUTRAL)
            if connected:
                print("Lost connection, stopped", flush=True)
            connected = False
            continue
        except ValueError:
            continue                                  # garbled packet, ignore it
        if not connected:
            print("Receiving commands", flush=True)
        connected = True
        drive(s, t)
except KeyboardInterrupt:
    pass
finally:
    drive(STEER_CENTER, THR_NEUTRAL)
