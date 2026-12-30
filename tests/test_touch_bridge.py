from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from touch_bridge import Controller, Desktop, Focus, TapTracker, classify_tap, matches_editor, touchscreen_devices


MONITOR = {'id': 0, 'name': 'eDP-1', 'x': 0, 'y': 0, 'width': 2560, 'height': 1600, 'scale': 1.6}
WINDOW = {'address': 'editor', 'monitor': 0, 'xwayland': False, 'at': (0, 50), 'size': (1600, 950)}
FOCUSED = Focus(500, 3, False, (100, 450, 0, 24))


def desktop(visible=False):
    layers = [{'namespace': 'wvkbd', 'x': 0, 'y': 600, 'w': 1600, 'h': 400}] if visible else []
    return Desktop([MONITOR], {'eDP-1': {'levels': {'2': layers}}}, WINDOW, 0, '[[Auto]]')


class TouchBridgeTests(unittest.TestCase):
    def test_selects_touchscreens_only(self):
        database = ('E: DEVNAME=/dev/input/event1\nE: ID_INPUT_KEYBOARD=1\nE: ID_BUS=usb\n\n'
                    'E: DEVNAME=/dev/input/event2\nE: ID_INPUT_TOUCHPAD=1\n\n'
                    'E: DEVNAME=/dev/input/event3\nE: ID_INPUT_TOUCHSCREEN=1\n\n'
                    'E: DEVNAME=/dev/input/event4\nE: ID_INPUT_TOUCHSCREEN=1\nE: ID_INPUT_KEYBOARD=1\n')
        with (patch('touch_bridge.command', return_value=database),
              patch('touch_bridge.os.access', return_value=True),
              patch.dict('touch_bridge.os.environ', {'XDG_SEAT': 'seat0'})):
            self.assertEqual(set(touchscreen_devices()), {'event3'})

    def test_inside_outside_and_editor(self):
        self.assertIsNone(classify_tap((500, 780), desktop(True), FOCUSED))
        self.assertEqual(classify_tap((500, 500), desktop(True), FOCUSED).touch_mode, 'hide')
        tap = classify_tap((500, 500), desktop(), FOCUSED)
        self.assertEqual(tap.touch_mode, 'show')
        self.assertTrue(matches_editor(tap, desktop(), FOCUSED))
        self.assertFalse(matches_editor(tap, desktop(), None))
        self.assertFalse(matches_editor(tap, replace(desktop(), window={**WINDOW, 'xwayland': True}), FOCUSED))
        same_editor_outside_line = classify_tap((500, 240), desktop(), FOCUSED)
        self.assertFalse(matches_editor(same_editor_outside_line, desktop(), FOCUSED))
        no_caret = Focus(500, 3, False, (0, 0, 0, 0))
        self.assertTrue(matches_editor(tap, desktop(), no_caret))
        self.assertFalse(matches_editor(tap, replace(desktop(), window={**WINDOW, 'address': 'other'}), no_caret))

    def test_xwayland_caret_uses_monitor_pixel_coordinates(self):
        screen = replace(desktop(True), monitors=[{**MONITOR, 'y': 200}],
                         window={**WINDOW, 'xwayland': True, 'at': (0, 250)},
                         xwayland_zero_scaling=True)
        focus = Focus(500, 3, True, (100, 448, 0, 32))
        self.assertTrue(matches_editor(classify_tap((500, 485), screen, focus), screen, focus))
        self.assertFalse(matches_editor(classify_tap((500, 350), screen, focus), screen, focus))

    def test_xwayland_bottom_caret_follows_resize_until_refreshed(self):
        window = {**WINDOW, 'xwayland': True, 'size': (1600, 530)}
        screen = replace(desktop(True), window=window, xwayland_zero_scaling=True)
        old_window = {**window, 'size': (1600, 950)}
        focus = Focus(500, 3, True, (100, 1568, 0, 24))
        self.assertTrue(matches_editor(classify_tap((500, 555), screen, focus), screen,
                                       focus, (old_window, focus)))
        self.assertFalse(matches_editor(classify_tap((500, 350), screen, focus), screen,
                                        focus, (old_window, focus)))

    def test_drag_and_multitouch_do_not_toggle(self):
        tracker = TapTracker()
        finger, other = ('event3', 0), ('event3', 1)
        self.assertEqual(tracker.update('down', finger, (.5, .5), 1), 'begin')
        tracker.update('move', finger, (.6, .5), 1.1)
        self.assertIsNone(tracker.update('up', finger, (0, 0), 1.2))
        tracker.update('down', finger, (.5, .5), 2)
        tracker.update('down', other, (.5, .5), 2.1)
        self.assertIsNone(tracker.update('up', finger, (0, 0), 2.2))
        self.assertIsNone(tracker.update('up', other, (0, 0), 2.3))
        tracker.update('down', finger, (.5, .5), 3)
        self.assertEqual(tracker.update('up', finger, (0, 0), 3.1), 'finish')

    def test_only_touch_controls_visibility_without_device_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            controller = Controller(Path(directory) / 'focus', {}, None, observe=False)
            with (patch('touch_bridge.Desktop.read', return_value=desktop()),
                  patch('touch_bridge.Focus.read', return_value=FOCUSED),
                  patch('touch_bridge.touchscreen_devices', side_effect=AssertionError('tap checked devices')),
                  patch('touch_bridge.command', return_value='false'),
                  patch.object(controller, 'delay', return_value=0),
                  patch.object(controller, 'signal') as signal):
                controller.event('mouse event3 0 .5 .5')
                controller.event('touchpad event3 0 .5 .5')
                controller.event('key event3 0 .5 .5')
                controller.settle()
                signal.assert_not_called()

                controller.event('down event3 0 .5 .5')
                controller.event('up event3 0 0 0')
                controller.settle()
                signal.assert_called_once_with('SIGUSR2', 'show after text-field tap')

                signal.reset_mock()
                with patch('touch_bridge.Desktop.read', return_value=desktop(True)):
                    controller.event('mouse event3 0 .5 .4')
                    controller.event('touchpad event3 0 .5 .4')
                    controller.settle()
                    signal.assert_not_called()
                    controller.event('down event3 0 .5 .8')
                    controller.event('up event3 0 0 0')
                    controller.settle()
                    signal.assert_not_called()
                    controller.event('down event3 0 .5 .5')
                    controller.event('up event3 0 0 0')
                    controller.settle()
                    signal.assert_not_called()
                    controller.event('down event3 0 .5 .4')
                    controller.event('up event3 0 0 0')
                    with patch('touch_bridge.Focus.read', return_value=Focus(500, 4, False, (100, 400, 0, 24))):
                        controller.settle()
                    signal.assert_not_called()
                    controller.event('down event3 0 .5 .4')
                    controller.event('up event3 0 0 0')
                    controller.settle()
                    signal.assert_called_once_with('SIGUSR1', 'hide after outside tap')
