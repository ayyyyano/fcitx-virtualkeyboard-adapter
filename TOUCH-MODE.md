# Touchscreen mode for wvkbd

This branch extends `horriblename/fcitx-virtualkeyboard-adapter` with a `TouchMode` option. The Fcitx5 addon publishes text focus and caret geometry when that option is enabled. A separate controller processes touchscreen taps and signals the existing `wvkbd.service`. Both parts can run without a Hyprland plugin or Hyprland development headers.

## Behavior

- Tap an editable field on the touchscreen to show wvkbd, including while a physical keyboard is attached.
- While wvkbd is visible, tapping an editable field or a key in its panel keeps it open. Tapping elsewhere hides it.
- Focus changes and mouse or touchpad clicks do not change visibility. The Fcitx5 addon does not read key events or surrounding text.
- With the optional Hyprland Lua configuration below, physical typing hides wvkbd. Virtual keystrokes from wvkbd and Fcitx5 continue to reach the editor with the keyboard open.
- Tap-based field detection uses the Fcitx5 focus and caret signals that applications expose. When a client supplies text focus without caret geometry, the controller can only confirm that the tap was inside the window containing the focused text context. A client with no Fcitx5 text focus can still use the regular wvkbd shortcut.

The controller discovers accessible touchscreen event devices through udev. Devices tagged as keyboards are excluded. It opens the touchscreen through libinput without grabbing it. The controller uses Hyprland's user IPC for output, window and layer geometry. Lock status comes from DMS IPC when available, with a logind fallback. If the touchscreen output cannot be inferred on a multi-monitor setup, pass `--output` with its Hyprland output name.

## Build and diagnose

```sh
make check
```

Build dependencies are Fcitx5 development headers, libinput, libsystemd, a C compiler, and a C++20 compiler. The controller uses Python 3.10 or later. Keep `touch-reader` next to `touch_bridge.py` when installing. The existing Fcitx5 engine and wvkbd service are reused.

To hide wvkbd on physical typing with Hyprland 0.57's Lua configuration, copy `hyprland/touch-osk-keyboard.lua` to `~/.config/hypr/` and add `require("touch-osk-keyboard")` to `hyprland.lua`. The module uses non-consuming bindings filtered to physical keyboards while wvkbd is visible. Standalone Alt and Super and the existing Super+K and Super+Alt+K toggle shortcuts bypass these bindings.

```sh
python3 ~/.local/lib/touch-osk-adapter/touch_bridge.py --check
journalctl --user -u touch-osk-adapter.service
```

If `--check` reports that the touchscreen is unreadable, grant the active login session access to its touchscreen event node with a udev rule. `udev/71-touch-osk-elan.rules` matches only the ELAN digitizer on the Flow Z13. `udev/71-touch-osk-touchscreen.rules.example` is a portable alternative that matches touchscreen-only event nodes on any model. The controller discovers devices in either case and needs no membership in the `input` group.
