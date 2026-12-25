"""Runs install on a made-up computer. python3 -m unittest discover tests"""

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from computer import REPO, Computer

IAN = [line for line in (REPO / "configs/ian/add-ons.txt").read_text().splitlines() if line and line[0] != "#"]
STAYS = (  # what belongs to the person, or to a tool, once it is there
    ".config/backups/list.toml",
    ".local/share/factory/settings.json",
)


class InstallTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.computer = self.new()

    def new(self, folder=None):
        """Always at the same path in the folder, because the files name their home folder."""
        folder = folder or self.folder
        place = folder / "computer"
        if place.exists():
            place.rename(folder / f"computer-{len(list(folder.iterdir()))}")
        computer = Computer(place)
        computer.bring()
        computer.put(".config/intake/telegram.toml", "made up")
        computer.put(".local/share/factory/hooks/pre-push", "#!/bin/sh\n").chmod(0o755)  # the Factory makes it when it runs
        return computer

    def works(self, done):
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def changing(self):
        """The commands so far that change something."""
        return [c for c in self.computer.calls() if not c.startswith(("gh auth", "crontab -l")) and " is-active " not in c]

    # Starting from nothing

    def test_an_empty_config_adds_nothing_to_a_chat(self):
        self.computer.config("empty")
        self.works(self.computer.install("empty"))
        home = self.computer.home
        self.assertEqual(self.computer.text(".config/t3-setups/ian-stack.md"), "")
        # A Naked setup has these two as well: they keep out what Claude would add by itself.
        self.assertEqual(
            json.loads(self.computer.text(".config/t3-setups/ian-stack.json")),
            {"claudeMdExcludes": [f"{home}/.claude/**"], "autoMemoryEnabled": False},
        )
        self.assertNotIn("hooks", self.computer.text(".config/t3-setups/ian-stack-codex"))
        self.assertEqual(list(home.glob(".t3/userdata/providers/**/*")), [])  # nothing for Gemini
        self.assertEqual(list(self.computer.setups()), ["ian-stack-claude-1", "ian-stack-chatgpt", "ian-stack-gemini"])
        self.assertFalse([setup for setup in self.computer.setups().values() if "environment" in setup])
        self.assertEqual([self.computer.crontab(), self.computer.running(), self.changing()], ["", [], []])

    def test_taking_everything_off_is_like_never_having_had_it(self):
        self.computer.config("empty")
        self.works(self.computer.install("empty"))
        never = comparable(self.computer.everything())
        self.computer = self.new()
        self.works(self.computer.install("ian"))
        self.computer.config("empty")
        self.works(self.computer.install("empty"))
        self.assertEqual({p: w for p, w in comparable(self.computer.everything()).items() if p not in STAYS}, never)
        self.assertEqual(self.computer.setups().keys(), {"ian-stack-claude-1", "ian-stack-chatgpt", "ian-stack-gemini"})

    # What chats and agents get

    def test_who_reads_which_page(self):
        self.works(self.computer.install("ian"))
        page = lambda add_on: (REPO / "add-ons" / add_on / "page.md").read_text()
        ians = [page("how-ian-works"), page("patterns-agents-fall-into"), page("what-reaches-ian")]
        factory = self.computer.text("dev/github.com/IanStacked/factory/factory/page.md")
        self.assertEqual(self.computer.text(".config/t3-setups/ian-stack.md"), "\n".join([*ians, factory]))
        self.assertEqual([p.read_text() for p in self.computer.home.glob(".t3/userdata/providers/**/AGENTS.md")], ["\n".join([*ians, factory])])
        read = lambda folder: [file.read_text() for file in sorted((self.computer.home / folder).glob("*.md"))]
        self.assertEqual(read(".local/share/factory/pages"), ians[:2])  # the Factory's agents
        self.assertEqual(read("ian-stack/pages"), ians)  # the context page

    def test_the_context_layer_keeps_the_naked_setups_out(self):
        self.computer.config("mine", "context-layer")
        self.works(self.computer.install("mine"))
        left_out = self.computer.text(".config/shared-memory/leave-out").splitlines()
        self.assertLessEqual({"t3:claudeAgent", "t3:naked-claude-2", "t3:codex", "t3:antigravity"}, set(left_out))

    def test_a_command_runs_with_each_message_in_all_three(self):
        self.computer.add_on("hello", 'message = "say hello"')
        self.computer.config("mine", "hello")
        self.works(self.computer.install("mine"))
        hook = {"type": "command", "command": "say hello", "timeout": 15}
        claude = json.loads(self.computer.text(".config/t3-setups/ian-stack.json"))
        self.assertEqual(claude["hooks"], {"UserPromptSubmit": [{"hooks": [hook]}]})
        [gemini] = self.computer.home.glob(".t3/userdata/providers/**/hooks.json")
        self.assertEqual(json.loads(gemini.read_text()), {"check-in": {"PreInvocation": [hook]}})
        codex = self.computer.text(".config/t3-setups/ian-stack-codex")
        self.assertIn("""-c 'hooks.UserPromptSubmit=[{hooks=[{type="command",command="say hello",timeout=15}]}]'""", codex)
        # Codex's own fingerprint of this hook. With another one, it doesn't run it.
        self.assertIn('trusted_hash="sha256:fc45de22d25606b787f147f859104ea343287c3adf6e22ed8614b94e126441bb"', codex)

    # Turning one off

    def needing(self, name):
        """The add-on and the ones that need it."""
        says = lambda other: (REPO / "add-ons" / other / "add-on.toml").read_text()
        needs = lambda other: any(line.startswith("needs") and f'"{name}"' in line for line in says(other).splitlines())
        return {name, *(other for other in IAN if needs(other))}

    def test_each_one_takes_away_only_its_own(self):
        with ThreadPoolExecutor(4) as pool:
            for name, wrong in zip(IAN, pool.map(self.turned_off_and_on, IAN)):
                with self.subTest(name):
                    self.assertEqual(wrong, "")

    def turned_off_and_on(self, name):
        """What is different from never having had this add-on, and from never having turned it off."""
        folder = self.folder / name
        left = [other for other in IAN if other not in self.needing(name)]
        computer = self.new(folder)
        computer.config("ian", *left)
        self.works(computer.install())
        never = comparable(computer.everything())

        computer = self.new(folder)
        self.works(computer.install())
        full = comparable(computer.everything())
        computer.config("ian", *left)
        self.works(computer.install())
        off = comparable(computer.everything())
        computer.config("ian", *IAN)
        self.works(computer.install())
        on = comparable(computer.everything())
        for place in STAYS:
            if off.pop(place) != full[place]:
                return f"{place} changed"
            never.pop(place, None)
        return "\n".join(
            f"{place}: {one.get(place)} and not {two.get(place)}"
            for one, two in ((off, never), (on, full)) for place in one.keys() | two.keys() if one.get(place) != two.get(place)
        )  # fmt: skip

    def test_what_a_tool_saved_stays(self):
        self.works(self.computer.install("ian"))
        kept = {
            place: self.computer.put(place, "saved")
            for place in (
                "ian-stack/data/chats/one.txt", ".local/share/factory/factory.db", ".local/share/intake/record.json",
                "backups/nights/2026-01-01_030000/a", ".config/intake/telegram.toml", ".claude-b/credentials",
                ".config/backups/list.toml", ".local/share/factory/settings.json", "dev/github.com/IanStacked/factory/mine.py",
            )
        }  # fmt: skip
        self.computer.config("ian")
        self.works(self.computer.install())
        self.assertEqual({place: file.read_text() for place, file in kept.items()}, dict.fromkeys(kept, "saved"))

    def test_what_could_not_be_undone_is_said_and_tried_again(self):
        self.works(self.computer.install("ian"))
        self.computer.config("ian", *(name for name in IAN if name not in self.needing("intake")))
        program = self.computer.home / "dev/github.com/IanStacked/intake/intake.py"
        program.chmod(0o644)
        done = self.computer.install()
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stdout, "NOT YET What came off the list is gone\n.*intake.py uninstall")
        self.assertIn("intake.timer", self.computer.running())
        program.chmod(0o755)
        self.works(self.computer.install())
        self.assertNotIn("intake.timer", self.computer.running())

    # What is the person's own

    def test_a_persons_own_things_survive(self):
        own = self.computer.put("mine/wake", "my wake")
        self.computer.put(".config/intake/wakes/project-down", "my own program")  # where a link of Ian's config goes
        (self.computer.home / ".config/intake/phone").symlink_to(own)  # the same, as a link of their own
        self.computer.put(".config/intake/wakes/disk-full", "another")
        self.computer.put(".config/shared-memory/leave-out", "~/.claude-work\n")  # a file of Ian's config goes here
        self.computer.put(".config/backups/list.toml", "my list")
        self.computer.put(".config/systemd/user/mine.service", "[Service]")
        (self.computer.state / "active/mine.service").touch()
        (self.computer.state / "crontab").write_text("0 1 * * * mine\n")
        setups = {"codex": {"driver": "codex"}, "work": {"driver": "claudeAgent"}}
        self.computer.put(".t3/userdata/settings.json", json.dumps({"theme": "dark", "providerInstances": setups}))
        for add_ons in (IAN, []):
            self.computer.config("ian", *add_ons)
            self.computer.install()
            self.assertEqual(self.computer.text(".config/intake/wakes/project-down"), "my own program")
            self.assertEqual(self.computer.text(".config/intake/phone"), "my wake")
            self.assertEqual(self.computer.text(".config/intake/wakes/disk-full"), "another")
            copies = [f.read_text() for f in self.computer.home.glob(".config/shared-memory/leave-out.before-ian-stack-*")]
            self.assertEqual(copies, ["~/.claude-work\n"])
            self.assertEqual(self.computer.text(".config/backups/list.toml"), "my list")
            self.assertIn("mine.service", self.computer.running())
            self.assertIn("0 1 * * * mine\n", self.computer.crontab())
            self.assertEqual({id: self.computer.setups()[id] for id in setups}, setups)
            self.assertEqual(json.loads(self.computer.settings.read_text())["theme"], "dark")

    def test_a_setup_the_person_changed_stays_when_it_comes_off_the_list(self):
        self.works(self.computer.install("ian"))
        settings = json.loads(self.computer.settings.read_text())
        settings["providerInstances"]["ian-stack-claude-2"]["displayName"] = "Work"
        self.computer.settings.write_text(json.dumps(settings))
        self.computer.config("ian", *(name for name in IAN if name != "second-claude-account"))
        self.works(self.computer.install())
        self.assertEqual(self.computer.setups()["ian-stack-claude-2"]["displayName"], "Work")

    # Repairing, and running it again

    def test_links_that_lead_nowhere_are_replaced(self):
        wake = self.computer.home / ".config/intake/wakes/app-error"
        wake.parent.mkdir(parents=True)
        wake.symlink_to(self.computer.repo / "connect/wakes/app-error")
        self.works(self.computer.install("ian"))
        self.assertEqual(wake.resolve(), (self.computer.repo / "add-ons/app-error/app-error").resolve())

    def test_links_are_repaired_even_when_a_tool_fails_to_install(self):
        wake = self.computer.home / ".config/intake/wakes/app-error"
        wake.parent.mkdir(parents=True)
        wake.symlink_to(self.computer.repo / "connect/wakes/app-error")
        uv = self.computer.programs / "uv"
        stand_in = os.readlink(uv)
        uv.unlink()
        uv.write_text("#!/bin/sh\nexit 1\n")
        uv.chmod(0o755)
        self.assertNotEqual(self.computer.install("ian").returncode, 0)
        self.assertEqual(wake.resolve(), (self.computer.repo / "add-ons/app-error/app-error").resolve())
        uv.unlink()
        uv.symlink_to(stand_in)
        self.works(self.computer.install("ian"))

    def test_a_file_can_become_a_link_and_a_link_a_file(self):
        folder = self.computer.add_on("swap", "")
        (folder / "text").write_text("the same")
        self.computer.config("mine", "swap")
        there = self.computer.home / ".config/swap"
        for kind in ("files", "links", "files"):
            (folder / "add-on.toml").write_text(f'[{kind}]\n"{{home}}/.config/swap" = "text"')
            self.works(self.computer.install("mine"))
            self.assertEqual((there.is_symlink(), there.read_text()), (kind == "links", "the same"))

    def test_another_copy_of_the_repo_can_only_check(self):
        self.works(self.computer.install("ian"))
        before, record, calls = self.computer.everything(), self.computer.record.read_text(), self.computer.calls()
        installed = self.computer.repo
        self.computer.repo = self.folder / "worktree"
        self.computer.bring()
        done = self.computer.install("ian")
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"Only the one in {installed.resolve()} can be installed.", done.stderr)
        self.assertEqual(self.computer.calls(), calls)
        self.assertIn("ok      factory", self.computer.install("ian", "--check").stdout)
        self.assertEqual((self.computer.everything(), self.computer.record.read_text()), (before, record))

    def test_twice_is_the_same_as_once(self):
        self.works(self.computer.install("ian"))
        once, record = self.computer.everything(), self.computer.record.read_text()
        self.works(self.computer.install())
        self.assertEqual(self.computer.everything(), once)
        self.assertEqual(self.computer.record.read_text(), record)

    def test_an_install_that_stops_halfway_can_be_finished_or_taken_away(self):
        for then in (IAN, []):
            self.computer = self.new()
            systemctl = self.computer.programs / "systemctl"
            stand_in = os.readlink(systemctl)
            systemctl.unlink()
            systemctl.write_text("#!/bin/sh\nexit 1\n")
            systemctl.chmod(0o755)
            self.assertNotEqual(self.computer.install("ian").returncode, 0)
            systemctl.unlink()
            systemctl.symlink_to(stand_in)
            self.computer.config("ian", *then)
            self.works(self.computer.install())
            self.assertEqual((self.computer.home / ".config/intake/settings.toml").exists(), bool(then))

    def test_a_service_from_a_tool_can_be_restarted(self):
        self.computer.add_on("page", 'repo = "agent-data"\nservices = ["agent-data.service"]\nrestart = ["agent-data.service"]\n'
                             '[links]\n"{home}/.config/systemd/user/agent-data.service" = "{code}/agent-data/agent-data.service"')
        self.computer.config("mine", "page")
        self.works(self.computer.install("mine"))
        self.works(self.computer.install())
        self.assertIn("systemctl --user restart agent-data.service", self.computer.calls())
        self.computer.config("mine")
        self.works(self.computer.install())
        self.assertEqual(self.computer.running(), [])

    def test_a_link_can_lead_to_a_folder(self):
        folder = self.computer.add_on("skill", '[links]\n"{home}/.claude/skills/x" = "skill"')
        (folder / "skill").mkdir()
        self.computer.config("mine", "skill")
        self.works(self.computer.install("mine"))
        self.works(self.computer.install())
        there = self.computer.home / ".claude/skills/x"
        self.assertEqual(there.resolve(), (folder / "skill").resolve())
        self.computer.config("mine")
        self.works(self.computer.install())
        self.assertFalse(there.is_symlink())
        self.assertTrue((folder / "skill").is_dir())

    # A config that is wrong

    def test_a_wrong_config_changes_nothing(self):
        self.works(self.computer.install("ian"))
        add = self.computer.add_on
        wrong = {
            ("nothing-here",): "there is no add-on nothing-here",
            ("misspelled",): "misspelled: an add-on.toml can't say pagee",
            ("chat-title",): "chat-title needs context-layer",
            ("intake", "intake-model", "same-file"): "intake-model and same-file both provide",
            ("context-layer", "two-messages"): "both provide the command that runs with each message",
            ("no-link",): "no-link can't be used",
            ("no-link-in-a-tool", "intake"): "no-link-in-a-tool can't be used",
            ("no-service",): "The service nope.service needs a file",
            ("no-restart",): "The service nope.service needs a file",
        }
        add("misspelled", 'pagee = "page.md"')
        add("same-file", '[links]\n"~/.config/intake/settings.toml" = "add-on.toml"')
        add("two-messages", 'message = "true"')
        add("no-link", '[links]\n"{home}/x" = "nope"')
        add("no-link-in-a-tool", '[links]\n"{home}/x" = "{code}/intake/nope"')
        add("no-service", 'services = ["nope.service"]')
        add("no-restart", 'restart = ["nope.service"]')
        for name, says in {  # these only have to end before anything is in place, and name the add-on
            "broken": "page = ",
            "no-page": 'page = "page.md"',
            "no-page-elsewhere": 'page = "{home}/pages/mine.md"',
            "no-file": '[files]\n"{home}/x" = "nope"',
            "no-starter": '[starters]\n"{home}/x" = "nope"',
            "no-command": "install = []",
            "a-date": "[claude]\nsince = 2026-12-24",
            "endless": "[setups.x]\nlike = 'ian-stack-gemini'\nconfig.size = inf",
            "unlike": '[setups.x]\nlike = "nothing"',
        }.items():
            add(name, says)
            wrong[name,] = name
        for add_ons, why in wrong.items():
            with self.subTest(add_ons):
                self.computer.config("wrong", "how-ian-works", *add_ons)
                before, record, calls = self.computer.everything(), self.computer.record.read_text(), self.computer.calls()
                done = self.computer.install("wrong")
                self.assertEqual(done.returncode, 1)
                self.assertIn(why, done.stderr)
                self.assertIn("Nothing was put in place or taken away.", done.stderr)
                self.assertEqual(self.computer.everything(), before)
                self.assertEqual(self.computer.record.read_text(), record)
                self.assertEqual([c for c in self.computer.calls()[len(calls):] if c != "gh auth status"], [])

    def test_a_mistake_that_shows_once_a_tool_is_fetched_changes_nothing(self):
        self.computer.add_on("no-page", 'page = "{code}/factory/mine.md"')
        self.computer.config("wrong", "no-page", "factory")
        before = self.computer.everything()
        done = self.computer.install("wrong")
        self.assertIn("no-page can't be used", done.stderr)
        self.assertEqual(self.computer.everything(), before)
        self.assertFalse(self.computer.record.exists())
        self.assertEqual([call.split()[:3] for call in self.changing()], [["gh", "repo", "clone"]])

    def test_which_config(self):
        self.assertIn("There is no config mine", self.computer.install("mine").stderr)
        self.computer.config("mine", "hub")
        self.assertIn("Which config?", self.computer.install().stderr)
        self.assertFalse(self.computer.record.exists())
        self.works(self.computer.install("mine"))
        self.works(self.computer.install())  # the same one again
        self.assertEqual(self.computer.running(), ["ian-stack-hub.service"])

    def test_settings_that_cannot_be_read_change_nothing(self):
        self.computer.settings.parent.mkdir(parents=True)
        self.computer.settings.write_text("{ half")
        before = self.computer.everything()
        self.assertNotEqual(self.computer.install("ian").returncode, 0)
        self.assertEqual(self.computer.everything(), before)

    def test_a_missing_program_changes_nothing(self):
        (self.computer.programs / "rsync").unlink()
        before = self.computer.everything()
        self.assertIn("Install these first: rsync", self.computer.install("ian").stderr)
        self.assertEqual(self.computer.everything(), before)

    # Checking

    def test_check_tells_what_is_not_in_place_and_changes_nothing(self):
        self.works(self.computer.install("ian"))
        self.works(self.computer.install("--check"))
        (self.computer.home / ".config/intake/wakes/app-error").unlink()
        self.computer.put(".config/t3-setups/ian-stack.md", "something else")
        (self.computer.state / "active/factory.service").unlink()
        self.computer.config("ian", *(name for name in IAN if name != "hub"))
        before, changing = self.computer.everything(), self.changing()
        done = self.computer.install("--check")
        self.assertEqual(done.returncode, 1)
        for line in (
            "NOT YET Chats start with what is on the list", "NOT YET how-ian-works", "NOT YET app-error", "NOT YET factory",
            "NOT YET What came off the list is gone", "ok      project-down", "ok      data-page",
        ):  # fmt: skip
            self.assertIn(line, done.stdout)
        self.assertEqual((self.computer.everything(), self.changing()), (before, changing))


def comparable(everything):
    """Without the copies of earlier settings, and with T3 Code's settings as what they say, because their order means nothing."""
    settings = ".t3/userdata/settings.json"
    found = {place: what for place, what in everything.items() if ".before-ian-stack-" not in place}
    return {**found, settings: json.loads(everything[settings][1])}


if __name__ == "__main__":
    unittest.main()
