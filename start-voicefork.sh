#!/usr/bin/env bash
# Run Voicefork on Linux. First run sets everything up (5-15 min with AI voices) and shows a progress bar.
#
#   ./start-voicefork.sh              start Voicefork (or double-click it / use the menu entry it creates)
#   ./start-voicefork.sh --diagnose   test the whole audio chain and print a report ("no sound" problems)
#   ./start-voicefork.sh --uninstall  remove Voicefork (asks before deleting anything)
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT" || exit 1
SELF="$ROOT/$(basename "${BASH_SOURCE[0]}")"
VENV="$ROOT/.venv"
VPY="$VENV/bin/python"
LOG="$ROOT/install-log.txt"

case "${1:-}" in
    --diagnose)
        if [ ! -x "$VPY" ]; then
            echo " Voicefork isn't installed yet. Run ./start-voicefork.sh once first."
            exit 1
        fi
        exec "$VPY" -m voicefork diagnose
        ;;
    --uninstall)
        exec bash "$ROOT/uninstall-voicefork.sh" "${@:2}"
        ;;
    -h | --help)
        sed -n '2,6p' "$SELF" | sed 's/^# \{0,1\}//'
        exit 0
        ;;
esac

# .venv/.ready holds the package lists it was set up with. A newer version with
# different lists re-runs the install, which is quick: pip skips what is already there.
REQ="$(mktemp "${TMPDIR:-/tmp}/voicefork-req.XXXXXX")"
trap 'rm -f "$REQ"' EXIT
cat "$ROOT/requirements.txt" "$ROOT/requirements-ai.txt" > "$REQ"

say() { printf ' %s\n' "$*"; }

pause() {
    # keep a spawned terminal window open long enough to read the message
    if [ -t 0 ]; then
        printf '\n Press Enter to close. '
        read -r _ || true
    fi
}

fail() {
    echo
    say "Setup failed. The last lines of the install log ($LOG):"
    echo
    tail -n 12 "$LOG" 2>/dev/null | sed 's/^/   /'
    echo
    say "Please open an issue on GitHub and attach that file. Common causes on Linux:"
    say "  - no venv module:       sudo apt install python3-venv   (Debian/Ubuntu)"
    say "  - no network / blocked: pip could not reach pypi.org or download.pytorch.org"
    say "  - a package that must be compiled (e.g. evdev) and no compiler:"
    say "                          sudo apt install build-essential python3-dev"
    pause
    exit 1
}

# ---- progress bar ----------------------------------------------------------------
# pip can't say up front how much it will download, so the percentage is an estimate: the
# megabytes the network card received while a step ran, against what each step usually needs.
# It never goes backwards, never shows 100% before the end, and costs nothing if the guess is off.
EST_PIP=5        # MB: pip itself
EST_APP=350      # PySide6, NumPy, SciPy, ...
EST_AI=250       # transformers, librosa, faiss, ...
BAR_W=30
TOTAL_MB=1
DONE_MB=0
LAST_BUCKET=-1
case "${LC_ALL:-${LC_CTYPE:-${LANG:-}}}" in
    *[Uu][Tt][Ff]-8* | *[Uu][Tt][Ff]8*) FULL="█"; EMPTY="░" ;;
    *) FULL="#"; EMPTY="-" ;;
esac

# bytes received on all network interfaces except loopback ($VF_NETDEV only exists so tests can fake it)
rx_bytes() {
    local n
    n="$(awk -F'[: ]+' 'NR > 2 && $2 != "lo" { s += $3 } END { printf "%.0f", s }' "${VF_NETDEV:-/proc/net/dev}" 2>/dev/null)"
    echo "${n:-0}"
}

human_mb() {   # 1234 -> "1.2 GB", 312 -> "312 MB"
    if [ "$1" -ge 1024 ]; then
        printf '%d.%d GB' $(($1 / 1024)) $((($1 % 1024) * 10 / 1024))
    else
        printf '%d MB' "$1"
    fi
}

# what pip is doing right now, from the log: "Downloading torch-2.7.1+cpu-....whl"
current_item() {
    tail -n 40 "$LOG" 2>/dev/null |
        grep -E '^ *(Collecting|Downloading|Installing collected|Building wheel|Preparing metadata)' |
        tail -n 1 | sed -E 's#^ *Downloading [^ ]*/([^/ ]+).*#Downloading \1#; s#^ +##' | cut -c1-48
}

