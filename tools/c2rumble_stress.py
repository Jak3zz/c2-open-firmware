#!/usr/bin/env python3
"""c2rumble_stress.py: rumble the C2 without a pause and watch that its input
reports keep coming (Steam mode, SInput: on the C2 receiver, USB or
Bluetooth).

  tools/c2rumble_stress.py [--device /dev/hidrawN] [--minutes 10]
                           [--interval-ms 2] [--level 40] [--stall-ms 1000]

Writes the haptics command (03 01 02 La Lb Ra Rb, docs/sinput.md 2.5) every
--interval-ms, its amplitude switching between --level and a quarter of it so
every report differs, as a game's rumble does. Meanwhile it reads the pad's
input reports: none for --stall-ms is a stall. It prints a line every 10 s
(rumble commands written, input reports read per second) and stops at the
first stall, or after --minutes, with the rumble off.

Why: on the receiver link the host's rumble goes to the pad through the
receiver, which sent it into the Bluetooth library's unlocked command ring
from its app task. That race stalled the receiver for good during play
(2026-12-18: always with rumble on). This makes the race as likely as it
gets: an old receiver should stall within minutes, a fixed one not at all.
Keep the receiver's log running in another terminal
(tools/c2log.py --target receiver): a stall there shows as missing stats
lines, or, with the guard, "STALL: ... running: restarting".

Close Steam (or turn Steam Input off for the pad) first: it rumbles too.
Exit code: 0 no stall, 1 a stall, 2 no device.
"""
import argparse
import glob
import os
import select
import sys
import time

VID, PID = 0x2E8A, 0x10C6          # the SInput gamepad: the pad on USB, or the receiver with the pad linked
REPORT_LEN = 48                    # output report 0x03, with its ID


def find_hidraw():
    for d in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        try:
            with open(os.path.join(d, 'device', 'uevent')) as f:
                ev = dict(l.strip().split('=', 1) for l in f if '=' in l)
        except OSError:
            continue
        _, vid, pid = ev.get('HID_ID', '0:0:0').split(':')
        if int(vid, 16) == VID and int(pid, 16) == PID:
            return '/dev/' + os.path.basename(d), ev.get('HID_NAME', '?')
    return None, None


def haptics(left, right):
    r = bytes([0x03, 0x01, 0x02, left, left, right, right])
    return r + bytes(REPORT_LEN - len(r))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--device', help='hidraw node (default: find 2E8A:10C6)')
    ap.add_argument('--minutes', type=float, default=10)
    ap.add_argument('--interval-ms', type=float, default=2)
    ap.add_argument('--level', type=int, default=40, help='rumble amplitude 0..255 (default 40: gentle)')
    ap.add_argument('--stall-ms', type=float, default=1000)
    a = ap.parse_args()

    dev, name = (a.device, '?') if a.device else find_hidraw()
    if not dev:
        print('no SInput gamepad (2E8A:10C6) found: is the pad on and linked to the receiver, in Steam mode?')
        return 2
    print(f'{dev} ({name}): rumble every {a.interval_ms:g} ms for {a.minutes:g} min, stall at {a.stall_ms:g} ms '
          f'without input. Ctrl-C to stop.')
    fd = os.open(dev, os.O_RDWR | os.O_NONBLOCK)
    lo = max(1, a.level // 4)
    t0 = time.monotonic()
    end = t0 + a.minutes * 60
    last_in = t0
    next_out = t0
    next_print = t0 + 10
    sent = got = sent_p = got_p = errors = 0
    stalled = False
    try:
        while True:
            now = time.monotonic()
            if now >= end:
                break
            if now >= next_out:
                lvl = a.level if sent % 2 == 0 else lo
                try:
                    os.write(fd, haptics(lvl, lvl))
                    sent += 1
                except BlockingIOError:
                    pass                                    # the endpoint is busy: the next one
                except OSError as e:
                    errors += 1
                    if errors == 1 or errors % 100 == 0:
                        print(f'{now - t0:7.1f} s  write failed: {e} ({errors})')
                    if e.errno in (19, 5):                  # ENODEV / EIO: the device went away
                        print(f'{now - t0:7.1f} s  the device went away (the receiver restarted?)')
                        stalled = True
                        break
                next_out += a.interval_ms / 1000
                if next_out < now:
                    next_out = now                          # fell behind: don't burst
            wait = max(0.0, min(next_out, next_print, end) - time.monotonic())
            r, _, _ = select.select([fd], [], [], wait)
            if r:
                try:
                    while True:
                        os.read(fd, 64)
                        got += 1
                        last_in = time.monotonic()
                except (BlockingIOError, OSError):
                    pass
            now = time.monotonic()
            if (now - last_in) * 1000 >= a.stall_ms:
                print(f'{now - t0:7.1f} s  STALL: no input report for {(now - last_in) * 1000:.0f} ms '
                      f'(after {sent} rumble commands)')
                stalled = True
                break
            if now >= next_print:
                dt = 10
                print(f'{now - t0:7.1f} s  rumble {(sent - sent_p) / dt:4.0f}/s  input {(got - got_p) / dt:4.0f}/s'
                      + (f'  write errors {errors}' if errors else ''))
                sent_p, got_p = sent, got
                next_print += 10
    except KeyboardInterrupt:
        print('stopped')
    finally:
        try:
            os.write(fd, haptics(0, 0))
        except OSError:
            pass
        os.close(fd)
    print(f'{time.monotonic() - t0:.0f} s, {sent} rumble commands, {got} input reports: '
          + ('STALL' if stalled else 'no stall'))
    return 1 if stalled else 0


if __name__ == '__main__':
    sys.exit(main())
