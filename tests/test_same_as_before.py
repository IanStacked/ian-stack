"""Ian's config gives what the installer gave before there were add-ons, at a2d5275.

That is only true until Ian's config changes on purpose. Then this file has done its job: delete it.
"""

import io
import json
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from computer import REPO, Computer

BEFORE = "a2d5275b66f4a314dc7e166ad29c8fba2c3c9d8c"
REPO_THERE = "dev/github.com/IanStacked/ian-stack"
MOVED = {  # a path in this repo that moved, in two services
    ".config/systemd/user/ian-stack-hub.service": (f"{REPO_THERE}/add-ons/hub/hub.py", f"{REPO_THERE}/hub.py"),
    ".config/systemd/user/shared-memory-page.service": ("/ian-stack/pages\n", f"/{REPO_THERE}/pages\n"),
}


def comparable(everything, moved=False):
    """Settings as what they say, because their order means nothing, and what moved under its old path."""
    found = {}
    for place, what in everything.items():
        if place.startswith("ian-stack/pages/"):
            continue  # the context page's pages, which have their own test
        name, copy, _ = place.partition(".before-ian-stack-")
        if moved and place in MOVED:
            assert MOVED[place][0] in what[1]
            what = what[0], what[1].replace(*MOVED[place]), what[2]
        if name.endswith(("ian-stack.json", ".t3/userdata/settings.json")):
            what = what[0], json.loads(what[1]), what[2]
        found[name + copy] = what
    return found


class SameAsBefore(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.old = self.folder / "old"
        done = subprocess.run(["git", "-C", REPO, "archive", BEFORE], capture_output=True, check=True)
        tarfile.open(fileobj=io.BytesIO(done.stdout)).extractall(self.old, filter="data")

    def computer(self):
        """A computer with things of the person's own. Always at the same path, because the files name their home folder."""
        place = self.folder / "computer"
        if place.exists():
            place.rename(self.folder / "computer-before")
        computer = Computer(place)
        computer.put(".config/intake/telegram.toml", "made up")
        computer.put(".t3/userdata/settings.json", json.dumps({"theme": "dark", "providerInstances": {"codex": {"driver": "codex"}}}))
        computer.put(".local/share/factory/hooks/pre-push", "#!/bin/sh\n").chmod(0o755)  # the Factory makes it when it runs
        (computer.state / "crontab").write_text("0 1 * * * something-else\n")
        return computer

    def works(self, done):
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def upgraded(self):
        """A computer that the old installer set up, with the new version of the repo on it."""
        computer = self.computer()
        computer.bring(self.old)
        self.works(computer.install())
        before = computer.everything()
        computer.bring()
        return computer, before

    def test_on_a_new_computer(self):
        old = self.computer()
        old.bring(self.old)
        self.works(old.install())
        before, old_calls = old.everything(), old.calls()
        new = self.computer()
        new.bring()
        self.works(new.install())
        self.assertEqual(comparable(new.everything(), moved=True), comparable(before))
        self.assertIn("ian-stack-claude-2", new.setups())
        # The old one enabled the data page's service by its path, and now it is linked first and enabled by name.
        named = lambda call: " ".join(Path(word).name if word.endswith(".service") else word for word in call.split(" "))
        changes = lambda calls: {named(c) for c in calls if c.startswith(("systemctl", "uv", "gh repo", "crontab -")) and "is-active" not in c}
        self.assertEqual(changes(new.calls()), changes(old_calls))

    def test_on_a_computer_the_old_one_set_up(self):
        computer, before = self.upgraded()
        self.assertEqual(before[".config/intake/wakes/app-error"][0], "a link")
        self.assertEqual(computer.everything()[".config/intake/wakes/app-error"][0], "a link that leads nowhere")
        settings = computer.settings.read_bytes()
        self.works(computer.install())
        after = computer.everything()
        copies = {place.partition(".before-ian-stack-")[0] for place in set(after) - set(before) if ".before-ian-stack-" in place}
        self.assertEqual(copies, {*MOVED, ".config/t3-setups/ian-stack.json"})
        self.assertEqual(
            comparable({place: what for place, what in after.items() if place in before}, moved=True), comparable(before)
        )
        self.assertEqual(computer.settings.read_bytes(), settings)

    def test_the_context_page_shows_the_same_pages(self):
        computer, _ = self.upgraded()
        self.works(computer.install())
        shown = lambda folder: {page.name: page.read_text() for page in folder.glob("*.md")}
        self.assertEqual(len(shown(self.old / "pages")), 3)
        self.assertEqual(shown(computer.home / "ian-stack/pages"), shown(self.old / "pages"))

    def test_going_back_and_forward_again(self):
        computer, before = self.upgraded()
        self.works(computer.install())
        computer.bring(self.old)
        self.works(computer.install())
        self.assertEqual({place: what for place, what in computer.everything().items() if place in before}, before)
        computer.bring()
        self.works(computer.install())

    def test_what_the_old_one_put_there_can_be_turned_off(self):
        computer, _ = self.upgraded()
        self.works(computer.install())
        computer.config("ian")
        self.works(computer.install())
        self.assertEqual(computer.crontab(), "0 1 * * * something-else\n")
        self.assertEqual(computer.running(), [])


if __name__ == "__main__":
    unittest.main()
