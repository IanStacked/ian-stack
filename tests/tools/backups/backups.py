#!/bin/sh
# Turns its timer on and off the way the real one does.
name=$(basename "$0" .py)
units=$HOME/.config/systemd/user
case $1 in
install)
    mkdir -p "$units"
    echo "[Timer]" >"$units/$name.timer"
    systemctl --user enable --now "$name.timer"
    ;;
uninstall)
    systemctl --user disable --now "$name.timer"
    rm -f "${units:?}/${name:?}.timer"
    ;;
esac
