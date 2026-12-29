"""A made-up computer for the tests: its own home folder, and stand-ins for every program that could reach the real one."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
STAND_INS = ("bws", "crontab", "uv", "gh", "git", "rsync", "t3")  # no claude or codex: nobody has to have both
REAL = ("cat", "sh", "bash", "env", "basename", "mkdir", "rm", "test", "cp", "mv", "chmod", "id", "uname", "dirname", "ln", "du")  # nothing else is on the PATH


class Computer:
    def __init__(self, folder, platform="linux"):
        self.home, self.state, self.programs = folder / "home", folder / "state", folder / "programs"
        self.repo = self.home / "code/ian-stack"
        self.record = self.home / "ian-stack/installed.json"
        self.settings = self.home / ".t3/userdata/settings.json"
        for new in (self.home, self.state / "active", self.programs):
            new.mkdir(parents=True)
        (self.state / "calls").touch()
        for name in (*STAND_INS, "launchctl" if platform == "darwin" else "systemctl"):
            (self.programs / name).symlink_to(HERE / "stand-in")
        for name in REAL:
            (self.programs / name).symlink_to(shutil.which(name))
        (self.programs / "python3").symlink_to(sys.executable)
        self.env = {"HOME": str(self.home), "PATH": str(self.programs), "STATE": str(self.state), "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONPATH": str(HERE / "platform"), "PLATFORM": platform}  # fmt: skip

    def bring(self, tree=REPO):
        """Put this version of the repo on the computer, in place of what is there."""
        shutil.rmtree(self.repo, ignore_errors=True)
        shutil.copytree(tree, self.repo, ignore=shutil.ignore_patterns(".git", ".venv", "tests", "__pycache__"))

    def config(self, name, *add_ons):
        file = self.repo / "configs" / name / "add-ons.txt"
        file.parent.mkdir(exist_ok=True)
        file.write_text("".join(f"{add_on}\n" for add_on in add_ons))

    def add_on(self, name, says):
        folder = self.repo / "add-ons" / name
        folder.mkdir()
        (folder / "add-on.toml").write_text(says)
        return folder

    def install(self, *args):
        return subprocess.run([self.repo / "install", *args], env=self.env, cwd=self.home, capture_output=True, text=True)

    def put(self, place, text):
        file = self.home / place
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        return file

    def github(self):
        """Give it the real git, with a folder in place of GitHub. Returns what makes a commit there, and the repo if it's new."""
        (self.programs / "git").unlink()
        (self.programs / "git").symlink_to(shutil.which("git"))
        there = self.state / "github"
        who = {f"GIT_{role}_{what}": "made@up" for role in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
        self.env |= who | {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{there}/.insteadOf", "GIT_CONFIG_VALUE_0": "https://github.com/IanStacked/"}

        def commit(repo, files=None, tree=None):
            folder = there / f"{repo}.git"
            if tree:
                shutil.copytree(tree, folder)
            for place, text in (files or {}).items():
                (folder / place).parent.mkdir(parents=True, exist_ok=True)
                (folder / place).write_text(text)
            for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "one"]):
                subprocess.run(["git", "-C", folder, *args], env=self.env, check=True)

        return commit

    def text(self, place):
        return (self.home / place).read_text()

    def crontab(self):
        file = self.state / "crontab"
        return file.read_text() if file.exists() else ""

    def running(self):
        return sorted(unit.name for unit in (self.state / "active").iterdir())

    def calls(self):
        return (self.state / "calls").read_text().splitlines()

    def setups(self):
        return json.loads(self.settings.read_text())["providerInstances"] if self.settings.exists() else {}

    def everything(self):
        """{place: what is there}, without the repos and install's record. A link counts as what it leads to."""
        found = {"crontab": self.crontab(), "running": self.running()}
        for folder, folders, files in os.walk(self.home):
            if Path(folder) == self.home / "code":
                folders.clear()
            for name in (*files, *(f for f in folders if (Path(folder) / f).is_symlink())):
                path = Path(folder) / name
                if path != self.record:
                    found[str(path.relative_to(self.home))] = self.what(path)
        return found

    def what(self, path):
        if not path.exists():
            return "a link that leads nowhere", os.readlink(path)
        if path.is_dir():
            return "a link to a folder", str(path.resolve())
        return "a link" if path.is_symlink() else "a file", path.read_text(), os.access(path, os.X_OK)
