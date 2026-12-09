#!/usr/bin/env bash
# Low-latency scrcpy launcher tuned for Team Fight Tactics (click/drag).
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: tft-scrcpy.sh [options]

Options:
  --audio          Forward phone audio (off by default for lower latency)
  --screen-off     Turn the phone screen off while mirroring
  --h265           Use H.265 instead of H.264 (smaller stream, more latency)
  --h264           Use H.264 (default; kept for compatibility)
  --size N         Max video dimension (default 1920; 1280-1600 = lower latency)
  --fps N          Max capture fps (default 60; 90/120 if the phone and game run faster)
  --no-tune        Don't pass low-latency encoder options
  --no-keys        Don't start the hotkey mapper (tft-keys.py)
  --wireless       Prefer a TCP/IP adb device if one is connected
  --serial SERIAL  Use a specific adb serial (USB or IP:port)
  -h, --help       Show this help

Environment:
  ADB_SERIAL       Same as --serial
  TFT_SCRCPY_EXTRA Extra args appended to scrcpy (quoted string split by words)
EOF
}

AUDIO=0
SCREEN_OFF=0
CODEC=h264
MAX_SIZE=1920
MAX_FPS=60
TUNE=1
KEYS=1
PREFER_WIRELESS=0
SERIAL="${ADB_SERIAL:-}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --audio) AUDIO=1; shift ;;
    --screen-off) SCREEN_OFF=1; shift ;;
    --h264) CODEC=h264; shift ;;
    --h265) CODEC=h265; shift ;;
    --size) MAX_SIZE="${2:?}"; shift 2 ;;
    --fps) MAX_FPS="${2:?}"; shift 2 ;;
    --no-tune) TUNE=0; shift ;;
    --no-keys) KEYS=0; shift ;;
    --wireless) PREFER_WIRELESS=1; shift ;;
    --serial) SERIAL="${2:?}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! command -v adb >/dev/null || ! command -v scrcpy >/dev/null; then
  echo "Need adb and scrcpy on PATH. See README.md for install instructions." >&2
  exit 1
fi

adb start-server >/dev/null

pick_serial() {
  local line serial state
  local -a usb_devs=() tcp_devs=()

  while read -r line; do
    [[ -z "$line" || "$line" == List* ]] && continue
    serial=$(awk '{print $1}' <<<"$line")
    state=$(awk '{print $2}' <<<"$line")
    [[ "$state" != "device" ]] && continue
    if [[ "$serial" == *:* ]]; then
      tcp_devs+=("$serial")
    else
      usb_devs+=("$serial")
    fi
  done < <(adb devices)

  if [[ -n "$SERIAL" ]]; then
    printf '%s\n' "$SERIAL"
    return
  fi

  if [[ "$PREFER_WIRELESS" -eq 1 && ${#tcp_devs[@]} -gt 0 ]]; then
    printf '%s\n' "${tcp_devs[0]}"
    return
  fi
  if [[ ${#usb_devs[@]} -gt 0 ]]; then
    printf '%s\n' "${usb_devs[0]}"
    return
  fi
  if [[ ${#tcp_devs[@]} -gt 0 ]]; then
    printf '%s\n' "${tcp_devs[0]}"
    return
  fi
  return 1
}

if ! SERIAL=$(pick_serial); then
  echo "No authorized adb device found." >&2
  echo "On the phone: enable USB debugging, set USB mode to File transfer," >&2
  echo "accept the RSA prompt, then re-run. See README.md." >&2
  adb devices -l >&2 || true
  exit 1
fi

echo "Using device: $SERIAL"

# Encoder hints (Android MediaFormat keys): realtime priority, emit each frame
# as soon as it is encoded, no B-frames. Encoders ignore keys they don't know.
LOW_LATENCY_OPTS="priority:int=0,latency:int=1,max-bframes:int=0"

build_args() {
  local codec="$1" tune="$2"
  ARGS=(
    --serial="$SERIAL"
    --video-codec="$codec"
    --max-size="$MAX_SIZE"
    --max-fps="$MAX_FPS"
    --window-title=TFT
    --stay-awake
    --keyboard=uhid
  )
  [[ "$tune" -eq 1 ]] && ARGS+=(--video-codec-options="$LOW_LATENCY_OPTS")
  [[ "$AUDIO" -eq 0 ]] && ARGS+=(--no-audio)
  [[ "$SCREEN_OFF" -eq 1 ]] && ARGS+=(--turn-screen-off)
  return 0
}

# shellcheck disable=SC2206
EXTRA=( ${TFT_SCRCPY_EXTRA:-} )

# Hotkeys -> taps (TFT mobile ignores the keyboard). Needs a calibrated map.
KEYS_CONF="${XDG_CONFIG_HOME:-$HOME/.config}/tft-linux/keys.conf"
if [[ "$KEYS" -eq 1 ]]; then
  if [[ -f "$KEYS_CONF" ]]; then
    "$(dirname "$0")/tft-keys.py" --serial "$SERIAL" &
    KEYS_PID=$!
    trap 'kill "$KEYS_PID" 2>/dev/null' EXIT
  else
    echo "Hotkeys off: run scripts/tft-keys.py --calibrate to set them up." >&2
  fi
fi

build_args "$CODEC" "$TUNE"
set +e
scrcpy "${ARGS[@]}" "${EXTRA[@]}"
status=$?
set -e

# Exit 1 = start failure (2 = device disconnected). Retry once with plain
# H.264 and no encoder options in case the codec or options were rejected.
if [[ $status -eq 1 && ( "$CODEC" != "h264" || "$TUNE" -eq 1 ) ]]; then
  echo "scrcpy failed (exit $status); retrying with plain H.264..." >&2
  build_args h264 0
  set +e
  scrcpy "${ARGS[@]}" "${EXTRA[@]}"
  status=$?
  set -e
fi

exit "$status"