# draw_bar <MB counted so far> <text>
draw_bar() {
    local mb=$1 text=$2 pct filled i bar="" cols room bucket
    pct=$((100 * mb / TOTAL_MB))
    [ "$pct" -gt 100 ] && pct=100
    if [ -t 1 ]; then
        cols="$(tput cols 2>/dev/null || echo 80)"
        filled=$((pct * BAR_W / 100))
        for ((i = 0; i < BAR_W; i++)); do
            if [ "$i" -lt "$filled" ]; then bar+="$FULL"; else bar+="$EMPTY"; fi
        done
        room=$((cols - BAR_W - 12))
        [ "$room" -lt 10 ] && room=10
        printf '\r\033[K [%s] %3d%%  %s' "$bar" "$pct" "${text:0:$room}"
    else
        bucket=$((pct / 10))   # output goes to a file: one line per 10 %
        if [ "$bucket" != "$LAST_BUCKET" ]; then
            LAST_BUCKET=$bucket
            printf ' %3d%%  %s\n' "$pct" "$text"
        fi
    fi
}

# run_step "label" <estimated MB to download> command...
run_step() {
    local label=$1 est=$2 pid rc real shown cap start item
    shift 2
    echo "=== $label" >> "$LOG"
    "$@" >> "$LOG" 2>&1 &
    pid=$!
    start="$(rx_bytes)"
    cap=$((est * 98 / 100))
    while kill -0 "$pid" 2>/dev/null; do
        real=$((($(rx_bytes) - start) / 1048576))
        [ "$real" -lt 0 ] && real=0
        shown=$real
        [ "$shown" -gt "$cap" ] && shown=$cap
        item="$(current_item)"
        draw_bar $((DONE_MB + shown)) "$label · $(human_mb "$real")${item:+ · $item}"
        sleep 0.4
    done
    wait "$pid"
    rc=$?
    DONE_MB=$((DONE_MB + est))
    [ "$rc" -eq 0 ] && draw_bar "$DONE_MB" "$label"
    return "$rc"
}

step_failed() {
    echo
    fail
}

# ---- first run / update ------------------------------------------------------------
# Setup can take a while, so it needs a window you can see. When started from a menu entry
# or a file manager there is no terminal: open one and run this script again inside it.
relaunch_in_terminal() {   # relaunch_in_terminal <terminal command and flags>...
    rm -f "$REQ"           # exec skips the EXIT trap
    exec "$@" bash "$SELF"
}

visible() {
    if [ -t 1 ] || [ -n "${VF_SHOWN:-}" ]; then
        return 0
    fi
    export VF_SHOWN=1
    if command -v x-terminal-emulator >/dev/null 2>&1; then relaunch_in_terminal x-terminal-emulator -e; fi
    if command -v gnome-terminal >/dev/null 2>&1; then relaunch_in_terminal gnome-terminal --; fi
    if command -v konsole >/dev/null 2>&1; then relaunch_in_terminal konsole -e; fi
    if command -v xfce4-terminal >/dev/null 2>&1; then relaunch_in_terminal xfce4-terminal -x; fi
    if command -v xterm >/dev/null 2>&1; then relaunch_in_terminal xterm -e; fi
    return 0   # no terminal emulator found: carry on without one
}

# Voicefork needs Python 3.10 - 3.12, 3.12 recommended: the AI voices use numpy 1.x, which
# has no build for 3.13+. Confirm each candidate really reports a supported version.
find_python() {
    local c
    for c in python3.12 python3.11 python3.10 python3 python; do
        if command -v "$c" >/dev/null 2>&1 &&
           "$c" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 12) else 1)' >/dev/null 2>&1; then
            echo "$c"
            return 0
        fi
    done
    return 1
}

