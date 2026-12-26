"""Runs on the PI. Finds the throttle value where the motor starts turning.
KEEP THE WHEELS OFF THE GROUND. Stop pi_drive.py first (only one program can drive the PCA9685).

Run it, wait for 'Armed', switch the ESC ON, listen for the ESC beeps, then press Enter.
It steps the throttle up from 1500 every 1.5 s. Press Ctrl+C the moment the wheels spin
and note the last number printed. Ctrl+C always puts the motor back to neutral."""
import time
import board, busio, adafruit_pca9685

NEUTRAL, START, STOP, STEP = 1500, 1520, 1750, 10   # never goes above STOP
THR_CH, STEER_CH, STEER_CENTER = 1, 0, 1600

pwm = adafruit_pca9685.PCA9685(busio.I2C(board.SCL, board.SDA))
pwm.frequency = 50


def thr(us):
    pwm.channels[THR_CH].duty_cycle = int(us / 20000 * 65535)


pwm.channels[STEER_CH].duty_cycle = int(STEER_CENTER / 20000 * 65535)
thr(NEUTRAL)
print("Armed (sending neutral 1500). Switch the ESC on now and wait for its beeps.")
try:
    input("Wheels off the ground? Press Enter to start...")
    thr(NEUTRAL)
    time.sleep(1)
    for us in range(START, STOP + 1, STEP):
        thr(us)
        print(f"throttle {us}", flush=True)
        time.sleep(1.5)
    print(f"Reached {STOP} with no Ctrl+C. If the wheels never moved, the ESC is not armed or needs calibration.")
except KeyboardInterrupt:
    print(f"\nStopped. Last value sent: {us if 'us' in dir() else NEUTRAL}")
finally:
    thr(NEUTRAL)
    time.sleep(0.5)
    print("Motor back to neutral.")
