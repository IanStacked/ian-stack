#!/usr/bin/env python3
"""Gives a command one secret from Bitwarden, without showing it to whoever runs the command.

  keys                              the keys there are, and what the ones made here can do. Never the keys themselves
  keys run NAME -- COMMAND...       runs the command with that one key, and blanks the key out of what it prints
  keys make NAME PERMISSION... [--zone ID]...
                                    makes a Cloudflare key that can do only this, and saves it in Bitwarden
  keys drop NAME                    cancels a key made here, at Cloudflare and in Bitwarden
  keys setup [FILE]                 saves the access token to Bitwarden, from a file or from standard input

A key made here reaches the command as CLOUDFLARE_API_TOKEN, with CLOUDFLARE_ACCOUNT_ID. Any other secret in the Bitwarden
project reaches it under its own name, such as OPENAI_API_KEY.

To publish a Worker on its own domain: keys make cloudflare-workers "Workers Scripts Write" "Workers Routes Write" --zone ID
"""

import argparse
import difflib
import getpass
import json
import os
import re
import signal
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

ACCESS = Path.home() / ".config/keys/access-token"  # opens the Bitwarden project
MAKER = "CLOUDFLARE_TOKEN_MAKER"  # in Bitwarden: the key that makes keys. No command ever gets it
ACCOUNT = "CLOUDFLARE_ACCOUNT_ID"
API = "https://api.cloudflare.com/client/v4"
ON_ACCOUNT, ON_ZONE = "com.cloudflare.api.account", "com.cloudflare.api.account.zone"
MADE = re.compile(r"Cloudflare token (\w+): ")  # how the note of a key made here starts


def stop(words, *secrets):
    for secret in filter(None, secrets):
        words = words.replace(secret, "[blanked out]")
    sys.exit(f"keys: {words}")


# Bitwarden


def bws(*args, token=None, secret=None):
    """What Bitwarden's own command answers. `secret` is one that is in the arguments, so an error never repeats it."""
    if not token:
        try:
            token = ACCESS.read_text()
        except FileNotFoundError:
            stop("not set up yet. The README of tools/keys in Ian Stack says how, and only the person can do it.")
    try:
        done = subprocess.run(["bws", "--output", "json", "--color", "no", *args], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, env={**os.environ, "BWS_ACCESS_TOKEN": token})  # fmt: skip
    except FileNotFoundError:
        stop("Bitwarden's command bws isn't installed: https://bitwarden.com/help/secrets-manager-cli/")
    if done.returncode:
        stop(f"Bitwarden refused `bws {' '.join(args[:2])}`: {done.stderr.partition('Location:')[0].strip()}", token, secret)
    return json.loads(done.stdout) if args[1] == "list" else None


def everything():
    return {row["key"]: row for row in bws("secret", "list")}


def value(rows, name):
    if not (found := rows.get(name, {}).get("value", "").strip()):
        stop(f"{name} isn't in the Bitwarden project, or is empty. Only the person can put it there.")
    return found


# Cloudflare


def cloudflare(maker, method, path, body=None):
    """The answer, and what went wrong if it did. Both None: no answer came, so nobody knows whether it was done."""
    request = urllib.request.Request(API + path, json.dumps(body).encode() if body else None, method=method,
                                     headers={"Authorization": f"Bearer {maker}", "Content-Type": "application/json"})  # fmt: skip
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.load(answer)["result"], None
    except urllib.error.HTTPError as error:
        return None, f"{error.code} {error.read(2000).decode(errors='replace')}"
    except (OSError, ValueError, KeyError):
        return None, None


def cancel(maker, number):
    """Whether the key is gone from Cloudflare. One that was gone already is fine too."""
    done, error = cloudflare(maker, "DELETE", f"/user/tokens/{number}")
    return bool(done) or bool(error and error.startswith("404 "))