setup() {
    local py est_torch torch_label index plan
    if ! py="$(find_python)"; then
        echo
        say "Voicefork needs Python 3.10, 3.11 or 3.12 and none was found (3.13+ doesn't work yet)."
        say "Install one next to your system Python, for example:"
        say "  Debian/Ubuntu:  sudo apt install python3.12 python3.12-venv"
        say "  Fedora:         sudo dnf install python3.12"
        say "  Arch:           yay -S python312   (AUR)"
        say "  Any distro:     uv python install 3.12   (https://docs.astral.sh/uv/)"
        say "Then run this again."
        pause
        exit 1
    fi

    : > "$LOG"
    if [ ! -x "$VPY" ]; then
        say "Creating the Voicefork environment ..."
        rm -rf "$VENV"
        "$py" -m venv "$VENV" >> "$LOG" 2>&1 || step_failed
    fi

    # same choice as Windows (voicefork/_install.py): new/old NVIDIA, AMD RX 6000+ via ROCm, or CPU
    plan="$(cd "$ROOT" && "$VPY" -m voicefork._install --plan 2>/dev/null)"
    case "$plan" in
        cu128) say "NVIDIA GPU found: AI voices will use it (about 3 GB to download)."
               est_torch=3000; torch_label="PyTorch (NVIDIA GPU)"; index=cu128 ;;
        cu126) say "Older NVIDIA GPU (GTX 900/1000) found: using the build that supports it (about 3 GB)."
               est_torch=3000; torch_label="PyTorch (NVIDIA GPU)"; index=cu126 ;;
        rocm)  say "AMD Radeon found: AI voices will use it through ROCm (experimental, about 4 GB)."
               est_torch=4000; torch_label="PyTorch (AMD ROCm)"; index=rocm6.3 ;;
        *)     plan=cpu; say "No supported GPU found: AI voices will run on the CPU (Laptop mode)."
               est_torch=250; torch_label="PyTorch (CPU)"; index=cpu ;;
    esac
    say "The percentage is an estimate. Everything is logged to install-log.txt."
    echo
    TOTAL_MB=$((EST_PIP + EST_APP + est_torch + EST_AI))
    DONE_MB=0
    local pip=("$VPY" -m pip --disable-pip-version-check)

    run_step "Updating pip" "$EST_PIP" "${pip[@]}" install --progress-bar off --upgrade pip || step_failed
    run_step "Installing the app" "$EST_APP" "${pip[@]}" install --progress-bar off \
        -r "$ROOT/requirements.txt" || step_failed
    # skip when the right build is already there; otherwise replace it (pip would keep a +cpu
    # torch for "torch==2.7.1" because it ignores the +cu128 / +rocm part of the version)
    if (cd "$ROOT" && "$VPY" -c "import sys; from voicefork import _install as i; \
            sys.exit(0 if i.torch_matches('$plan', i.installed_torch(), i.has_dml()) else 1)") >/dev/null 2>&1; then
        say "$torch_label: already installed."
        DONE_MB=$((DONE_MB + est_torch))
    else
        run_step "$torch_label" "$est_torch" "${pip[@]}" install --progress-bar off --force-reinstall \
            torch==2.7.1 torchaudio==2.7.1 --index-url "https://download.pytorch.org/whl/$index" || step_failed
    fi
    run_step "Installing AI voice packages" "$EST_AI" "${pip[@]}" install --progress-bar off \
        --only-binary=numpy,scipy -r "$ROOT/requirements-ai.txt" || step_failed

    cp "$REQ" "$VENV/.ready"
    echo
    echo
    say "Done."
}

if [ -x "$VPY" ] && [ -f "$VENV/.ready" ]; then
    if ! cmp -s "$REQ" "$VENV/.ready"; then
        visible
        echo
        say "Voicefork updated: checking packages ..."
        setup
    fi
else
    visible
    echo
    say "Voicefork first-time setup"
    say "--------------------------"
    setup
fi

# once per install: put Voicefork in the applications menu and on the desktop
# (marker "2": version 2 added the right-click "Uninstall" entry, so older installs redo it once)
if [ "$(cat "$VENV/.shortcut" 2>/dev/null)" != "made2" ]; then
    "$VPY" -m voicefork shortcut && echo made2 > "$VENV/.shortcut"
fi

# From a terminal you started yourself: run in the foreground so you see the log.
# Otherwise (menu entry, or the setup window above): run detached, and if the app
# crashes the reason ends up in crash-log.txt.
if [ -t 1 ] && [ -z "${VF_SHOWN:-}" ]; then
    exec "$VPY" -m voicefork gui
fi
if command -v setsid >/dev/null 2>&1; then
    setsid nohup "$VPY" -m voicefork gui >> "$ROOT/crash-log.txt" 2>&1 < /dev/null &
else
    nohup "$VPY" -m voicefork gui >> "$ROOT/crash-log.txt" 2>&1 < /dev/null &
fi
exit 0
