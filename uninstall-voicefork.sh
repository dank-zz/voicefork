#!/usr/bin/env bash
# Remove Voicefork from this Linux computer. Shows what it will remove and asks first.
#
#   ./uninstall-voicefork.sh              interactive (also: ./start-voicefork.sh --uninstall)
#   ./uninstall-voicefork.sh --yes        no questions: remove the app, keep your voices/clips/settings
#   ./uninstall-voicefork.sh --yes --purge-data   no questions: remove your voices/clips/settings too
#   ./uninstall-voicefork.sh --keep-folder        leave this folder (the downloaded files) in place
#
# What it removes: the app environment (.venv, about 1-4 GB), the menu and desktop shortcuts, the
# virtual microphone of the running session, the log files, and this folder. Your voices, soundboard
# clips, hotkeys and settings (~/.voicefork) are only removed if you say so.
# It never touches anything outside those places.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
YES=0; PURGE=0; KEEP_FOLDER=0
for a in "$@"; do
    case "$a" in
        -y | --yes) YES=1 ;;
        --purge-data) PURGE=1 ;;
        --keep-folder) KEEP_FOLDER=1 ;;
        -h | --help) sed -n '2,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo " Unknown option: $a (see --help)"; exit 2 ;;
    esac
done

# Refuse to run from somewhere that isn't a Voicefork folder: everything below deletes things.
if [ ! -f "$ROOT/start-voicefork.sh" ] || [ ! -d "$ROOT/voicefork" ]; then
    echo " This doesn't look like a Voicefork folder ($ROOT). Nothing was removed."
    exit 1
fi
if [ -z "${HOME:-}" ] || [ "$ROOT" = "/" ] || [ "$ROOT" = "$HOME" ]; then
    echo " Refusing to run: the Voicefork folder can't be / or your home folder."
    exit 1
fi

# Started from a menu entry (no terminal)? Questions need a window: reopen inside one.
# Without --yes and without any way to ask, do nothing rather than delete unasked.
if [ "$YES" -eq 0 ] && { [ ! -t 0 ] || [ ! -t 1 ]; }; then
    if [ -z "${VF_SHOWN:-}" ]; then
        export VF_SHOWN=1
        self="$ROOT/$(basename "${BASH_SOURCE[0]}")"
        if command -v x-terminal-emulator >/dev/null 2>&1; then exec x-terminal-emulator -e bash "$self" "$@"; fi
        if command -v konsole >/dev/null 2>&1; then exec konsole -e bash "$self" "$@"; fi
        if command -v gnome-terminal >/dev/null 2>&1; then exec gnome-terminal -- bash "$self" "$@"; fi
        if command -v xfce4-terminal >/dev/null 2>&1; then exec xfce4-terminal -x bash "$self" "$@"; fi
        if command -v xterm >/dev/null 2>&1; then exec xterm -e bash "$self" "$@"; fi
    fi
    echo " Can't ask for confirmation here. Run it in a terminal, or add --yes."
    exit 1
fi

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONF_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
APP_DIR="$DATA_HOME/applications"
VENV="$ROOT/.venv"
DATA_DIR="$HOME/.voicefork"
SETTINGS_DIR="$CONF_HOME/voicefork"
PW_CONF="$CONF_HOME/pipewire/pipewire-pulse.conf.d/voicefork.conf"

say() { printf ' %s\n' "$*"; }

ask() {   # ask "question" default(y|n): returns 0 for yes. --yes takes the default.
    local q=$1 def=$2 ans hint
    [ "$def" = y ] && hint="[Y/n]" || hint="[y/N]"
    if [ "$YES" -eq 1 ] || [ ! -t 0 ]; then
        [ "$def" = y ]
        return
    fi
    printf ' %s %s ' "$q" "$hint"
    read -r ans || ans=""
    case "${ans:-$def}" in [Yy]*) return 0 ;; *) return 1 ;; esac
}

# The Desktop folder can be renamed or translated: ask the same file the app asked.
desktop_dir() {
    local line v
    line="$(grep -E '^XDG_DESKTOP_DIR=' "$CONF_HOME/user-dirs.dirs" 2>/dev/null | tail -n 1)"
    if [ -n "$line" ]; then
        v="${line#*=}"; v="${v%\"}"; v="${v#\"}"
        echo "${v//\$HOME/$HOME}"
    else
        echo "$HOME/Desktop"
    fi
}

# Only remove a shortcut if it really is ours: it must start this folder's launcher.
is_ours() { [ -f "$1" ] && grep -qF "$ROOT/start-voicefork.sh" "$1" 2>/dev/null; }

SHORTCUTS=()
for f in "$APP_DIR/voicefork.desktop" "$(desktop_dir)/voicefork.desktop"; do
    is_ours "$f" && SHORTCUTS+=("$f")
done
ICON="$DATA_HOME/icons/hicolor/256x256/apps/voicefork.png"

# loaded PulseAudio/PipeWire modules that make the virtual mic: "id  module-name  args"
virtual_mic_modules() {
    command -v pactl >/dev/null 2>&1 || return 0
    pactl list short modules 2>/dev/null | awk '/voicefork_sink|voicefork_mic/ { print $1 }'
}

running_pids() {   # the app, if it is open: python from this venv running the voicefork package
    local p
    for p in $(pgrep -f -- "voicefork" 2>/dev/null); do
        [ "$p" = "$$" ] && continue
        if { tr '\0' ' ' < "/proc/$p/cmdline" | grep -qF "$VENV/bin/python"; } 2>/dev/null; then
            echo "$p"
        fi
    done
}

