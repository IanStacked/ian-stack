#!/bin/sh
# Sets up Ian Stack on a computer that doesn't have it yet. Running it again is safe.
#
#   curl -fsSL https://raw.githubusercontent.com/IanStacked/ian-stack/main/bootstrap.sh | sh
#   curl -fsSL https://raw.githubusercontent.com/IanStacked/ian-stack/main/bootstrap.sh | sh -s -- OWNER/CONFIG
#
# The second one is for a config of your own: a repo on GitHub, the URL of a repo elsewhere, or a folder. Without one it
# makes ~/my-config, a copy of the starter list. Ian Stack goes in ~/code/ian-stack, or in $IAN_STACK_DIR if you set it.
#
# It installs T3 Code and uv if they are missing, with their own installers, and changes nothing else by itself:
# ./install does the rest. It never uses sudo.
set -eu

stop() {
  printf '\n%s\n' "$1" >&2
  exit 1
}

have() { command -v "$1" >/dev/null 2>&1; }

get() { # a program and its installer, which puts it in ~/.local/bin
  have "$1" && return
  echo "Installing $1 with $2"
  curl -fsSL "$2" | sh
  have "$1" || stop "$1 couldn't be installed. Install it yourself, then run this again."
}

main() {
  config="${1:-}"
  code="${IAN_STACK_DIR:-$HOME/code/ian-stack}"
  record="$HOME/ian-stack/installed.json"
  export PATH="$HOME/.local/bin:$PATH"

  if [ -f "$record" ] && [ ! -d "$code" ]; then
    stop "Ian Stack is already on this computer, in another folder than $code. Run ./install --update in that folder."
  fi

  missing=""
  for program in git curl python3 rsync; do have "$program" || missing="$missing $program"; done
  fetched=""
  case "$config" in
    "" | *://* | git@*) ;;
    *) if [ ! -d "$config" ]; then fetched="github"; have gh || missing="$missing gh"; fi ;;
  esac
  [ -z "$missing" ] || stop "Install these first, with apt, brew or what your computer uses, then run this again:$missing"
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' ||
    stop "Python 3.12 or newer is needed, and python3 is $(python3 --version). Install a newer one, then run this again."
  if [ -n "$fetched" ] && ! gh auth status >/dev/null 2>&1; then
    stop "Sign in to GitHub first, to fetch $config: gh auth login. Then run this again."
  fi

  get t3 https://t3.codes/install.sh
  get uv https://astral.sh/uv/install.sh

  [ -d "$code" ] || git clone https://github.com/IanStacked/ian-stack.git "$code"
  if [ -z "$config" ] && [ ! -f "$record" ]; then
    config="$HOME/my-config"
    if [ ! -d "$config" ]; then
      mkdir "$config"
      cp "$code/configs/starter/add-ons.txt" "$config/"
    fi
  elif [ -n "$config" ] && [ ! -d "$config" ]; then
    from="$config"
    config="$(dirname "$code")/$(basename "$from" .git)"
    if [ -d "$config" ]; then :
    elif [ -n "$fetched" ]; then gh repo clone "$from" "$config"
    else git clone "$from" "$config"
    fi
  fi

  # With --update, so that running this again also gets the newest. The checks can't all be ok before the steps below.
  status=0
  "$code/install" ${config:+"$config"} --update || status=$?
  [ "$status" -eq 0 ] || [ -f "$record" ] || exit "$status"

  cat <<END

What only you can do:

  1. Install GitHub's command line, and sign in:   gh auth login
  2. Install Claude Code or Codex, and sign in:    claude, codex
  3. Keep T3 Code running:                         t3 service install
     or, to also use it from your other devices:   t3 up
END
  if [ "$(uname -s)" = Linux ]; then echo "     and when you are signed out:                  loginctl enable-linger"; fi
  cat <<END
  4. Choose the models for the Factory and Intake. ADD-ONS.md says how, and what else you can set.
  5. See whether everything works:                 $code/install --check

Your own Claude setup, such as your CLAUDE.md, skills and permission rules, is active in IS chats too, unless clean-slate
is on your list. If a chat acts oddly, ask it to compare your CLAUDE.md with the pages from Ian Stack, and to show you
where they disagree.

Open a new terminal first, so it finds t3 and uv. What is yours is in ${config:-your config}.
END
  exit "$status"
}

main "$@"
