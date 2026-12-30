#!/usr/bin/python3
"""Show wvkbd only in response to taps from accessible touchscreen devices."""

import argparse
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import selectors
import subprocess
import time


TOUCH_SETTLE = 0.15
TAP_LIMIT = 0.85
MOVE_LIMIT = 0.015


def command(*arguments):
    return subprocess.check_output(arguments, text=True, timeout=1)


def touchscreen_devices():
    database = command('/usr/bin/udevadm', 'info', '--export-db', '--subsystem-match=input')
    result = {}
    seat = os.environ.get('XDG_SEAT', 'seat0')
    for record in database.split('\n\n'):
        properties = dict(line[3:].split('=', 1) for line in record.splitlines()
                          if line.startswith('E: ') and '=' in line)
        path = properties.get('DEVNAME', '')
        if (re.fullmatch(r'/dev/input/event\d+', path)
                and properties.get('ID_SEAT', 'seat0') == seat
                and properties.get('ID_INPUT_TOUCHSCREEN') == '1'
                and properties.get('ID_INPUT_KEYBOARD') != '1'
                and os.access(path, os.R_OK)):
            result[Path(path).name] = properties
    return result


def session_locked():
    try:
        state = command('/usr/bin/dms', 'ipc', 'call', 'lock', 'isLocked').strip()
        if state in {'true', 'false'}:
            return state == 'true'
    except (OSError, subprocess.SubprocessError):
        pass
    session = os.environ.get('XDG_SESSION_ID')
    if not session:
        seat = os.environ.get('XDG_SEAT', 'seat0')
        session = command('/usr/bin/loginctl', 'show-seat', seat, '-p', 'ActiveSession', '--value').strip()
    return not session or command('/usr/bin/loginctl', 'show-session', session, '-p', 'LockedHint', '--value').strip() != 'no'


def inside(point, box):
    px, py = point
    x, y, width, height = box
    return x <= px < x + width and y <= py < y + height


@dataclass(frozen=True)
class Desktop:
    monitors: list
    layers: dict
    window: dict
    transform: int
    output: str
    xwayland_zero_scaling: bool = False

    @classmethod
    def read(cls):
        query = ('monitors;layers;activewindow;getoption input:touchdevice:transform;'
                 'getoption input:touchdevice:output;getoption xwayland:force_zero_scaling')
        data = command('/usr/bin/hyprctl', '-j', '--batch', query).lstrip()
        values = []
        decode = json.JSONDecoder().raw_decode
        for _ in range(6):
            value, offset = decode(data)
            values.append(value)
            data = data[offset:].lstrip()
        monitors, layers, window, transform, output, xwayland = values
        return cls(monitors, layers, window, transform.get('int', 0), output.get('str', ''),
                   xwayland.get('bool', False))

    def point(self, normalized, output):
        output = output or self.output
        monitor = next((m for m in self.monitors if m['name'] == output), None)
        if monitor is None:
            # One internal panel gives a useful default even with a docked monitor.
            internal = [m for m in self.monitors if m['name'].startswith(('eDP-', 'LVDS-', 'DSI-'))]
            candidates = internal or self.monitors
            if len(candidates) != 1:
                return None
            monitor = candidates[0]
        x, y = normalized
        transforms = ((x, y), (1-y, x), (1-x, 1-y), (y, 1-x),
                      (1-x, y), (y, x), (x, 1-y), (1-y, 1-x))
        if 0 <= self.transform < len(transforms):
            x, y = transforms[self.transform]
        width, height = monitor['width'], monitor['height']
        if monitor.get('transform', 0) % 2:
            width, height = height, width
        return (monitor['x'] + x * width / monitor['scale'],
                monitor['y'] + y * height / monitor['scale'])

    def keyboard_boxes(self):
        return [(p['x'], p['y'], p['w'], p['h'])
                for monitor in self.layers.values() for layers in monitor['levels'].values() for p in layers
                if p.get('namespace') == 'wvkbd' and p['w'] > 0 and p['h'] > 0]