def pick(wanted, groups, zones):
    """The id of a permission and whether it is for an account or a zone."""
    name = re.sub(" edit$", " write", wanted.strip().lower())  # the dashboard says Edit where the API says Write
    found = [group for group in groups if group["name"].lower() == name]
    if not found:
        close = difflib.get_close_matches(wanted, [group["name"] for group in groups], n=5, cutoff=0.4)
        stop(f"Cloudflare has no permission '{wanted}'. Close ones: {', '.join(close) or 'none'}")
    if "api tokens" in name:
        stop(f"'{wanted}' is about keys themselves, and a key made here never gets that.")
    for scope in (ON_ZONE, ON_ACCOUNT) if zones else (ON_ACCOUNT, ON_ZONE):
        for group in found:
            if scope in group["scopes"]:
                if scope == ON_ZONE and not zones:
                    stop(f"'{wanted}' is for a zone, which is a domain at Cloudflare. Say which one with --zone and its id.")
                return group["id"], scope
    stop(f"'{wanted}' isn't for an account or a zone, the two kinds that a key made here can have.")


# The commands


def show():
    print(__doc__.partition("\n\n")[2])
    print("The keys there are:")
    for name, row in sorted(everything().items()):
        if name not in (MAKER, ACCOUNT):
            note = row.get("note") or ""
            print(f"  {name}  {note if MADE.match(note) else 'put in Bitwarden by the person'}")


def make(name, permissions, zones):
    if not re.fullmatch("[a-z0-9][a-z0-9-]*", name):
        stop("a name has only small letters, digits and hyphens, such as cloudflare-workers.")
    if bad := [zone for zone in zones if not re.fullmatch("[0-9a-f]{32}", zone)]:
        stop(f"{bad[0]} isn't the id of a zone. Those have 32 characters, and are on the domain's overview page at Cloudflare.")
    rows = everything()
    if name in rows:
        stop(f"there is a key {name} already: {rows[name].get('note')}")
    maker, account = value(rows, MAKER), value(rows, ACCOUNT)
    groups, error = cloudflare(maker, "GET", "/user/tokens/permission_groups")
    if groups is None:
        stop(f"Cloudflare didn't list its permissions: {error or 'no answer'}", maker)
    picked = [pick(permission, groups, zones) for permission in permissions]
    if zones and ON_ZONE not in {scope for _, scope in picked}:
        stop("none of these permissions is for a zone, so --zone wouldn't limit anything.")
    on = {ON_ACCOUNT: {f"{ON_ACCOUNT}.{account}": "*"}, ON_ZONE: {f"{ON_ZONE}.{zone}": "*" for zone in zones}}
    policies = [{"effect": "allow", "resources": on[scope], "permission_groups": [{"id": number} for number, its in picked if its == scope]}
                for scope in on if scope in {its for _, its in picked}]  # fmt: skip
    label = f"keys: {name}"
    made, error = cloudflare(maker, "POST", "/user/tokens", {"name": label, "policies": policies})
    if not made:
        stop(f"Cloudflare didn't make the key: {error}" if error else
             f"no answer from Cloudflare. If its dashboard now lists a token '{label}', delete it there, and then try again.", maker)  # fmt: skip
    note = f"Cloudflare token {made['id']}: {', '.join(permissions)}" + (f", zone {' '.join(zones)}" if zones else "")
    try:
        bws("secret", "create", "--note", note, "--", name, made["value"], rows[MAKER]["projectId"], secret=made["value"])
    except SystemExit as error:
        gone = cancel(maker, made["id"])
        stop(f"{str(error).removeprefix('keys: ')}\nSo the new key wasn't saved, and " + ("was cancelled again." if gone else
             f"couldn't be cancelled either. Delete the token '{label}' in Cloudflare's dashboard."))  # fmt: skip
    print(f"Made {name}. {note}\nUse it with: keys run {name} -- COMMAND")


