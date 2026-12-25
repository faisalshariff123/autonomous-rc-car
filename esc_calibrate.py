#!/usr/bin/env python3
"""Hobbywing ESC throttle calibration. You press Enter to move between steps,
so there is time to press the SET button on the ESC. WHEELS OFF THE GROUND."""
import board, busio, adafruit_pca9685

ESC_CH = 1
NEUTRAL, FORWARD, REVERSE = 1500, 2000, 1000   # pulse widths in us

pwm = adafruit_pca9685.PCA9685(busio.I2C(board.SCL, board.SDA))
pwm.frequency = 50


def send(us):
    pwm.channels[ESC_CH].duty_cycle = int(us / 20000 * 65535)


try:
    send(NEUTRAL)
    print("Sending NEUTRAL. The ESC should be OFF right now.")
    input("1) Hold SET, switch the ESC on, let go of SET as soon as the LED flashes.\n"
          "   Then press Enter here... ")
    input("2) NEUTRAL: press SET once, wait for 1 flash/beep, then Enter... ")
    send(FORWARD)
    input("3) FULL THROTTLE: press SET once, wait for 2 flashes/beeps, then Enter... ")
    send(REVERSE)
    input("4) FULL REVERSE: press SET once, wait for 3 flashes/beeps, then Enter RIGHT AWAY... ")
    send(NEUTRAL)
    print("Back at NEUTRAL. Calibration done.")
    input("5) Switch the ESC OFF, then press Enter to exit... ")
finally:
    send(NEUTRAL)
