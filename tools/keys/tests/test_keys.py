"""Runs the real command. Only Bitwarden's command and Cloudflare are made up."""

import json
import os
import signal
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parent.parent
START = "import sys; sys.path.insert(0, sys.argv.pop(1)); import keys; keys.API = sys.argv.pop(1); keys.main()"
ACCESS, MAKER, MADE = "0.made-up.access:token==", "made-up-maker-key", "-made-up-new-key"  # one can start with a hyphen
ACCOUNT, ZONE = "a" * 32, "b" * 32
BWS = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
home = Path(os.environ["HOME"])
args = [arg for arg in sys.argv[1:] if arg not in ("--output", "json", "--color", "no")]
if os.environ.get("BWS_ACCESS_TOKEN") != {ACCESS!r} or (home / "read-only").exists() and args[1] != "list":
    sys.exit("Error: refused " + " ".join([*args, os.environ["BWS_ACCESS_TOKEN"]]))
kept = json.loads((home / "kept").read_text())
if args[:2] == ["secret", "create"]:
    assert args[2] == "--note" and args[4] == "--"
    kept["secret"].append(dict(id="s-" + args[5], key=args[5], value=args[6], note=args[3], projectId=args[7]))
elif args[:2] == ["secret", "delete"]:
    kept["secret"] = [row for row in kept["secret"] if row["id"] != args[2]]
else:
    print(json.dumps(kept[args[0]]))