@dataclass(frozen=True)
class Focus:
    pid: int
    context: int
    x11: bool
    caret: tuple

    @property
    def identity(self):
        return (self.pid, self.context)

    @classmethod
    def read(cls, path):
        try:
            pid, context, x11, *rect = map(int, path.read_text().split())
            if pid <= 1 or len(rect) != 4:
                return None
            os.kill(pid, 0)
            return cls(pid, context, bool(x11), tuple(rect))
        except (OSError, ValueError):
            return None


@dataclass(frozen=True)
class Tap:
    point: tuple
    touch_mode: str
    previous_window: str | None
    focus: Focus | None


def classify_tap(point, desktop, focus):
    boxes = desktop.keyboard_boxes()
    if any(inside(point, box) for box in boxes):
        return None
    return Tap(point, 'hide' if boxes else 'show', desktop.window.get('address'), focus)


def matches_editor(tap, desktop, focus, last_caret=None):
    window = desktop.window
    if not focus or not window.get('address') or bool(window.get('xwayland')) != focus.x11:
        return False
    location, size = window.get('at'), window.get('size')
    if not location or not size or not inside(tap.point, (*location, *size)):
        return False

    previous = tap.focus
    if not previous or previous.identity != focus.identity:
        return True
    if tap.previous_window != window['address']:
        return False

    # An input context can stay focused after a tap on the application's background.
    # Use the caret line for a second tap when the input context did not change.
    _, caret_y, _, caret_height = focus.caret
    if caret_height <= 0:
        # Some clients report text focus without providing a caret rectangle.
        return True
    _, y = tap.point
    origin_y, scale = 0, 1
    if focus.x11:
        monitor = next((m for m in desktop.monitors if m.get('id') == window.get('monitor')), None)
        if monitor:
            # Hyprland places every XWayland output at y=0. With force_zero_scaling,
            # its X11 positions and sizes use physical pixels.
            origin_y = monitor['y']
            if desktop.xwayland_zero_scaling:
                scale = monitor['scale']
        # An X11 client can leave its screen-relative caret at the old position
        # when the dock changes the tiled window's height. Track a caret near
        # the bottom edge through that resize until the client publishes it again.
        if last_caret:
            old_window, old_focus = last_caret
            if (focus == old_focus and window['address'] == old_window['address']
                    and window.get('monitor') == old_window.get('monitor')):
                old_bottom = old_window['at'][1] + old_window['size'][1]
                bottom = location[1] + size[1]
                if 0 <= old_bottom - (origin_y + caret_y / scale) <= 32:
                    caret_y += (bottom - old_bottom) * scale
    tolerance = 20 * scale
    return any(caret_y - tolerance <= line * scale <= caret_y + caret_height + tolerance
               for line in (y - origin_y, y - location[1]))


class TapTracker:
    def __init__(self):
        self.fingers = set()
        self.started = None

    def update(self, kind, finger, position, now):
        if kind == 'reset':
            self.fingers = {key for key in self.fingers if key[0] != finger[0]}
            self.started = None
        elif kind == 'down':
            self.fingers.add(finger)
            self.started = (position, now) if len(self.fingers) == 1 else None
            if self.started:
                return 'begin'
        elif kind == 'move' and self.started and math.dist(position, self.started[0]) > MOVE_LIMIT:
            self.started = None
        elif kind == 'up':
            was_down = finger in self.fingers
            self.fingers.discard(finger)
            started, self.started = self.started, None
            if was_down and started and not self.fingers and now - started[1] <= TAP_LIMIT:
                return 'finish'
        return None


