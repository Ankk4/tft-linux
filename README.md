# TFT on Linux (phone + scrcpy)

Play Team Fight Tactics from your Linux desktop by mirroring a real Android
phone with [scrcpy](https://github.com/Genymobile/scrcpy).

As of 2026, Riot's mobile anti-cheat makes TFT crash on Waydroid and
commercial emulators. The PC client needs desktop Vanguard (not viable on
Linux). A physical phone is the workable path.

## Quick start

```bash
./scripts/tft-scrcpy.sh                 # basic: mirror + touch, audio on the phone
./scripts/tft-scrcpy.sh --audio         # forward phone audio to the PC
./scripts/tft-scrcpy.sh --screen-off    # phone screen off while mirroring
./scripts/tft-scrcpy.sh --wireless      # use a Wi-Fi adb connection
./scripts/tft-scrcpy.sh --size 1600     # smaller stream = lower latency
./scripts/tft-scrcpy.sh --serial SERIAL # pick a specific device (USB or IP:port)
```

## Dependencies

You need `scrcpy`, `adb` (android-tools / platform-tools), and udev rules for
Android devices:

| Distro | Command |
|--------|---------|
| Arch | `sudo pacman -S --needed scrcpy android-tools android-udev` |
| Debian / Ubuntu | `sudo apt install scrcpy adb android-sdk-platform-tools-common` |
| Fedora | `sudo dnf install scrcpy android-tools android-udev-rules` |

Then add yourself to the `adbusers` group (skip if your distro's udev rules
don't use it):

```bash
sudo usermod -aG adbusers "$USER"   # then log out/in once
```

## udev rule (only if needed)

Stock udev rules cover most devices. If `adb devices` stays empty with a
working cable and debugging enabled, find your phone's USB vendor ID:

```bash
lsusb
# e.g. Bus 001 Device 004: ID 339b:1234 Honor Device Co., Ltd.
```

Create `/etc/udev/rules.d/51-android.rules` (vendor ID from `lsusb`, lowercase):

```
SUBSYSTEM=="usb", ATTR{idVendor}=="339b", MODE="0660", GROUP="adbusers", TAG+="uaccess"
```

Then:

```bash
sudo udevadm control --reload-rules && sudo udevadm trigger
```

## Phone setup (one-time)

1. **Developer options**: Settings → About phone → tap *Build number* 7 times.
2. Enable **USB debugging**. Some vendors (Huawei/HONOR, Xiaomi, …) have extra
   ADB toggles like *USB debugging (Security settings)* or *Allow ADB debugging
   in charge only mode* — enable those too if present.
3. Plug in USB. Set USB mode to **File transfer / MTP** (not Charge only).
4. Accept the **Allow USB debugging?** RSA prompt on the phone.
5. Confirm:

```bash
adb devices
# expect: <serial>    device
```

If the list is empty, USB debugging is still off or the cable is charge-only.
If you see `unauthorized`, unlock the phone and accept the prompt.

Install **Teamfight Tactics** from the Play Store on the phone and sign in.

## Play

```bash
./scripts/tft-scrcpy.sh
```

Defaults: H.264 @ 60 fps, max dimension 1920, low-latency encoder hints, no audio forwarding (game audio
stays on the phone), stay-awake, UHID keyboard for chat. Mouse click/drag maps
to touch (what TFT needs).

Useful flags:

| Flag | Effect |
|------|--------|
| `--audio` | Forward phone audio to the PC |
| `--screen-off` | Blank the phone display while mirroring |
| `--size N` | Max video dimension (default 1920) |
| `--fps N` | Max capture fps (default 60) |
| `--h265` | Use H.265 (less bandwidth, more latency; mainly for Wi-Fi) |
| `--no-tune` | Skip the low-latency encoder options |
| `--no-keys` | Don't start the hotkey mapper |
| `--wireless` | Prefer a TCP/IP adb device |
| `--serial SERIAL` | Pin a specific device |

## Hotkeys (D, F, 1-5)

TFT mobile ignores the keyboard, so `scripts/tft-keys.py` turns keys into
taps. Keys only count while the scrcpy window has focus. Set it up once:

```bash
./scripts/tft-keys.py --calibrate
```

Start a game, hold the phone in landscape, and tap each button **on the
phone itself** when asked: Reroll (`D`), Buy XP (`F`), shop slots (`1`-`5`).
The map is saved to `~/.config/tft-linux/keys.conf`. After that,
`tft-scrcpy.sh` starts the mapper automatically.

- `F12` pauses/resumes hotkeys (e.g. while typing in chat).
- Add another key: `./scripts/tft-keys.py --calibrate KEY_G`.
- Holding a key holds the touch.
- `E`/`W` (sell/move the unit under the cursor) aren't supported, because the
  mapper can't see the mouse position. Drag units instead.

The mapper runs a second, control-only scrcpy-server session to inject
the taps, so it needs no root and no extra installs.

## Lowering latency

Mirroring always adds some delay over playing on the phone. Each frame is
captured, encoded, sent, decoded and drawn by the compositor. The launcher
already cuts what it can. In order of impact:

1. **Use USB**, not Wi-Fi. Wi-Fi adds delay and jitter.
2. **H.264** (default). Phone hardware encoders and the PC's software decoder
   are faster with it than with H.265. H.265 only saves bandwidth, which USB
   doesn't need.
3. **Smaller stream**: `--size 1600` or `--size 1280` means fewer pixels to
   encode and decode. Go as low as stays readable.
4. **Let Hyprland tear** for the TFT window. This skips up to a frame of
   compositor delay:

   ```
   general {
       allow_tearing = true
   }
   windowrule = immediate on, match:title ^TFT$
   ```

   Tearing only kicks in when the window is fullscreen (`Alt`+`f`).
5. **Higher fps** (`--fps 90` or `--fps 120`) only helps if the game runs
   above 60 fps on the phone. Turn on its high frame rate setting first.
6. **Phone performance mode** / turn off battery saver. A throttled phone
   encodes more slowly.

Run with `TFT_SCRCPY_EXTRA='--print-fps'` to check the actual frame rate.

## Wireless (optional)

With USB already authorized and phone on the same Wi-Fi:

```bash
./scripts/pair-wireless.sh
# unplug cable
./scripts/tft-scrcpy.sh --wireless
```

## Controls (scrcpy)

- Left click / drag: touch
- Right click: back
- Middle click: home
- `Alt`+`f`: fullscreen toggle
- Pinch: `Ctrl`+click-drag

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `adb devices` empty | Enable USB debugging; try another cable/port; File transfer mode |
| `unauthorized` | Unlock phone, accept RSA; or revoke USB debugging authorizations and replug |
| Permission denied on `/dev/bus/usb/...` | udev rule + `adbusers` group + re-login (see above) |
| Device invisible despite udev rule | Toggle USB debugging off/on; try another cable; enable extra ADB toggles if your vendor has them |
| Black / laggy video | Lower size: `--size 1280`; see *Lowering latency* |
| Hotkeys do nothing | Click the scrcpy window first; check `F12` didn't pause them; re-run `--calibrate` |
| Fails to start | The launcher retries plain H.264 automatically; or pass `--no-tune` |

## Why not Waydroid / Wine?

Documented for context only. Do not expect them to work for current TFT sets.
