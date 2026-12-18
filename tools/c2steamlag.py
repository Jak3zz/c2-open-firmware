#!/usr/bin/env python3
"""c2steamlag.py: how long a stick flick takes from the C2's own report to
Steam's virtual gamepad, the controller a game sees through Steam Input.

  tools/c2steamlag.py [--hidraw /dev/hidrawN] [--event /dev/input/eventN]
                      [--axis rx|ry|lx|ly] [--seconds 60]
  tools/c2steamlag.py --list

Reads the pad's raw SInput reports (hidraw, 2E8A:10C6: on the receiver or
over Bluetooth) and Steam's virtual gamepad (evdev) at the same time, with
one clock. Each flick of the stick past half way is timed twice: when the
pad's report showing it arrives on this PC, and when Steam's virtual
gamepad shows it. The difference is what Steam adds (its read cadence and
processing); the time the report took to get here is measured separately
(tools/c2lat.py). Flick the chosen stick (default the right one, the
camera) sharply to one side and let it spring back, about once a second.

Steam has to be running with Steam Input on for the pad and a game (or
Steam's controller test) open, so that the virtual gamepad exists:
--list shows the input devices to pick from. The virtual gamepad is found
by name ("Steam Virtual Gamepad", "Steam Deck"/"X-Box 360 pad" made by
Steam, with "virtual" in its sysfs path) unless --event names it.
"""
import argparse
import fcntl
import glob
import os
import re
import select
import statistics
import struct
import sys
import time

VID, PID = 0x2E8A, 0x10C6
EV_ABS = 3
AXES = {'lx': (8, 0), 'ly': (10, 1), 'rx': (12, 3), 'ry': (14, 4)}   # hidraw byte offset (after the ID), evdev ABS code
EVENT_FMT = 'llHHi'
EVENT_SIZE = struct.calcsize(EVENT_FMT)


def find_hidraw():
    for d in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        try:
            with open(os.path.join(d, 'device', 'uevent')) as f:
                ev = dict(l.strip().split('=', 1) for l in f if '=' in l)
        except OSError:
            continue
        bus, vid, pid = ev.get('HID_ID', '0:0:0').split(':')
        if int(vid, 16) == VID and int(pid, 16) == PID:
            return '/dev/' + os.path.basename(d), ev.get('HID_NAME', '?'), int(bus, 16)
    return None, None, None


def input_devices():
    out = []
    with open('/proc/bus/input/devices') as f:
        for block in f.read().strip().split('\n\n'):
            name = re.search(r'N: Name="(.*)"', block)
            sysfs = re.search(r'S: Sysfs=(.*)', block)
            ev = re.search(r'H: Handlers=.*?(event\d+)', block)
            if name and ev:
                out.append((name.group(1), sysfs.group(1) if sysfs else '', '/dev/input/' + ev.group(1)))
    return out


def find_steam_pad():
    for name, sysfs, dev in input_devices():
        if 'virtual' in sysfs and re.search(r'Steam Virtual Gamepad|X-Box 360 pad|Steam Deck|Xbox 360', name):
            return dev, name
    return None, None


def abs_range(fd, code):
    buf = bytearray(24)                                  # struct input_absinfo: value min max fuzz flat resolution
    fcntl.ioctl(fd, 0x80184540 + code, buf)             # EVIOCGABS(code)
    _, lo, hi, *_ = struct.unpack('6i', buf)
    return lo, hi


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--hidraw')
    ap.add_argument('--event')
    ap.add_argument('--axis', choices=AXES, default='rx')
    ap.add_argument('--seconds', type=float, default=60)
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()
    if a.list:
        print(find_hidraw())
        for name, sysfs, dev in input_devices():
            print(f'{dev:20s} {name:40s} {sysfs}')
        return 0

    hid, hname, bus = (a.hidraw, '?', 0) if a.hidraw else find_hidraw()
    evd, ename = (a.event, '?') if a.event else find_steam_pad()
    if not hid:
        print('no C2 (2E8A:10C6 hidraw) found: is the pad on, in Steam mode?')
        return 2
    if not evd:
        print("no Steam virtual gamepad found: is Steam running with a game (or its controller test) open? "
              "See --list, then --event /dev/input/eventN")
        return 2
    off, code = AXES[a.axis]
    hfd = os.open(hid, os.O_RDONLY | os.O_NONBLOCK)
    efd = os.open(evd, os.O_RDONLY | os.O_NONBLOCK)
    lo, hi = abs_range(efd, code)
    mid, half = (lo + hi) / 2, (hi - lo) / 2
    link = {0x05: 'Bluetooth', 0x03: 'USB (receiver or cable)'}.get(bus, '?')
    print(f'pad {hid} ({hname}, {link}) -> Steam {evd} ({ename}), axis {a.axis}, {a.seconds:g} s.')
    print('Flick the stick sharply past half way and let it spring back, about once a second.')

    def frac_hid(b):
        return struct.unpack_from('<h', b, off)[0] / 32767

    h_arm = e_arm = True
    pending = []                                         # hidraw crossing times not yet matched
    lags = []
    t0 = time.monotonic()
    try:
        while time.monotonic() - t0 < a.seconds:
            r, _, _ = select.select([hfd, efd], [], [], 0.5)
            now = time.monotonic()
            if hfd in r:
                try:
                    while True:
                        b = os.read(hfd, 64)
                        if len(b) > off + 1 and b[0] == 0x01:
                            v = abs(frac_hid(b))
                            if h_arm and v > 0.5:
                                h_arm = False
                                pending.append(now)
                            elif v < 0.25:
                                h_arm = True
                except BlockingIOError:
                    pass
            if efd in r:
                try:
                    while True:
                        b = os.read(efd, EVENT_SIZE * 64)
                        for i in range(0, len(b) - EVENT_SIZE + 1, EVENT_SIZE):
                            _, _, typ, c, val = struct.unpack_from(EVENT_FMT, b, i)
                            if typ != EV_ABS or c != code:
                                continue
                            v = abs((val - mid) / half) if half else 0
                            if e_arm and v > 0.5:
                                e_arm = False
                                pending = [p for p in pending if now - p < 1.0]
                                if pending:
                                    lag = (now - pending.pop(0)) * 1000
                                    lags.append(lag)
                                    print(f'  flick {len(lags):3d}: {lag:6.1f} ms')
                                else:
                                    print('  (Steam moved without a pad flick before it: skipped)')
                            elif v < 0.25:
                                e_arm = True
                except BlockingIOError:
                    pass
    except KeyboardInterrupt:
        pass
    if len(lags) >= 3:
        s = sorted(lags)
        print(f'{len(s)} flicks: pad report -> Steam virtual gamepad: min {s[0]:.1f}  median {statistics.median(s):.1f}  '
              f'p90 {s[int(len(s) * 0.9)]:.1f}  max {s[-1]:.1f} ms')
    else:
        print(f'{len(lags)} flicks timed: too few (is the right stick mapped to the virtual gamepad\'s {a.axis}?)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