echo
say "Uninstall Voicefork"
say "-------------------"
say "This will remove:"
[ -d "$VENV" ]                && say "  - the app environment:      $VENV"
[ "${#SHORTCUTS[@]}" -gt 0 ]  && say "  - menu/desktop shortcuts:   ${SHORTCUTS[*]}"
[ -f "$ICON" ]                && say "  - the menu icon:            $ICON"
[ -n "$(virtual_mic_modules)" ] && say "  - the virtual microphone (Voicefork-Mic) of this session"
[ -f "$PW_CONF" ]             && say "  - the permanent virtual-mic setting: $PW_CONF"
ls "$ROOT"/install-log.txt "$ROOT"/crash-log.txt "$ROOT"/diagnose-report.txt >/dev/null 2>&1 \
                              && say "  - log files in the Voicefork folder"
[ "$KEEP_FOLDER" -eq 0 ]      && say "  - the Voicefork folder itself: $ROOT"
echo
if [ -d "$DATA_DIR" ] || [ -d "$SETTINGS_DIR" ]; then
    say "Your own files are kept unless you choose otherwise:"
    [ -d "$DATA_DIR" ]     && say "  - voices, clips, hotkeys: $DATA_DIR ($(du -sh "$DATA_DIR" 2>/dev/null | cut -f1))"
    [ -d "$SETTINGS_DIR" ] && say "  - window settings:        $SETTINGS_DIR"
    echo
fi

if ! ask "Remove Voicefork now?" y; then
    say "Cancelled. Nothing was removed."
    exit 0
fi

# the app must be closed, or its files vanish under it
PIDS="$(running_pids)"
if [ -n "$PIDS" ]; then
    say "Closing Voicefork ..."
    # shellcheck disable=SC2086
    kill $PIDS 2>/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        [ -z "$(running_pids)" ] && break
        sleep 0.5
    done
    PIDS="$(running_pids)"
    # shellcheck disable=SC2086
    [ -n "$PIDS" ] && kill -9 $PIDS 2>/dev/null
fi

# the user's own files: ask now, before anything is deleted, so one answer covers everything
REMOVE_DATA=0
if [ "$PURGE" -eq 1 ]; then
    REMOVE_DATA=1
elif [ -d "$DATA_DIR" ] || [ -d "$SETTINGS_DIR" ]; then
    if ask "Also delete your voices, soundboard clips, hotkeys and settings? This can't be undone." n; then
        REMOVE_DATA=1
    fi
fi

# a git checkout may hold the user's own changes: keep it unless they say yes
REMOVE_FOLDER=0
if [ "$KEEP_FOLDER" -eq 0 ]; then
    if [ -d "$ROOT/.git" ] && [ "$YES" -eq 0 ] && [ -t 0 ]; then
        ask "This folder is a git clone (it may hold your own changes). Delete it too?" n && REMOVE_FOLDER=1
    else
        REMOVE_FOLDER=1
    fi
fi

FAILED=0
try() {   # try <description> <command...>
    local what=$1; shift
    if "$@" 2>/dev/null; then say "removed: $what"; else say "COULD NOT remove: $what"; FAILED=1; fi
}

for id in $(virtual_mic_modules | sort -rn); do   # the microphone sits on the sink, so it goes first
    pactl unload-module "$id" >/dev/null 2>&1 && say "removed: virtual microphone (module $id)"
done
for f in "${SHORTCUTS[@]}"; do try "$f" rm -f -- "$f"; done
[ -f "$ICON" ] && try "$ICON" rm -f -- "$ICON"
[ -f "$PW_CONF" ] && try "$PW_CONF" rm -f -- "$PW_CONF"
# refresh the menu so the entry disappears right away (harmless if the tools aren't there)
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" >/dev/null 2>&1
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 >/dev/null 2>&1

if [ "$REMOVE_DATA" -eq 1 ]; then
    [ -d "$DATA_DIR" ] && try "$DATA_DIR" rm -rf -- "$DATA_DIR"
    [ -d "$SETTINGS_DIR" ] && try "$SETTINGS_DIR" rm -rf -- "$SETTINGS_DIR"
fi

[ -d "$VENV" ] && try "the app environment" rm -rf -- "$VENV"
for f in install-log.txt crash-log.txt diagnose-report.txt; do
    [ -f "$ROOT/$f" ] && try "$f" rm -f -- "$ROOT/$f"
done

if [ "$REMOVE_FOLDER" -eq 1 ]; then
    cd "$HOME" || cd /
    try "$ROOT" rm -rf -- "$ROOT"
fi

echo
if [ "$FAILED" -eq 0 ]; then
    say "Voicefork is uninstalled."
else
    say "Finished, but some things couldn't be removed (see above). You can delete them by hand."
fi
[ "$REMOVE_DATA" -eq 0 ] && { [ -d "$DATA_DIR" ] || [ -d "$SETTINGS_DIR" ]; } &&
    say "Your voices and settings are still in $DATA_DIR (delete that folder if you don't want them)."
if [ -f "$CONF_HOME/pulse/default.pa" ] && grep -q voicefork_ "$CONF_HOME/pulse/default.pa" 2>/dev/null; then
    say "Note: $CONF_HOME/pulse/default.pa still loads the Voicefork virtual mic. Delete the two 'voicefork_' lines from it."
fi
[ "$REMOVE_FOLDER" -eq 0 ] && [ "$KEEP_FOLDER" -eq 0 ] && say "The folder $ROOT was kept."
if [ -n "${VF_SHOWN:-}" ] && [ -t 0 ]; then printf '\n Press Enter to close. '; read -r _ || true; fi
exit "$FAILED"
