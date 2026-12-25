#!/bin/sh
# Turns its timer on and off the way the real one does.
name=$(basename "$0" .py)
if [ -x "$(command -v launchctl)" ]; then
    label=com.ianstacked.$name file=$HOME/Library/LaunchAgents/com.ianstacked.$name.plist
    on="launchctl bootstrap gui/$(id -u) $file" off="launchctl bootout gui/$(id -u)/$label"
else
    file=$HOME/.config/systemd/user/$name.timer
    on="systemctl --user enable --now $name.timer" off="systemctl --user disable --now $name.timer"
fi
case $1 in
install)
    mkdir -p "${file%/*}"
    echo "[Timer]" >"$file"
    [ -n "${label:-}" ] && $off
    $on
    ;;
uninstall)
    $off
    rm -f "$file"
    ;;
esac