class Controller:
    def __init__(self, focus_path, inventory, output, observe):
        self.focus_path = focus_path
        self.inventory = inventory
        self.output = output
        self.observe = observe
        self.tracker = TapTracker()
        self.tap = None
        self.pending = None
        self.last_caret = None

    def event(self, line):
        fields = line.split()
        if len(fields) == 2 and fields[0] == 'reset':
            self.tracker.update('reset', (fields[1], -1), (0, 0), time.monotonic())
            self.tap = self.pending = None
            return
        if len(fields) != 5:
            return
        kind, name, slot, x, y = fields
        now = time.monotonic()
        position = (float(x), float(y))
        transition = self.tracker.update(kind, (name, int(slot)), position, now)
        if kind == 'down':
            self.tap = self.pending = None
        if transition == 'begin':
            focus = Focus.read(self.focus_path)
            desktop = Desktop.read()
            output = self.output or self.inventory.get(name, {}).get('WL_OUTPUT')
            point = desktop.point(position, output)
            if point is not None:
                self.tap = classify_tap(point, desktop, focus)
        elif transition == 'finish' and self.tap:
            self.pending = (now + TOUCH_SETTLE, self.tap)

    def delay(self):
        return max(0, self.pending[0] - time.monotonic()) if self.pending else None

    def settle(self):
        if self.pending is None or self.delay() > 0:
            return
        _, tap = self.pending
        self.pending = None
        if session_locked():
            return
        desktop = Desktop.read()
        visible = bool(desktop.keyboard_boxes())
        focus = Focus.read(self.focus_path)
        editor_tap = matches_editor(tap, desktop, focus, self.last_caret)
        window = desktop.window
        if not focus or not window.get('at') or not window.get('size'):
            self.last_caret = None
        elif (not self.last_caret or self.last_caret[1] != focus
              or self.last_caret[0].get('address') != window.get('address')):
            self.last_caret = (window, focus)
        if tap.touch_mode == 'hide' and visible and not editor_tap:
            self.signal('SIGUSR1', 'hide after outside tap')
        elif tap.touch_mode == 'show' and not visible and editor_tap:
            self.signal('SIGUSR2', 'show after text-field tap')

    def signal(self, signum, message):
        if not self.observe:
            command('/usr/bin/systemctl', '--user', 'kill', '--kill-whom=main',
                    '--signal=' + signum, 'wvkbd.service')
        print(('Observed: ' if self.observe else '') + message, flush=True)


def run_reader(reader, controller, check):
    monitor_command = ['/usr/bin/udevadm', 'monitor', '--udev', '--subsystem-match=input']
    inputs = sorted(p['DEVNAME'] for p in controller.inventory.values())
    with (subprocess.Popen([reader, *inputs], stdout=subprocess.PIPE, bufsize=0) as process,
          subprocess.Popen(monitor_command, stdout=subprocess.PIPE, bufsize=0) as monitor):
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                if not selector.select(2) or process.stdout.readline() != b'ready\n':
                    raise RuntimeError('The touchscreen reader could not open a device')
                if check:
                    print('Opened touchscreen device without grabbing it')
                    return

                print('Listening for touchscreen taps', flush=True)
                selector.register(monitor.stdout, selectors.EVENT_READ)
                # The helper emits one line per event. Do not buffer reads across selector calls.
                fd = process.stdout.fileno()
                buffer = b''
                while True:
                    for key, _ in selector.select(controller.delay()):
                        if key.fileobj is monitor.stdout:
                            if not os.read(monitor.stdout.fileno(), 4096):
                                raise RuntimeError('The device monitor stopped')
                            inventory = touchscreen_devices()
                            if inventory.keys() != controller.inventory.keys():
                                print('Touchscreen devices changed; reopening input', flush=True)
                                return
                            controller.inventory = inventory
                            continue
                        content = os.read(fd, 4096)
                        if not content:
                            raise RuntimeError('The touchscreen reader stopped')
                        lines = (buffer + content).split(b'\n')
                        buffer = lines.pop()
                        for line in lines:
                            try:
                                controller.event(line.decode('ascii'))
                            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                                controller.tap = controller.pending = None
                                print(f'Touch event skipped: {type(error).__name__}', flush=True)
                    try:
                        controller.settle()
                    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                        print(f'Touch action skipped: {type(error).__name__}', flush=True)
        finally:
            process.terminate()
            monitor.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', help='Override touchscreen output when it cannot be inferred')
    parser.add_argument('--observe', action='store_true', help='Report actions without changing wvkbd visibility')
    parser.add_argument('--check', action='store_true', help='Verify read access and exit')
    options = parser.parse_args()
    focus_path = Path(os.environ['XDG_RUNTIME_DIR']) / f'touch-osk-{os.environ["WAYLAND_DISPLAY"]}.focus'
    reader = Path(__file__).resolve().with_name('touch-reader')
    while True:
        inventory = touchscreen_devices()
        if not inventory:
            parser.exit(1, 'No touchscreen device is readable by this session\n')
        run_reader(reader, Controller(focus_path, inventory, options.output, options.observe), options.check)
        if options.check:
            return


if __name__ == '__main__':
    main()