def drop(name):
    rows = everything()
    made = MADE.match(rows.get(name, {}).get("note") or "")
    if not made:
        stop(f"{name} isn't a key that was made here, so it can't be dropped here.")
    if not cancel(value(rows, MAKER), made[1]):
        stop(f"Cloudflare didn't cancel {name}, so it still works. Nothing changed.")
    bws("secret", "delete", rows[name]["id"])
    print(f"Dropped {name}. It no longer works.")


def setup(file):
    if file:
        token = Path(file).read_text()
    else:
        token = getpass.getpass("Access token: ") if sys.stdin.isatty() else sys.stdin.read()
    if not (token := token.strip()):
        stop("there is no access token in that.")
    projects = bws("project", "list", token=token)
    if len(projects) != 1:
        stop(f"this access token opens {len(projects)} Bitwarden projects. It has to open exactly one, made for keys and nothing else.")
    os.umask(0o077)
    ACCESS.parent.mkdir(parents=True, exist_ok=True)
    ACCESS.write_text(token)
    print(f"Saved. It opens the Bitwarden project {projects[0]['name']}.")
    for name in {MAKER, ACCOUNT} - everything().keys():
        print(f"{name} isn't in that project yet, and `keys make` needs it.")


def run(name, command):
    rows = everything()
    if name == MAKER:
        stop("no command gets the key that makes keys. `keys make` uses it for you.")
    if name not in rows:
        stop(f"there is no key {name}. `keys` lists the ones there are, and says how to make one.")
    key = value(rows, name)
    if MADE.match(rows[name].get("note") or ""):
        env = {"CLOUDFLARE_API_TOKEN": key, ACCOUNT: value(rows, ACCOUNT)}
    elif re.fullmatch(r"[A-Za-z_]\w*", name, re.ASCII):
        env = {name: key}
    else:
        stop(f"a command gets a secret under its own name, and {name} can't be one. Only the person can rename it in Bitwarden.")
    try:
        child = subprocess.Popen(command, env={**os.environ, **env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
    except OSError as error:
        print(f"keys: {command[0]}: {error.strerror}", file=sys.stderr)
        return 127 if isinstance(error, FileNotFoundError) else 126
    signal.signal(signal.SIGINT, lambda *_: None)  # Ctrl-C reaches the command by itself, and that decides
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda number, _: child.send_signal(number))
    mark = f"[{name}, blanked out]".encode()
    printing = [threading.Thread(target=blank, args=(*pipes, key.encode(), mark)) for pipes in ((child.stdout, 1), (child.stderr, 2))]
    for thread in printing:
        thread.start()
    code = child.wait()
    for thread in printing:
        thread.join()
    return code if code >= 0 else 128 - code


def blank(source, to, key, mark):
    """Pass on what a command prints as it comes, without the key. What could be the start of one waits for what follows."""
    waits = b""
    with source:  # closes it, so the command hears when nobody reads on
        try:
            while more := source.read(65536):
                text = (waits + more).replace(key, mark)
                start = next((n for n in range(min(len(key) - 1, len(text)), 0, -1) if text.endswith(key[:n])), 0)
                waits = text[len(text) - start :]
                write(to, text[: len(text) - start])
            write(to, waits)
        except BrokenPipeError:
            pass


def write(to, text):
    while text:
        text = text[os.write(to, text) :]


def main():
    args = sys.argv[1:]
    if args[:1] == ["run"]:
        if len(args) < 4 or args[2] != "--":
            stop("it goes like this: keys run NAME -- COMMAND...")
        sys.exit(run(args[1], args[3:]))
    parser = argparse.ArgumentParser(prog="keys", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, usage=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="does", metavar="", prog="keys")
    making = commands.add_parser("make")
    making.add_argument("name")
    making.add_argument("permissions", nargs="+", metavar="permission")
    making.add_argument("--zone", action="append", default=[], dest="zones", metavar="ID")
    commands.add_parser("drop").add_argument("name")
    commands.add_parser("setup").add_argument("file", nargs="?")
    said = vars(parser.parse_args(args))
    {None: show, "make": make, "drop": drop, "setup": setup}[said.pop("does")](**said)


if __name__ == "__main__":
    main()