(home / "kept").write_text(json.dumps(kept))
"""
GROUPS = [
    {"id": "scripts", "name": "Workers Scripts Write", "scopes": ["com.cloudflare.api.account"]},
    {"id": "routes", "name": "Workers Routes Write", "scopes": ["com.cloudflare.api.account.zone"]},
    {"id": "tokens", "name": "Account API Tokens Write", "scopes": ["com.cloudflare.api.account"]},
    {"id": "user", "name": "Memberships Write", "scopes": ["com.cloudflare.api.user"]},
]


class Computer:
    def __init__(self, folder, cloudflare):
        self.home, self.cloudflare = folder, cloudflare
        (folder / "bin").mkdir()
        (folder / "bin/bws").write_text(BWS)
        (folder / "bin/bws").chmod(0o755)
        self.keep({"CLOUDFLARE_TOKEN_MAKER": MAKER, "CLOUDFLARE_ACCOUNT_ID": ACCOUNT, "OTHER_KEY": "made-up-other-key"})
        self.command = [sys.executable, "-c", START, str(TOOL), f"http://127.0.0.1:{cloudflare.server_port}"]
        self.env = {"HOME": str(folder), "PATH": f"{folder}/bin:{os.environ['PATH']}"}

    def keep(self, secrets, projects=1):
        rows = [{"id": f"s-{key}", "key": key, "value": value, "note": "", "projectId": "p"} for key, value in secrets.items()]
        (self.home / "kept").write_text(json.dumps({"secret": rows, "project": [{"id": "p", "name": "agents"}] * projects}))

    def kept(self):
        return {row["key"]: row for row in json.loads((self.home / "kept").read_text())["secret"]}

    def keys(self, *args, **options):
        done = subprocess.run([*self.command, *args], env=self.env, capture_output=True, text=True, timeout=30, **options)
        for secret in (ACCESS, MAKER, MADE, "made-up-other-key"):
            assert secret not in done.stdout + done.stderr
        return done


class Cloudflare(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "null")
        assert self.headers["Authorization"] == f"Bearer {MAKER}"
        self.server.asked.append((self.command, self.path, body))
        code, result = self.server.answers.get(self.command, (200, {"id": "t1", "value": MADE}))
        if self.command == "GET":
            result = GROUPS
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps({"result": result, "errors": [{"message": f"refused {MAKER}"}] if code != 200 else []}).encode())

    do_POST = do_DELETE = do_GET

    def log_message(self, *_):
        pass


@pytest.fixture
def computer(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Cloudflare)
    server.asked, server.answers = [], {}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    computer = Computer(tmp_path, server)
    assert computer.keys("setup", input=ACCESS + "\n").returncode == 0
    yield computer
    server.shutdown()
    server.server_close()


PUBLISH = ("Workers Scripts Edit", "Workers Routes Write", "--zone", ZONE)


def test_a_key_is_made_for_one_job_and_used_by_one_command(computer):
    assert computer.keys("make", "my-site", *PUBLISH).returncode == 0
    method, path, asked = computer.cloudflare.asked[-1]
    assert (method, path, asked["name"]) == ("POST", "/user/tokens", "keys: my-site")
    assert asked["policies"] == [
        {"effect": "allow", "resources": {f"com.cloudflare.api.account.{ACCOUNT}": "*"}, "permission_groups": [{"id": "scripts"}]},
        {"effect": "allow", "resources": {f"com.cloudflare.api.account.zone.{ZONE}": "*"}, "permission_groups": [{"id": "routes"}]},
    ]
    done = computer.keys("run", "my-site", "--", "sh", "-c", f"env > {computer.home}/env; env; env >&2; exit 3")
    assert done.returncode == 3
    got = dict(line.split("=", 1) for line in (computer.home / "env").read_text().splitlines() if "=" in line)
    assert (got["CLOUDFLARE_API_TOKEN"], got["CLOUDFLARE_ACCOUNT_ID"]) == (MADE, ACCOUNT)
    assert not {"BWS_ACCESS_TOKEN", "CLOUDFLARE_TOKEN_MAKER", "OTHER_KEY"} & got.keys()
    for printed in (done.stdout, done.stderr):
        assert "CLOUDFLARE_API_TOKEN=[my-site, blanked out]" in printed.splitlines()
    listed = computer.keys().stdout
    assert "my-site  Cloudflare token t1: Workers Scripts Edit, Workers Routes Write, zone " + ZONE in listed and "OTHER_KEY" in listed


def test_a_secret_of_another_kind_keeps_its_own_name(computer):
    done = computer.keys("run", "OTHER_KEY", "--", "sh", "-c", "env; [ $OTHER_KEY = made-up-other-key ]")
    assert done.returncode == 0, done.stderr
    assert "CLOUDFLARE_" not in done.stdout  # only the one it asked for


def test_a_key_printed_in_pieces_is_blanked_out_and_the_rest_comes_right_away(computer):
    script = "import sys, time\nfor piece in ('one made-up-', 'other-', 'key two made-', 'up'):\n  print(end=piece, flush=True); time.sleep(0.2)"
    assert computer.keys("run", "OTHER_KEY", "--", sys.executable, "-c", script).stdout == "one [OTHER_KEY, blanked out] two made-up"
    run = subprocess.Popen([*computer.command, "run", "OTHER_KEY", "--", "sh", "-c", "echo $$; exec sleep 60"], env=computer.env, stdout=subprocess.PIPE)
    with run.stdout:
        command = int(run.stdout.readline())  # it still runs
    run.send_signal(signal.SIGTERM)
    assert run.wait(10) == 128 + signal.SIGTERM
    with pytest.raises(ProcessLookupError):  # whoever stops keys stops the command too
        os.kill(command, 0)


def test_no_command_gets_the_key_that_makes_keys_or_one_that_can(computer):
    assert computer.keys("run", "CLOUDFLARE_TOKEN_MAKER", "--", "touch", computer.home / "ran").returncode
    for permission in ("Account API Tokens Write", "account api tokens edit", "Memberships Write", "Workers Routes Write", "Workers"):
        assert computer.keys("make", "my-site", "Workers Scripts Write", permission).returncode, permission  # the fourth has no zone
    assert not (computer.home / "ran").exists() and "my-site" not in computer.kept()
    assert {method for method, *_ in computer.cloudflare.asked} == {"GET"}


def test_a_key_that_bitwarden_did_not_save_is_cancelled(computer):
    (computer.home / "read-only").touch()
    done = computer.keys("make", "my-site", *PUBLISH)
    assert done.returncode and "was cancelled again" in done.stderr
    assert computer.cloudflare.asked[-1][:2] == ("DELETE", "/user/tokens/t1")
    computer.cloudflare.answers["DELETE"] = (500, None)
    assert "Delete the token 'keys: my-site' in Cloudflare's dashboard" in computer.keys("make", "my-site", *PUBLISH).stderr


def test_what_cloudflare_refuses_is_said_and_saves_nothing(computer):
    computer.cloudflare.answers["POST"] = (403, None)
    done = computer.keys("make", "my-site", *PUBLISH)
    assert done.returncode and "403" in done.stderr and "my-site" not in computer.kept()


def test_drop_cancels_only_keys_made_here_and_keeps_one_that_still_works(computer):
    computer.keys("make", "my-site", *PUBLISH)
    assert "there is a key my-site already" in computer.keys("make", "my-site", *PUBLISH).stderr
    computer.cloudflare.answers["DELETE"] = (500, None)
    assert computer.keys("drop", "my-site").returncode and "my-site" in computer.kept()
    computer.cloudflare.answers["DELETE"] = (404, None)  # cancelled in the dashboard already
    assert computer.keys("drop", "my-site").returncode == 0 and "my-site" not in computer.kept()
    assert computer.keys("drop", "OTHER_KEY").returncode and "OTHER_KEY" in computer.kept()


def test_setup_keeps_the_access_token_private_and_takes_only_one_that_opens_one_project(computer):
    saved = computer.home / ".config/keys/access-token"
    assert saved.read_text() == ACCESS and saved.stat().st_mode & 0o777 == 0o600
    saved.unlink()
    assert "not set up yet" in computer.keys("run", "OTHER_KEY", "--", "true").stderr
    computer.keep({}, projects=2)
    (computer.home / "file").write_text(ACCESS)
    assert "opens 2 Bitwarden projects" in computer.keys("setup", "file", cwd=computer.home).stderr and not saved.exists()
    computer.keep({})
    assert "CLOUDFLARE_TOKEN_MAKER isn't in that project yet" in computer.keys("setup", "file", cwd=computer.home).stdout
    assert computer.keys("setup", input="wrong").returncode and saved.read_text() == ACCESS
