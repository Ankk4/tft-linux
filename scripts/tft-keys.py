#!/usr/bin/env python3
"""Map PC keys to taps on the phone for TFT (reroll, buy XP, shop slots...).

TFT mobile ignores keyboard input, so this turns keys pressed in the scrcpy
window into touches:

  scrcpy window --(uhid keyboard)--> phone --(getevent)--> this script
  this script --(2nd scrcpy-server, control only)--> touch injected on phone

Keys only reach the phone while the scrcpy window is focused, so typing
elsewhere on the PC never triggers taps.

  tft-keys.py --calibrate   # tap each button on the phone once
  tft-keys.py               # run the mapper (tft-scrcpy.sh starts it for you)
"""
import argparse
import os
import random
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
                      "tft-linux", "keys.conf")
SERVER_LOCAL = os.environ.get("SCRCPY_SERVER_PATH", "/usr/share/scrcpy/scrcpy-server")
SERVER_REMOTE = "/data/local/tmp/tft-keys-server.jar"
TOGGLE_KEY = "KEY_F12"  # pause/resume hotkeys (e.g. while typing in chat)
POINTER_ID = 0x7F7F  # distinct from scrcpy's mouse/finger ids

# Default key -> button name; calibration asks for each in this order.
DEFAULT_ACTIONS = [
    ("KEY_D", "Reroll"),
    ("KEY_F", "Buy XP"),
    ("KEY_1", "Shop slot 1"),
    ("KEY_2", "Shop slot 2"),
    ("KEY_3", "Shop slot 3"),
    ("KEY_4", "Shop slot 4"),
    ("KEY_5", "Shop slot 5"),
]


def adb(serial, *args, **kw):
    return subprocess.run(["adb", "-s", serial, *args], capture_output=True, text=True, **kw)


def pick_serial(serial):
    if serial:
        return serial
    out = subprocess.run(["adb", "devices"], capture_output=True, text=True).stdout
    devs = [l.split()[0] for l in out.splitlines()[1:] if l.endswith("\tdevice")]
    if not devs:
        sys.exit("No authorized adb device.")
    usb = [d for d in devs if ":" not in d]
    return (usb or devs)[0]


def display_info(serial):
    """Return (width, height, rotation) of the current display orientation."""
    out = adb(serial, "shell", "dumpsys window displays").stdout
    size = re.search(r"cur=(\d+)x(\d+)", out)
    rot = re.search(r"mCurrentRotation=ROTATION_(\d+)", out)
    if not size:
        sys.exit("Could not read the display size from dumpsys.")
    return int(size.group(1)), int(size.group(2)), int(rot.group(1)) if rot else 0


def load_config():
    keys = {}
    if not os.path.exists(CONFIG):
        return keys
    with open(CONFIG) as f:
        for line in f:
            line = line.split("#", 1)[0].split()
            if len(line) >= 3:
                keys[line[0].upper()] = (float(line[1]), float(line[2]))
    return keys


# ---------------------------------------------------------------- calibration

def find_touchscreen(serial):
    """Return (path, max_x, max_y) of the device reporting ABS_MT_POSITION_X."""
    out = adb(serial, "shell", "getevent -pl").stdout
    dev = None
    for line in out.splitlines():
        m = re.match(r"add device \d+: (\S+)", line)
        if m:
            dev, mx = m.group(1), None
            continue
        m = re.search(r"ABS_MT_POSITION_([XY]).*max (\d+)", line)
        if m and dev:
            if m.group(1) == "X":
                mx = int(m.group(2))
            else:
                return dev, mx, int(m.group(2))
    sys.exit("No touchscreen found on the phone.")


def read_tap(proc):
    """Read raw getevent lines until a finger lifts; return last (x, y)."""
    x = y = None
    for line in proc.stdout:
        parts = line.split()
        if len(parts) < 3:
            continue
        code, val = parts[1], parts[2]
        if code == "ABS_MT_POSITION_X":
            x = int(val, 16)
        elif code == "ABS_MT_POSITION_Y":
            y = int(val, 16)
        elif code == "ABS_MT_TRACKING_ID" and val == "ffffffff" and x is not None and y is not None:
            return x, y
    sys.exit("getevent stopped.")


def raw_to_display_fraction(x, y, mx, my, rotation):
    """Touch panel coords are in the natural (portrait) orientation."""
    fx, fy = x / mx, y / my
    if rotation == 90:
        return fy, 1 - fx
    if rotation == 180:
        return 1 - fx, 1 - fy
    if rotation == 270:
        return 1 - fy, fx
    return fx, fy


def calibrate(serial, only_key=None):
    dev, mx, my = find_touchscreen(serial)
    keys = load_config()
    actions = [(only_key.upper(), only_key.upper())] if only_key else DEFAULT_ACTIONS
    print("Open a TFT game on the phone, held the way you play (landscape).")
    print("For each button, tap it ON THE PHONE itself (not in the scrcpy window).\n")
    proc = subprocess.Popen(["adb", "-s", serial, "shell", "-tt", "getevent", "-l", dev],
                            stdout=subprocess.PIPE, text=True)
    try:
        for key, name in actions:
            print(f"  Tap: {name}  (key {key.removeprefix('KEY_')}) ...", end="", flush=True)
            _, _, rot = display_info(serial)
            fx, fy = raw_to_display_fraction(*read_tap(proc), mx, my, rot)
            keys[key] = (fx, fy)
            print(f" {fx:.4f}, {fy:.4f}")
            time.sleep(0.3)
    finally:
        proc.terminate()
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w") as f:
        f.write("# key  x  y   (fractions of the landscape screen; run --calibrate to redo)\n")
        for key, (fx, fy) in keys.items():
            f.write(f"{key} {fx:.4f} {fy:.4f}\n")
    print(f"\nSaved {CONFIG}")


