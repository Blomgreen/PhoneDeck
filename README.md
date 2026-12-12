# PhoneDeck

**A control deck for many phones at once.** Plug in your Android phones, and PhoneDeck shows every screen on one dashboard — live video embedded right inside the app, with real touch, swipe and keyboard control. Pop any stream out to its own window, tune per-device settings, and let the deck keep everything running: it restarts streams that die and resumes devices when they reconnect.

![PhoneDeck](docs/screenshot.png)

*Two phones streaming side by side — video embedded in device cards, controls above each video.*

## Features

- **Embedded live video** — each phone's scrcpy stream is embedded directly inside its device card (no separate windows cluttering your desktop). The card automatically matches the stream's orientation, so landscape games display landscape.
- **Full control from the deck** — click = tap, drag = swipe, right-click = Back, and your keyboard types into the phone. Input goes straight to the device through scrcpy's native input.
- **Pop out / pop back in** — every stream can be popped out into its own window and returned to its card with one click. The stream never restarts when you do; it's the same live window being moved.
- **Hard refresh that actually works** — re-scans devices, revives stuck streams and cleans up orphan windows in one click. No need to close and reopen the app.
- **Watchdog** — streams that exit are automatically restarted (with backoff), and devices resume streaming when they reconnect. Per-device opt-out available.
- **Live device info** — battery level, Android version, online/offline status and stream uptime on every card.
- **Auto-tile** — popped-out windows are arranged in a grid automatically when streams start.
- **Mute all / per-device volume**, keep-awake while streaming, bitrate and resolution limits, audio forwarding.
- **Single file** — the whole app is one `PhoneDeck.py`. No installer, no services, no telemetry.

## Requirements

| Dependency | Needed for | Notes |
|---|---|---|
| Python 3.9+ | running the app | |
| [PySide6](https://pypi.org/project/PySide6/) | the UI | `pip install PySide6` or your distro package |
| [scrcpy](https://github.com/Genymobile/scrcpy) ≥ 2 | video streaming | must be on your `PATH` |
| Android platform-tools ([adb](https://developer.android.com/tools/adb)) | device discovery | must be on your `PATH` |
| [xdotool](https://github.com/dolsen/xdotool) | embedded views + tiling | **Linux only** — without it (or on Windows) streams open as their own scrcpy windows |

### Installing

```bash
# Debian / Ubuntu / Raspberry Pi OS
sudo apt install python3-pyside6 scrcpy adb x11-utils xdotool

# Fedora
sudo dnf install python3-pyside6 scrcpy android-tools xdotool

# Arch / Manjaro
sudo pacman -S python-pyside6 scrcpy android-tools xdotool

# or via pip for the Python side
pip install PySide6
```

Windows works too: install [scrcpy](https://github.com/Genymobile/scrcpy) and platform-tools, make sure both are on `PATH`, and run `python PhoneDeck.py`. Embedded video and tiling are Linux/X11 features — on Windows each stream opens as its own scrcpy window, which PhoneDeck tracks and manages all the same.

## Quick start

1. Enable **Developer options → USB debugging** on your phone(s).
2. Connect them over USB (accept the RSA fingerprint prompt on each phone).
3. Run:

```bash
python3 PhoneDeck.py
```

Every online phone appears as a card and starts streaming (if *auto-start* is enabled in Settings, otherwise hit **▶ Start all**). That's it.

> **Wireless works as well:** `adb connect <phone-ip>:5555` first, and the device shows up in the deck like any other.

## Using the deck

- **▶ Start all / ■ Stop all** — start or stop every stream.
- **Hard refresh (⟳)** — re-scan devices, revive stuck streams, reap leftover windows. Use this instead of restarting the app.
- **Tile windows** — arrange popped-out windows in a grid. *Auto-tile* does this automatically on stream start.
- **Mute all** — toggle the ringer/mute on every phone at once.
- **Per card:**
  - **■ Stop / ▶ Start stream** for that device; **⟳** restarts its stream.
  - **⧉ pop-out** — move the stream to its own window (stream keeps running). It becomes **⧉ Re-embed** — one click brings it back into the card.
  - **▾ options** — per-device overrides: bitrate, max resolution, audio, keep-awake, auto-restart.
  - **Volume slider** — the phone's media volume; speaker icon mutes.
- **Input on a video** — left-click taps, click-drag swipes, right-click goes Back, and the keyboard types into the phone (works both embedded and popped out).

## Settings

The gear icon opens Settings: default bitrate and max resolution, audio forwarding, keep-awake, auto-restart, borderless windows, auto-tile, and **start streams automatically when the app opens**. Per-device settings live in the card's ▾ menu and override the defaults.

Everything is stored in `~/.config/PhoneDeck/config.json` — safe to edit or back up. Window positions, pop-out geometry and device options are remembered between runs.

## Troubleshooting

- **No devices showing** — check `adb devices`. If a phone shows *unauthorized*, accept the debugging prompt on the phone screen. For wireless, `adb connect` first.
- **Streams open as separate windows instead of embedding** — embedding needs `xdotool` and an X11/XWayland session on Linux. Install xdotool and hit hard refresh; on Wayland-native sessions make sure XWayland is available.
- **A stream died and didn't come back** — check that the device's auto-restart isn't disabled in its ▾ menu, then use hard refresh.
- **Black video on a device** — the phone's screen may be off/asleep; wake it with the phone's power button. *Keep device awake while streaming* (on by default) prevents this.
- **Laggy video** — lower the bitrate (e.g. 2M) or set a max resolution in the device's ▾ menu.

## How it works (short version)

PhoneDeck discovers devices over `adb`, runs one `scrcpy` per phone, and — on Linux — reparents each scrcpy window into the matching device card over X11. That means the video is rendered by scrcpy itself (hardware-decoded, low latency) with its native input handling, and the card's video area adapts to whatever orientation scrcpy picks. Popping out is just a reparent back to a top-level window — the stream never restarts. A watchdog thread restarts dead streams and resumes reconnecting devices.

## License

MIT — use it, fork it, ship it.