# ---------------------------------------------------------------- mapper

class Injector:
    """A control-only scrcpy-server session used to inject touches."""

    def __init__(self, serial):
        self.serial = serial
        version = subprocess.run(["scrcpy", "--version"], capture_output=True,
                                 text=True).stdout.split()[1]
        scid = random.randrange(1, 0x7FFFFFFF)
        self.scid = f"{scid:08x}"
        name = f"scrcpy_{scid:08x}"
        r = adb(serial, "push", SERVER_LOCAL, SERVER_REMOTE)
        if r.returncode:
            sys.exit(f"Failed to push scrcpy-server: {r.stderr.strip()}")
        self.server = subprocess.Popen(
            ["adb", "-s", serial, "shell", f"CLASSPATH={SERVER_REMOTE}", "app_process", "/",
             "com.genymobile.scrcpy.Server", version, f"scid={scid:08x}", "log_level=warn",
             "video=false", "audio=false", "control=true", "tunnel_forward=true",
             "send_device_meta=false", "send_dummy_byte=false", "cleanup=false",
             "power_on=false", "clipboard_autosync=false"])
        port = adb(serial, "forward", "tcp:0", f"localabstract:{name}").stdout.strip()
        self.forward = f"tcp:{port}"
        for _ in range(50):
            try:
                self.sock = socket.create_connection(("127.0.0.1", int(port)))
                self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                # adb accepts before the server listens; a closed socket means "not yet".
                self.sock.settimeout(0.1)
                try:
                    if self.sock.recv(1) == b"":
                        raise OSError
                except socket.timeout:
                    pass
                self.sock.settimeout(None)
                return
            except OSError:
                time.sleep(0.1)
        self.close()
        sys.exit("Could not connect to the control server.")

    def touch(self, down, x, y, w, h):
        msg = struct.pack(">BBqiiHHHii", 2, 0 if down else 1, POINTER_ID, x, y, w, h,
                          0xFFFF if down else 0, 0, 0)
        self.sock.sendall(msg)

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass
        if hasattr(self, "forward"):
            adb(self.serial, "forward", "--remove", self.forward)
        self.server.terminate()
        adb(self.serial, "shell", f"pkill -f scid={self.scid}")


def run(serial, verbose):
    keys = load_config()
    if not keys:
        sys.exit(f"No key map at {CONFIG}. Run: {sys.argv[0]} --calibrate")
    inj = Injector(serial)
    # Watch every input device; only act on keys from scrcpy's uhid keyboard.
    ev = subprocess.Popen(["adb", "-s", serial, "shell", "-tt", "getevent", "-l"],
                          stdout=subprocess.PIPE, text=True, bufsize=1)
    names, cur_dev, held, enabled = {}, None, None, True
    size = list(display_info(serial)[:2])

    def watch_size():  # keep adb calls off the key path; tracks rotation
        while True:
            time.sleep(2)
            try:
                size[:] = display_info(serial)[:2]
            except Exception:
                pass
    threading.Thread(target=watch_size, daemon=True).start()
    print(f"tft-keys: {len(keys)} keys mapped, {TOGGLE_KEY.removeprefix('KEY_')} pauses/resumes.",
          flush=True)
    try:
        for line in ev.stdout:
            m = re.match(r"add device \d+: (\S+)", line)
            if m:
                cur_dev = m.group(1)
                continue
            m = re.match(r'\s+name:\s+"(.*)"', line)
            if m and cur_dev:
                names[cur_dev] = m.group(1)
                continue
            parts = line.split()
            if len(parts) != 4 or parts[1] != "EV_KEY":
                continue
            dev, key, state = parts[0].rstrip(":"), parts[2], parts[3]
            if names.get(dev) != "scrcpy" or state == "REPEAT":
                continue
            if key == TOGGLE_KEY:
                if state == "DOWN":
                    enabled = not enabled
                    print(f"tft-keys: {'on' if enabled else 'paused'}", flush=True)
                continue
            if not enabled or key not in keys:
                continue
            if state == "DOWN":
                if held:
                    inj.touch(False, *held)
                w, h = size
                fx, fy = keys[key]
                held = (round(fx * (w - 1)), round(fy * (h - 1)), w, h)
                inj.touch(True, *held)
                if verbose:
                    print(f"{key} -> {held[0]},{held[1]}", flush=True)
            elif held:
                inj.touch(False, *held)
                held = None
    except KeyboardInterrupt:
        pass
    finally:
        ev.terminate()
        inj.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--serial", default=os.environ.get("ADB_SERIAL"))
    p.add_argument("--calibrate", nargs="?", const="", metavar="KEY",
                   help="tap each button on the phone to record it (or only KEY, e.g. KEY_G)")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # run cleanup on kill
    serial = pick_serial(a.serial)
    if a.calibrate is not None:
        calibrate(serial, a.calibrate or None)
    else:
        run(serial, a.verbose)


if __name__ == "__main__":
    main()
