"""Runs install on a made-up computer. python3 -m unittest discover tests"""

import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from computer import REPO, Computer

# Every add-on, in the order of the starter config, also the ones that are off in it.
LISTED = [line.lstrip("# ").split()[0] for line in (REPO / "configs/starter/add-ons.txt").read_text().splitlines() if line]
ALL = [name for name in LISTED if (REPO / "add-ons" / name).is_dir()]
# The person's, and what Backups keeps about its runs.
STAYS = (".config/backups/list.toml", ".config/backups/list.last-run.json", ".config/shared-memory/leave-out")


class InstallTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.computer = self.new()

    def new(self, folder=None, platform="linux"):
        """Always at the same path in the folder, because the files name their home folder."""
        folder = folder or self.folder
        place = folder / "computer"
        if place.exists():
            place.rename(folder / f"computer-{len(list(folder.iterdir()))}")
        computer = Computer(place, platform)
        computer.bring()
        computer.config("all", *ALL)
        computer.put(".config/intake/telegram.toml", "made up")
        computer.put(".config/keys/access-token", "made up")
        return computer

    def works(self, done):
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def changing(self):
        """The commands so far that change something."""
        return [c for c in self.computer.calls() if c != "crontab -l" and " is-active " not in c and not c.startswith("bws ")]

    # Starting from nothing

    def test_an_empty_config_adds_nothing_to_a_chat(self):
        self.computer.config("empty")
        self.works(self.computer.install("empty"))
        home = self.computer.home
        self.assertEqual(self.computer.text(".config/t3-setups/ian-stack.md"), "")
        self.assertEqual(json.loads(self.computer.text(".config/t3-setups/ian-stack.json")), {})
        self.assertNotIn("hooks", self.computer.text(".config/t3-setups/ian-stack-codex"))
        self.assertEqual(list(home.glob(".t3/userdata/providers/**/*")), [])  # nothing for Gemini
        self.assertFalse(self.computer.settings.exists())
        self.assertEqual([self.computer.crontab(), self.computer.running(), self.changing()], ["", [], []])

    def test_taking_everything_off_is_like_never_having_had_it(self):
        self.computer.config("empty")
        self.works(self.computer.install("empty"))
        never = comparable(self.computer.everything())
        self.computer = self.new()
        self.works(self.computer.install("all"))
        self.computer.config("empty")
        self.works(self.computer.install("empty"))
        self.assertEqual({p: w for p, w in comparable(self.computer.everything()).items() if p not in STAYS}, never)
        self.assertEqual(self.computer.setups(), {})

    # What chats and agents get

    def test_who_reads_which_page(self):
        self.works(self.computer.install("all"))
        page = lambda add_on: (REPO / "add-ons" / add_on / "page.md").read_text()
        chats = "\n".join([page("context-layer"), page("agent-trace"), page("keys")])
        self.assertEqual(self.computer.text(".config/t3-setups/ian-stack.md"), chats)
        self.assertEqual([p.read_text() for p in self.computer.home.glob(".t3/userdata/providers/**/AGENTS.md")], [chats])

    def test_one_page_can_stand_in_for_all_the_others(self):
        mine = self.computer.add_on("mine", 'page = "page.md"\nonly_page = true')
        (mine / "page.md").write_text("Bake rye.\n")
        self.computer.config("mine", "keys", "mine", "context-layer")
        self.works(self.computer.install("mine"))
        self.assertEqual(self.computer.text(".config/t3-setups/ian-stack.md"), "Bake rye.\n")

    def test_only_clean_slate_leaves_out_the_persons_own_claude_setup(self):
        self.computer.add_on("second", '[setups.second]\nlike = "ian-stack-claude-1"\nconfig.homePath = "{home}/.claude-b"')
        home = self.computer.home
        ours = f"--settings {home}/.config/t3-setups/ian-stack.json --append-system-prompt-file {home}/.config/t3-setups/ian-stack.md"
        own = {"claudeMdExcludes": [f"{home}/.claude/**"], "autoMemoryEnabled": False}
        page = self.computer.add_on("page", 'page = "page.md"\n[claude]\nsame = 1')
        (page / "page.md").write_text("Bake rye.")
        for add_ons, flags, settings in (
            (["second"], ours, {}),
            (["second", "clean-slate"], f"--setting-sources project,local {ours}", own),
            (["second"], ours, {}),  # and off again
        ):
            self.computer.config("mine", "page", *add_ons)
            self.works(self.computer.install("mine"))
            setups = self.computer.setups()
            self.assertEqual([setups[id]["config"]["launchArgs"] for id in ("claudeAgent", "second")], [flags, flags])
            self.assertEqual(json.loads(self.computer.text(".config/t3-setups/ian-stack.json")), {"same": 1, **settings})

    def test_a_naked_chat_gets_nothing_and_is_not_saved(self):
        self.computer.config("mine", *ALL)
        self.works(self.computer.install("mine"))
        naked = {id: setup for id, setup in self.computer.setups().items() if id.startswith("naked-")}
        self.assertEqual([setup["driver"] for setup in naked.values()], ["claudeAgent", "codex", "antigravity"])
        for setup in naked.values():
            self.assertEqual(setup.keys(), {"driver", "displayName", "enabled"})
        left_out = {line for line in self.computer.text(".config/shared-memory/leave-out").splitlines() if not line.startswith("#")}
        self.assertEqual(left_out, {f"t3:{id}" for id in naked})  # and the person's normal chats are saved

    def test_naked_chats_are_left_out_also_when_there_was_a_list_already(self):
        for before in ("~/.claude-work", "# mine\nt3:codex\nt3:naked-chatgpt\n"):
            self.computer.put(".config/shared-memory/leave-out", before)
            for _ in range(2):
                self.computer.config("mine", "context-layer", "naked")
                self.works(self.computer.install("mine"))
                after = self.computer.text(".config/shared-memory/leave-out").splitlines()
                self.assertEqual(after[: len(before.splitlines())], before.splitlines())
                self.assertEqual([after.count(f"t3:naked-{model}") for model in ("claude", "chatgpt", "gemini")], [1, 1, 1])

    def test_gemini_reads_the_persons_page_too_and_their_hooks_are_not_lost(self):
        self.computer.put(".gemini/AGENTS.md", "Mine.\n")
        folder = self.computer.home / ".t3/userdata/providers/antigravity/ac0a3dfd6dddb20962cecff6ee5fe65e19d3923be20e52c5ab52ff877f7e4c32"
        folder.mkdir(parents=True)
        (folder / "AGENTS.md").symlink_to(self.computer.home / ".gemini/AGENTS.md")  # T3 Code does this
        self.computer.config("mine", "context-layer")
        self.works(self.computer.install("mine"))
        self.assertRegex((folder / "AGENTS.md").read_text(), r"^Mine\.\n\n.")
        self.assertEqual(self.computer.text(".gemini/AGENTS.md"), "Mine.\n")
        self.works(self.computer.install("--remove"))
        self.assertFalse((folder / "AGENTS.md").exists())  # T3 Code makes it again
        (folder / "config/hooks.json").write_text('{"mine": 1}')
        before = self.computer.everything()
        self.assertIn("something of its own", self.computer.install("mine").stderr)
        self.assertEqual(self.computer.everything(), before)

    def test_a_chat_that_installs_is_told_that_it_stops(self):
        self.computer.config("mine", "push-guard")
        self.computer.env["T3CODE_THREAD_ID"] = "one"
        says = "Send the chat a new message to go on."
        self.assertIn(says, self.computer.install("mine").stdout)
        self.assertNotIn(says, self.computer.install("mine").stdout)  # nothing changed

    def test_what_chatgpt_is_told(self):
        """The script that starts it, with a stand-in for Codex that says what it was given."""
        codex = self.computer.put(".local/bin/codex", '#!/bin/sh\nprintf "[%s]\\n" "$@"\n')
        codex.chmod(0o755)
        page = self.computer.add_on("page", 'page = "page.md"')
        (page / "page.md").write_text('Say "rye".')
        self.computer.add_on("hello", 'message = "say hello"')
        self.computer.config("mine", "hello")
        self.works(self.computer.install("mine"))
        script = self.computer.home / ".config/t3-setups/ian-stack-codex"
        told = lambda: subprocess.run([script, "app-server"], env=self.computer.env, capture_output=True, text=True).stdout
        self.assertNotIn("developer_instructions", told())  # without a page, the person's own are in their config
        self.computer.config("mine", "page")
        self.works(self.computer.install("mine"))
        self.assertEqual(told(), '[-c]\n[developer_instructions="Say \\"rye\\".\\n"]\n[app-server]\n')
        self.computer.put(".codex/config.toml", 'developer_instructions = "Mine."')
        self.assertIn('="Mine.\\n\\nSay', told())
        self.computer.put(".t3/userdata/settings.json", json.dumps({"providerInstances": {"codex": {"driver": "codex", "config": {"setupMode": "managed"}}}}))
        self.assertIn("your ChatGPT is connected in T3 Code itself", self.computer.install("mine").stdout)

    # The setups the person already has

    def persons(self):
        """What somebody could have set in T3 Code themselves."""
        return {
            "claudeAgent": {"driver": "claudeAgent", "enabled": True, "accentColor": "#2563eb",
                            "environment": [{"name": "ANTHROPIC_BASE_URL", "value": "http://hub", "sensitive": False}],
                            "config": {"launchArgs": "--chrome  --plugin-dir 'my  plugins'", "homePath": "~/.claude-work"}},
            "codex": {"driver": "codex", "config": {"binaryPath": "~/my codex"}},
            "antigravity": {"driver": "antigravity", "enabled": False, "config": {}},
            "work": {"driver": "claudeAgent"},
        }  # fmt: skip

    def test_it_goes_on_the_setups_the_person_has_and_comes_off_again(self):
        for theirs in ({}, self.persons()):
            for add_ons in (ALL, ["push-guard"]):
                with self.subTest(theirs=bool(theirs), add_ons=len(add_ons)):
                    self.computer = self.new()
                    self.computer.put(".t3/userdata/settings.json", json.dumps({"providerInstances": theirs}))
                    self.computer.config("mine", *add_ons)
                    self.works(self.computer.install("mine"))
                    self.works(self.computer.install("mine"))
                    setups = self.computer.setups()
                    self.assertEqual([id for id in setups if id not in theirs and not id.startswith("naked-")],
                                     [] if theirs else ["claudeAgent", "codex", "antigravity"])  # fmt: skip
                    hooks = str(self.computer.home / "ian-stack/git-hooks")
                    for id in ("claudeAgent", "codex", "antigravity"):
                        self.assertEqual([one["value"] for one in setups[id]["environment"]].count(hooks), 1)
                    self.assertEqual(setups["claudeAgent"]["config"]["launchArgs"].count("--settings"), 1)
                    if theirs:
                        self.assertEqual(setups["work"], theirs["work"])
                        self.assertEqual(setups["claudeAgent"]["config"]["homePath"], "~/.claude-work")
                        self.assertTrue(setups["claudeAgent"]["config"]["launchArgs"].startswith("--chrome  --plugin-dir 'my  plugins' "))
                        self.assertEqual(setups["claudeAgent"]["environment"][0]["value"], "http://hub")
                        self.assertFalse(setups["antigravity"]["enabled"])
                    if theirs and add_ons == ALL:
                        self.assertIn(f"exec '{self.computer.home}/my codex' $", self.computer.text(".config/t3-setups/ian-stack-codex"))
                    if add_ons != ALL:  # ChatGPT starts as it did when there is nothing to tell it
                        self.assertEqual(setups["codex"].get("config"), theirs.get("codex", {}).get("config"))
                    self.works(self.computer.install("--remove"))
                    self.assertEqual(self.computer.setups(), theirs)

    def test_what_the_person_changes_on_a_setup_stays(self):
        self.computer.config("mine", *ALL)
        self.works(self.computer.install("mine"))
        settings = json.loads(self.computer.settings.read_text())
        claude, codex = (settings["providerInstances"][id] for id in ("claudeAgent", "codex"))
        claude["displayName"] = "Mine"
        claude["config"]["launchArgs"] = claude["config"]["launchArgs"].replace(" --append", " --chrome --append")
        claude["environment"].insert(0, {"name": "MINE", "value": "1", "sensitive": False})
        for one in claude["environment"]:
            one.pop("sensitive")  # as T3 Code could write it
        self.computer.settings.write_text(json.dumps(settings))
        self.works(self.computer.install("--check"))
        codex["config"]["binaryPath"] = "/my/codex"
        self.computer.settings.write_text(json.dumps(settings))
        self.assertIn("codex in T3 Code's settings isn't up to date", self.computer.install("--check").stdout)
        self.works(self.computer.install())
        self.assertIn("exec /my/codex $", self.computer.text(".config/t3-setups/ian-stack-codex"))
        self.works(self.computer.install())
        self.works(self.computer.install("--remove"))
        self.assertEqual(self.computer.setups(), {
            "claudeAgent": {"driver": "claudeAgent", "displayName": "Mine", "config": {"launchArgs": "--chrome"},
                            "environment": [{"name": "MINE", "value": "1"}]},
            "codex": {"driver": "codex", "config": {"binaryPath": "/my/codex"}},
        })  # fmt: skip

    def test_it_stops_when_the_person_already_uses_what_it_needs(self):
        for own, says in (
            ({"config": {"launchArgs": "--settings=mine.json"}}, "already has --settings"),
            ({"environment": [{"name": "GIT_CONFIG_COUNT", "value": "1"}]}, "already has GIT_CONFIG_COUNT"),
        ):
            with self.subTest(says):
                self.computer = self.new()
                self.computer.put(".t3/userdata/settings.json", json.dumps({"providerInstances": {"claudeAgent": {"driver": "claudeAgent", **own}}}))
                self.computer.config("mine", "push-guard")
                before = self.computer.everything()
                self.assertIn(says, self.computer.install("mine").stderr)
                self.assertEqual(self.computer.everything(), before)
                self.computer.config("mine", "push-guard", "own-entries")
                self.works(self.computer.install("mine"))
                self.assertEqual(self.computer.setups()["claudeAgent"], {"driver": "claudeAgent", **own})

    def test_own_entries_does_not_come_off_by_only_deleting_its_line(self):
        """Chats belong to its setups, and what the person left out are the ones it would go on then."""
        self.computer.config("mine", "context-layer", "push-guard", "own-entries")
        self.computer.put(".t3/userdata/settings.json", json.dumps({"providerInstances": self.persons()}))
        self.works(self.computer.install("mine"))
        setups = self.computer.setups()
        self.assertEqual({id: setups[id] for id in self.persons()}, self.persons())
        self.assertEqual([setups[id]["displayName"] for id in ("ian-stack-claude-1", "ian-stack-chatgpt", "ian-stack-gemini")], ["IS"] * 3)
        self.computer.config("mine", "context-layer", "push-guard")
        before = self.computer.everything()
        done = self.computer.install()
        self.assertIn("put own-entries on your list", done.stderr)
        self.assertEqual(self.computer.everything(), before)
        self.works(self.computer.install("--remove"))
        self.assertEqual(self.computer.setups(), self.persons())
        self.works(self.computer.install("mine"))

    def test_a_file_that_became_a_starter_keeps_what_is_in_it(self):
        """In the list of setups to leave out, for one, losing a line would save private chats."""
        folder = self.computer.add_on("list", '[files]\n"{home}/.config/mine" = "text"')
        (folder / "text").write_text("one\ntwo\n")
        self.computer.config("mine", "list")
        self.works(self.computer.install("mine"))
        (folder / "add-on.toml").write_text('[starters]\n"{home}/.config/mine" = "text"')
        (folder / "text").write_text("one\n")
        self.works(self.computer.install())
        self.assertEqual(self.computer.text(".config/mine"), "one\ntwo\n")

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

    def test_a_new_model_is_one_line(self):
        for on in (False, True):
            with self.subTest(on=on):
                self.computer = self.new()
                there = {"opencode": {"driver": "opencode", "enabled": on}}
                self.computer.put(".t3/userdata/settings.json", json.dumps({"providerInstances": there}))
                install = self.computer.repo / "install"
                text = install.read_text()
                self.assertEqual(text.count('"antigravity": Gemini()}'), 1)
                install.write_text(text.replace('"antigravity": Gemini()}', '"antigravity": Gemini(), "opencode": Model()}'))
                self.computer.config("mine", *ALL)
                self.works(self.computer.install("mine"))
                self.works(self.computer.install("--check"))
                variables = [one["value"] for one in self.computer.setups()["opencode"].get("environment", [])]
                self.assertEqual(str(self.computer.home / "ian-stack/git-hooks") in variables, on)
                self.works(self.computer.install("--remove"))
                self.assertEqual(self.computer.setups(), there)

    def test_an_open_chat_hears_where_else_the_person_wrote(self):
        self.computer.config("mine", "context-layer", "other-chats")
        self.works(self.computer.install("mine"))
        home, clock = self.computer.home, iter(range(60))

        def line(chat, **more):
            transcript = home / f"transcripts/{chat}/{chat}.jsonl"  # each chat in a folder of its own
            transcript.parent.mkdir(parents=True, exist_ok=True)
            about = {**more, "timestamp": f"2099-01-01T12:{next(clock):02}:00.000Z", "cwd": f"/scratch/{chat}"}
            with transcript.open("a") as file:
                file.write(json.dumps(about, separators=(",", ":")) + "\n")

        def writes(chat, text, who="human"):
            line(chat, type="user", message={"role": "user", "content": text}, origin={"kind": who})

        def shared_memory(*args):
            done = subprocess.run([sys.executable, "-m", "shared_memory", "--data", home / "ian-stack/data",
                                   "--chats", home / "transcripts", *args], capture_output=True, text=True,
                                  env={**self.computer.env, "PYTHONPATH": str(REPO / "tools/shared-memory")})  # fmt: skip
            self.works(done)
            return done.stdout

        def told(chat):
            """Which chats it hears of, and how many messages, in order."""
            self.note = shared_memory("check-in", "--chat", chat)
            return re.findall(r'^- "(.*)", (\d+) new messages? from the person, \S+_(\w+)\.txt$', self.note, re.M)

        shared_memory("fill")  # the saved folder starts now, and skips what is older
        for chat in ("rye", "oats", "spelt"):
            writes(chat, "hello")
        shared_memory("fill")
        self.assertEqual(told("rye"), [])  # its first message
        writes("rye", "bake")
        writes("oats", "no more oats")
        line("oats", type="custom-title", customTitle="Oats")
        shared_memory("fill")
        writes("oats", "no, some oats")  # not saved yet when rye hears of the first
        self.assertEqual(told("rye"), [("Oats", "1", "oats")])
        writes("rye", "bake more")
        shared_memory("fill")
        self.assertEqual(told("rye"), [("Oats", "1", "oats")])
        self.assertEqual(told("rye"), [])
        writes("oats", "/compact")
        writes("spelt", "a note from an agent", who="peer")
        line("spelt", type="assistant", message={"role": "assistant", "content": [{"type": "text", "text": "Noted."}]})
        shared_memory("fill")
        self.assertEqual(told("rye"), [])
        writes("spelt", "one")
        writes("oats", "/compact")
        writes("oats", "two")
        writes("spelt", "/compact keep the recipe")
        shared_memory("fill")
        self.assertEqual(told("rye"), [("no name yet", "2", "spelt"), ("Oats", "1", "oats")])
        for at in range(20):
            writes(f"new{at}", "hello")
            line(f"new{at}", type="custom-title", customTitle="é" * 40)
        shared_memory("fill")
        heard = [chat for _, _, chat in told("rye")]
        self.assertEqual(heard, [f"new{19 - at}" for at in range(len(heard))])
        self.assertIn(f"\n- and {20 - len(heard)} more\n", self.note)
        self.assertNotIn("[cut", self.note)
        self.computer.config("mine", "context-layer")
        self.works(self.computer.install("mine"))
        self.assertFalse((home / "ian-stack/chats-seen").exists())

    def test_a_chat_hears_which_others_are_open(self):
        add_on, chats = REPO / "add-ons/other-chats/other-chats", "ian-stack/data/chats/2099-01-01_1200_"

        def told(chats, left_out=(), others=True):
            seen = [{"id": id, "title": f"The {id}", "project": project, "busy": busy} for id, project, busy in chats]
            others = json.dumps({"open": seen, "left_out": left_out} if others else None)
            done = subprocess.run([add_on], capture_output=True, text=True, input=others,
                                  env={**self.computer.env, "SHARED_MEMORY_CHAT": "giant"})  # fmt: skip
            self.works(done)
            return [line for line in done.stdout.splitlines() if not line.startswith("The person's other open chats at ")]

        def writes(chat):
            file = self.computer.home / f"{chats}{chat}.txt"
            before = file.read_text() if file.exists() else f"chat {chat}\nfolder /code\n"
            self.computer.put(f"{chats}{chat}.txt", f"{before}\n=== person, 2099-01-01 12:00\nhi\n\n=== name, 2099-01-01 12:00\n{chat}\n")

        roofs, swing = ("roofs", "zombies", True), ("swing", "", False)
        self.assertEqual(told([]), [])
        writes("swing")
        writes("won")
        (self.computer.home / "ian-stack/data/chats/odd.txt").mkdir()
        self.assertEqual(told([]), ['- "won", not open in T3 Code, 1 new message from the person, 2099-01-01_1200_won.txt',
                                    '- "swing", not open in T3 Code, 1 new message from the person, 2099-01-01_1200_swing.txt'])  # fmt: skip
        writes("swing")
        writes("won")
        self.assertEqual(told([roofs, swing], left_out=["won"]), [
            '- "The swing", 1 new message from the person, 2099-01-01_1200_swing.txt',
            '- "The roofs" (zombies), busy now',
        ])  # fmt: skip
        self.assertEqual(told([roofs, swing]), ['- "The roofs" (zombies), busy now', '- "The swing", 2099-01-01_1200_swing.txt'])
        writes("won")
        self.assertEqual(told([], others=False), ["T3 Code's store can't be read, so which other chats are open isn't known."])
        self.assertEqual(told([]), ['- "won", not open in T3 Code, 1 new message from the person, 2099-01-01_1200_won.txt'])
        self.assertEqual(len(told([("\U0001f388" * 400, "\U0001f388" * 400, False), roofs])), 2)  # a long name doesn't take the place of the rest

        for at in range(30):
            writes(f"new{at}")
        heard = []
        while lines := told([]):  # what didn't fit comes the next time
            heard += [line.split('"')[1] for line in lines if line.startswith('- "')]
        self.assertEqual(sorted(heard), sorted(f"new{at}" for at in range(30)))

    # Turning one off

    def needing(self, name):
        """The add-on and the ones that need it."""
        says = lambda other: (REPO / "add-ons" / other / "add-on.toml").read_text()
        needs = lambda other: any(line.startswith("needs") and f'"{name}"' in line for line in says(other).splitlines())
        return {name, *(other for other in ALL if needs(other))}

    def test_each_one_takes_away_only_its_own(self):
        with ThreadPoolExecutor(4) as pool:
            for name, wrong in zip(ALL, pool.map(self.turned_off_and_on, ALL)):
                with self.subTest(name):
                    self.assertEqual(wrong, "")

    def turned_off_and_on(self, name):
        """What is different from never having had this add-on, and from never having turned it off."""
        folder = self.folder / name
        left = [other for other in ALL if other not in self.needing(name)]
        computer = self.new(folder)
        computer.config("all", *left)
        self.works(computer.install("all"))
        never = comparable(computer.everything())

        computer = self.new(folder)
        self.works(computer.install("all"))
        full = comparable(computer.everything())
        computer.config("all", *left)
        self.works(computer.install())
        off = comparable(computer.everything())
        computer.config("all", *ALL)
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
        self.works(self.computer.install("all"))
        kept = {
            place: self.computer.put(place, "saved")
            for place in (
                "ian-stack/data/chats/one.txt", ".local/share/intake/record.json",
                "backups/nights/2026-01-01_030000/a", ".config/intake/telegram.toml",
                ".config/backups/list.toml", ".config/shared-memory/leave-out", "code/ian-stack/tools/intake/mine.py",
            )
        }  # fmt: skip
        self.computer.config("all")
        self.works(self.computer.install())
        self.assertEqual({place: file.read_text() for place, file in kept.items()}, dict.fromkeys(kept, "saved"))

    def test_what_could_not_be_undone_is_said_and_tried_again(self):
        self.works(self.computer.install("all"))
        self.computer.config("all", *(name for name in ALL if name not in self.needing("intake")))
        program = self.computer.home / "code/ian-stack/tools/intake/intake.py"
        program.chmod(0o644)
        done = self.computer.install()
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stdout, "NOT YET What came off the list is gone\n.*intake.py uninstall")
        self.assertIn("intake.timer", self.computer.running())
        program.chmod(0o755)
        self.works(self.computer.install())
        self.assertNotIn("intake.timer", self.computer.running())

    # Taking out everything

    def test_remove_takes_out_everything_and_lists_what_stays(self):
        for platform in ("linux", "darwin"):
            with self.subTest(platform):
                self.computer = self.new(platform=platform)
                own = {"codex": {"driver": "codex", "displayName": "Mine"}}
                self.computer.put(".t3/userdata/settings.json", json.dumps({"theme": "dark", "providerInstances": own}))
                (self.computer.state / "crontab").write_text("0 1 * * * mine\n")
                saved = self.computer.put("ian-stack/data/chats/one.txt", "saved")
                before = comparable(self.computer.everything())
                self.computer.put("my-config/add-ons.txt", "\n".join(ALL))
                self.works(self.computer.install("my-config"))
                settings = json.loads(self.computer.settings.read_text())
                settings["providerInstances"]["naked-gemini"]["enabled"] = False  # turned off by the person
                self.computer.settings.write_text(json.dumps(settings))
                config = self.computer.home / "my-config/add-ons.txt"
                config.write_text("nothing-here\n")  # the config isn't needed, so a wrong one is no problem
                done = self.computer.install("--remove")
                self.works(done)
                after = comparable(self.computer.everything())
                self.assertEqual(after.pop("my-config/add-ons.txt"), ("a file", "nothing-here\n", False))
                self.assertEqual({p: w for p, w in after.items() if p not in STAYS}, before)
                self.assertFalse(self.computer.record.exists())
                for place in (saved.parents[1], config.parent, self.computer.repo):
                    self.assertTrue(place.exists())
                    self.assertIn(str(place).replace(f"{self.computer.home}/ian-stack", "~/ian-stack"), done.stdout)
                for place in ("~/.config/backups", "~/.config/shared-memory", "settings.json.before-ian-stack-"):
                    self.assertIn(place, done.stdout)
                self.works(self.computer.install("--remove"))  # again, with nothing left to do
                self.assertEqual({p: w for p, w in comparable(self.computer.everything()).items() if p in after}, after)

    def test_remove_says_what_it_could_not_take_out_and_what_was_changed(self):
        self.works(self.computer.install("all"))
        page = self.computer.put(".config/t3-setups/ian-stack.md", "changed by hand")
        program = self.computer.home / "code/ian-stack/tools/intake/intake.py"
        program.chmod(0o644)
        done = self.computer.install("--remove")
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stdout, "NOT YET .*\n.*intake.py uninstall")
        self.assertIn(f"{page}  changed since", done.stdout)
        self.assertEqual(page.read_text(), "changed by hand")
        self.assertEqual(self.computer.setups(), {})
        program.chmod(0o755)
        self.works(self.computer.install("--remove"))
        self.assertEqual(self.computer.running(), [])
        self.assertFalse(self.computer.record.exists())

    # What is the person's own

    def test_a_persons_own_things_survive(self):
        own = self.computer.put("mine/wake", "my wake")
        self.computer.put(".config/intake/wakes/backups-late", "my own program")  # where a link of an add-on goes
        (self.computer.home / ".config/intake/phone").symlink_to(own)  # the same, as a link of their own
        self.computer.put(".config/intake/wakes/disk-full", "another")
        self.computer.put(".config/shared-memory/leave-out", "~/.claude-work\n")
        self.computer.put(".config/backups/list.toml", "my list")
        self.computer.put(".config/systemd/user/mine.service", "[Service]")
        (self.computer.state / "active/mine.service").touch()
        (self.computer.state / "crontab").write_text("0 1 * * * mine\n")
        setups = {"codex": {"driver": "codex"}, "work": {"driver": "claudeAgent"}}
        self.computer.put(".t3/userdata/settings.json", json.dumps({"theme": "dark", "providerInstances": setups}))
        for add_ons in (ALL, []):
            self.computer.config("all", *add_ons)
            self.computer.install()
            self.assertEqual(self.computer.text(".config/intake/wakes/backups-late"), "my own program")
            self.assertEqual(self.computer.text(".config/intake/phone"), "my wake")
            self.assertEqual(self.computer.text(".config/intake/wakes/disk-full"), "another")
            self.assertTrue(self.computer.text(".config/shared-memory/leave-out").startswith("~/.claude-work\n"))
            self.assertEqual(self.computer.text(".config/backups/list.toml"), "my list")
            self.assertIn("mine.service", self.computer.running())
            self.assertIn("0 1 * * * mine\n", self.computer.crontab())
            for id, setup in setups.items():
                self.assertLessEqual(setup.items(), self.computer.setups()[id].items())
            self.assertEqual(json.loads(self.computer.settings.read_text())["theme"], "dark")

    def test_a_setup_the_person_changed_stays_when_it_comes_off_the_list(self):
        same = 'like = "ian-stack-claude-1"\naccentColor = "#2563eb"\n'
        self.computer.add_on("two-more", f"[setups.changed]\n{same}[setups.unchanged]\n{same}")
        self.computer.config("mine", "two-more")
        self.works(self.computer.install("mine"))
        settings = json.loads(self.computer.settings.read_text())
        self.assertEqual(settings["providerInstances"]["unchanged"]["accentColor"], "#2563eb")
        settings["providerInstances"]["changed"]["displayName"] = "Work"
        self.computer.settings.write_text(json.dumps(settings))
        self.computer.config("mine")
        self.works(self.computer.install())
        self.assertEqual(self.computer.setups()["changed"]["displayName"], "Work")
        self.assertNotIn("unchanged", self.computer.setups())

    # Where things come from

    def test_the_starter_config_works_and_names_every_add_on(self):
        self.assertEqual({*ALL, "own-entries"}, {folder.name for folder in (REPO / "add-ons").iterdir()})
        self.works(self.computer.install("starter"))

    def test_the_starter_asks_nobody_to_work_differently(self):
        """A chat gets nothing to read, at its start or with each message."""
        self.works(self.computer.install("starter"))
        self.assertEqual(self.computer.text(".config/t3-setups/ian-stack.md"), "")
        self.assertFalse((self.computer.home / ".config/shared-memory/add-ons").exists())
        self.assertEqual(self.computer.setups().keys(), {"claudeAgent", "codex", "antigravity"})
        self.assertEqual(self.computer.running(), ["backups-send.timer", "backups.timer"])
        self.assertTrue(os.access(self.computer.home / "ian-stack/git-hooks/pre-push", os.X_OK))
        for setup in self.computer.setups().values():
            self.assertIn(str(self.computer.home / "ian-stack/git-hooks"), [says["value"] for says in setup["environment"]])

    def test_turning_something_on_is_taking_away_the_first_sign_of_its_line(self):
        self.works(self.computer.install("starter"))
        file = self.computer.repo / "configs/starter/add-ons.txt"
        lines = file.read_text().splitlines(keepends=True)

        def on(*names):
            file.write_text("".join(line[2:] if line.startswith(tuple(f"# {name} " for name in names)) else line for line in lines))

        needs = {"backups-late": "intake", "phone": "intake"} | dict.fromkeys(("chat-title", "other-chats", "fresh-review"), "context-layer")
        for name in ALL:
            with self.subTest(name):
                on(name)
                done = self.computer.install("starter")
                if first := needs.get(name):
                    self.assertIn(f"{name} needs {first}, which isn't on the list.", done.stderr)
                    on(first, name)
                    done = self.computer.install("starter")
                self.works(done)
                self.assertIn(f"{name}: ", done.stdout)

    def test_ians_setup_works_and_can_be_copied(self):
        """As configs/ian/README.md says: copied over a config, without the lines that are only Ian's."""
        (self.computer.programs / "curl").symlink_to(shutil.which("true"))
        self.works(self.computer.install("ian"))
        his = self.computer.text(".config/t3-setups/ian-stack.md")
        self.assertTrue(his.startswith("# Working with Ian\n"))
        self.assertEqual(self.computer.setups()["ian-stack-claude-1"]["displayName"], "Claude 1")
        self.assertEqual(json.loads(self.computer.settings.read_text())["defaultModelSelection"]["instanceId"], "ian-stack-claude-1")

        self.computer = self.new()
        shutil.copytree(self.computer.repo / "configs/ian", self.computer.home / "my-config")
        file = self.computer.home / "my-config/add-ons.txt"
        steps = (self.computer.repo / "configs/ian/README.md").read_text()
        only_his = re.findall(r"^   - `([\w-]+)`(?! needs)", steps, re.M)
        self.assertEqual(only_his, ["canvas-key", "project-down", "still-alive", "second-claude-account"])
        file.write_text("".join(line for line in file.read_text().splitlines(keepends=True) if line.strip() not in only_his))
        self.works(self.computer.install("my-config"))
        self.assertEqual(self.computer.text(".config/t3-setups/ian-stack.md"), his)
        self.assertNotIn("ian-stack-claude-2", self.computer.setups())

    def test_a_config_of_your_own_in_another_folder(self):
        for place, text in {
            "add-ons.txt": "keys\nplain-words\ncontext-layer\n",
            "add-ons/plain-words/add-on.toml": 'page = "page.md"\n[links]\n"{home}/words" = "page.md"',
            "add-ons/plain-words/page.md": "Use plain words.",
            "add-ons/keys/add-on.toml": 'page = "page.md"',  # in place of the one here
            "add-ons/keys/page.md": "How we work.",
        }.items():
            self.computer.put(f"my-config/{place}", text)
        self.works(self.computer.install("my-config"))  # from the home folder, so this is a path
        self.assertTrue(self.computer.text(".config/t3-setups/ian-stack.md").startswith("How we work.\n\nUse plain words.\n\n"))
        mine = self.computer.home / "my-config"
        self.assertEqual((self.computer.home / "words").resolve(), (mine / "add-ons/plain-words/page.md").resolve())
        (mine / "add-ons.txt").write_text("context-layer\n")
        done = subprocess.run([self.computer.repo / "install"], env=self.computer.env, cwd="/", capture_output=True, text=True)
        self.works(done)  # the same one again, from anywhere
        self.assertFalse((self.computer.home / "words").is_symlink())
        (mine / ".git").write_text("gitdir: somewhere")
        self.assertIn("my-config is a git worktree", self.computer.install().stderr)

    def test_the_tools_come_from_this_repo_and_others_go_next_to_it(self):
        self.computer.repo = self.computer.home / "elsewhere/stack"
        self.computer.bring()
        self.computer.add_on("another", 'tool = "another"')
        self.computer.config("mine", *ALL, "another")
        self.works(self.computer.install("mine"))
        self.assertEqual({folder.name for folder in self.computer.repo.parent.iterdir()}, {"stack", "another"})
        folders = {call.split()[-1] for call in self.computer.calls() if call.startswith("uv tool install")}
        repo = self.computer.repo.resolve()
        self.assertEqual(folders, {str(repo / "tools/shared-memory"), str(repo / "tools/agent-trace"), str(repo.parent / "another")})

    def test_it_does_not_install_from_the_folder_the_saved_chats_go_in(self):
        self.computer.repo = self.computer.home / "ian-stack"
        self.computer.bring()
        self.assertIn("is where your saved chats go", self.computer.install("starter").stderr)
        self.assertEqual(self.computer.calls(), [])

    def test_a_private_tool_comes_with_githubs_command_line(self):
        self.computer.add_on("another", 'tool = "another"')
        self.computer.config("mine", "another")
        for sign in ("private", "signed-out"):
            (self.computer.state / sign).touch()
        done = self.computer.install("mine")
        self.assertIn("another can't be fetched: fatal: could not read Username", done.stderr)
        self.assertIn("gh auth login", done.stderr)
        self.assertFalse(self.computer.record.exists())
        (self.computer.state / "signed-out").unlink()
        self.works(self.computer.install("mine"))
        self.assertIn("gh repo clone IanStacked/another", "\n".join(self.computer.calls()))

    # Services

    def test_a_service_on_linux(self):
        self.computer.add_on("tick", '[services.tick]\ndescription = "Ticks"\ncommand = ["{here}/tick", "50%", "$5"]\nenv.A = "b c"')
        self.computer.config("mine", "tick")
        self.works(self.computer.install("mine"))
        self.assertEqual(self.computer.running(), ["tick.service"])
        unit = self.computer.text(".config/systemd/user/tick.service").splitlines()
        self.assertIn(f'ExecStart="{self.computer.repo.resolve()}/add-ons/tick/tick" "50%%" "$$5"', unit)
        self.assertLessEqual({"Description=Ticks", 'Environment="A=b c"', "Restart=on-failure", "WantedBy=default.target"}, set(unit))

    def test_a_running_service_keeps_running_and_one_that_asks_is_restarted(self):
        for platform, restarts in ("linux", "systemctl --user restart tick.service"), ("darwin", "launchctl bootout"):
            with self.subTest(platform):
                self.computer = self.new(platform=platform)
                self.computer.add_on("tick", '[services.tick]\ncommand = ["/bin/true"]\nrestart = true')
                self.computer.add_on("quiet", '[services.quiet]\ncommand = ["/bin/true"]')
                self.computer.config("mine", "quiet", "tick")
                self.works(self.computer.install("mine"))
                before = len(self.computer.calls())
                self.works(self.computer.install())
                again = [call for call in self.computer.calls()[before:] if call.startswith(restarts)]
                self.assertEqual(len(again), 1, again)
                self.assertIn("tick", again[0])

    def test_everything_on_a_mac(self):
        self.computer = self.new(platform="darwin")
        self.computer.config("empty")
        self.works(self.computer.install("empty"))
        never = comparable(self.computer.everything())
        self.computer.add_on("tick", '[services.tick]\ncommand = ["{home}/tick", "run"]\nenv.A = "b"')
        self.computer.config("all", *ALL, "tick")
        self.works(self.computer.install("all"))
        self.works(self.computer.install())
        names = [f"com.ianstacked.{name}.plist" for name in ("backups-send", "backups", "intake", "tick")]
        self.assertEqual(self.computer.running(), names)
        self.assertFalse((self.computer.home / ".config/systemd").exists())
        plist = plistlib.loads(self.computer.text("Library/LaunchAgents/com.ianstacked.tick.plist").encode())
        self.assertEqual(plist["Label"], "com.ianstacked.tick")
        self.assertEqual(plist["ProgramArguments"], [f"{self.computer.home}/tick", "run"])
        self.assertEqual((plist["RunAtLoad"], plist["KeepAlive"]), (True, {"SuccessfulExit": False}))
        self.assertEqual(plist["EnvironmentVariables"], {"A": "b"})
        (self.computer.state / "active" / names[3]).unlink()
        self.assertIn("com.ianstacked.tick.plist isn't running", self.computer.install("--check").stdout)
        self.works(self.computer.install("empty"))
        self.assertEqual({p: w for p, w in comparable(self.computer.everything()).items() if p not in STAYS}, never)

    # Backups that are late: the real Intake, wake and Backups, as install puts them in place

    def told_about_backups(self):
        """What Intake's chats have heard after two of its runs. It waits for the second before it opens a chat."""
        [command] = [line for line in self.computer.text(".config/systemd/user/intake.service").splitlines() if line.startswith("ExecStart=")]
        for _ in range(2):
            self.works(subprocess.run(shlex.split(command.partition("=")[2]), env=self.computer.env, capture_output=True, text=True))
        heard = self.computer.state / "t3-heard"
        return heard.read_text() if heard.exists() else ""

    def test_a_chat_opens_when_the_backups_are_late_or_failed_and_only_then(self):
        def fail():
            """T3 Code has nothing to save on this computer, and it isn't optional."""
            backups = self.computer.repo / "tools/backups/backups.py"
            self.assertEqual(subprocess.run([backups, "run"], env=self.computer.env, capture_output=True).returncode, 1)

        def be_late():
            nights = self.computer.home / "backups/nights"
            (nights / "2026-01-31_030000").mkdir(parents=True)
            (nights / ".made-by-backups").touch()

        for happens, says in ((fail, "t3-code: "), (be_late, "late: the last good night is more than a day old")):
            with self.subTest(says):
                self.computer = self.new()
                self.computer.config("late", "backups", "intake", "backups-late")
                self.works(self.computer.install("late"))
                self.assertEqual(self.told_about_backups(), "")
                happens()
                self.assertIn(says, self.told_about_backups())
                opened = [call for call in self.computer.calls() if call.startswith("t3 thread start")]
                self.assertEqual(opened, [f"t3 thread start {self.computer.repo}/tools/backups - --title=The backups need a look"])

    # The push guard

    def test_the_push_guard_works_and_takes_the_place_of_a_link_install_made(self):
        """The link can lead to another tool's folder, which must not be written in."""
        others = self.computer.put("another/hooks/pre-push", "the other's")
        folder = self.computer.home / "ian-stack/git-hooks"
        folder.parent.mkdir()
        folder.symlink_to(others.parent)
        self.computer.record.write_text(json.dumps({"links": {str(folder): str(others.parent)}}))
        self.computer.config("mine", "push-guard")
        self.works(self.computer.install("mine"))
        self.assertEqual(others.read_text(), "the other's")
        self.assertFalse(folder.is_symlink())
        self.assertFalse(os.access(folder, os.W_OK) or os.access(folder / "pre-push", os.W_OK))  # no other tool changes it

        # With the real git, in a project of its own.
        project = self.folder / "project"
        env = {"HOME": str(self.folder), "PATH": os.environ["PATH"], "GIT_CONFIG_COUNT": "1",
               "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(folder)}  # fmt: skip
        for name in ("AUTHOR", "COMMITTER"):
            env |= {f"GIT_{name}_NAME": "Made up", f"GIT_{name}_EMAIL": "made@up"}
        git = lambda *args: subprocess.run(["git", "-C", project, *args], env=env, capture_output=True, text=True)
        project.mkdir()
        git("init", "-b", "main")
        git("init", "--bare", self.folder / "remote")
        self.works(git("commit", "--allow-empty", "-m", "one"))
        self.works(git("push", self.folder / "remote", "main"))
        self.works(git("commit", "--amend", "--allow-empty", "-m", "another"))
        self.assertIn("Push refused: refs/heads/main has commits", git("push", "--force", self.folder / "remote", "main").stderr)
        (project / ".env").write_text("made up")
        git("add", ".env")
        self.assertIn("Commit refused: .env", git("commit", "-m", "two").stderr)

    def test_a_push_says_how_much_changed_and_asks_for_fresh_eyes(self):
        self.computer.config("mine", "context-layer", "push-guard", "fresh-review")
        self.works(self.computer.install("mine"))
        project, remote = self.folder / "project", self.folder / "remote"
        env = {"HOME": str(self.computer.home), "PATH": os.environ["PATH"], "GIT_CONFIG_COUNT": "1",
               "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(self.computer.home / "ian-stack/git-hooks")}  # fmt: skip
        for name in ("AUTHOR", "COMMITTER"):
            env |= {f"GIT_{name}_NAME": "Made up", f"GIT_{name}_EMAIL": "made@up"}
        project.mkdir()

        def git(*args):
            done = subprocess.run(["git", "-C", project, *args], env=env, capture_output=True, text=True)
            self.works(done)
            return done.stderr

        git("init", "-b", "main")
        git("init", "--bare", remote)
        git("remote", "add", "origin", remote)
        git("commit", "--allow-empty", "-m", "one")
        self.assertNotIn("fresh agent", git("push", "origin", "main"))  # nothing to compare with yet
        git("switch", "-c", "bread")
        (project / "bread").write_text("rye\n" * 30)
        (project / "uv.lock").write_text("made by a tool\n" * 500)
        git("add", ".")
        git("commit", "-m", "two")
        self.assertIn("This branch changes 30 lines. Has a fresh agent looked at it?", git("push", "origin", "bread"))
        self.assertNotIn("fresh agent", git("push", "origin", "--delete", "bread"))

    # Repairing, and running it again

    def test_links_that_lead_nowhere_are_replaced(self):
        link = self.computer.home / ".config/shared-memory/add-ons/chat-title"
        link.parent.mkdir(parents=True)
        link.symlink_to(self.computer.repo / "connect/chat-title")
        self.works(self.computer.install("all"))
        self.assertEqual(link.resolve(), (self.computer.repo / "add-ons/chat-title/chat-title").resolve())

    def test_links_are_repaired_even_when_a_tool_fails_to_install(self):
        link = self.computer.home / ".config/shared-memory/add-ons/chat-title"
        link.parent.mkdir(parents=True)
        link.symlink_to(self.computer.repo / "connect/chat-title")
        uv = self.computer.programs / "uv"
        stand_in = os.readlink(uv)
        uv.unlink()
        uv.write_text("#!/bin/sh\nexit 1\n")
        uv.chmod(0o755)
        self.assertNotEqual(self.computer.install("all").returncode, 0)
        self.assertEqual(link.resolve(), (self.computer.repo / "add-ons/chat-title/chat-title").resolve())
        uv.unlink()
        uv.symlink_to(stand_in)
        self.works(self.computer.install("all"))

    def test_a_file_can_become_a_link_and_a_link_a_file(self):
        folder = self.computer.add_on("swap", "")
        (folder / "text").write_text("the same")
        self.computer.config("mine", "swap")
        there = self.computer.home / ".config/swap"
        for kind in ("files", "links", "files"):
            (folder / "add-on.toml").write_text(f'[{kind}]\n"{{home}}/.config/swap" = "text"')
            self.works(self.computer.install("mine"))
            self.assertEqual((there.is_symlink(), there.read_text()), (kind == "links", "the same"))

    def test_a_worktree_can_only_check(self):
        self.works(self.computer.install("all"))
        before, record, calls = self.computer.everything(), self.computer.record.read_text(), self.computer.calls()
        self.computer.repo = self.computer.home / "code/worktree"
        self.computer.bring()
        self.computer.config("all", *ALL)
        (self.computer.repo / ".git").write_text("gitdir: somewhere")
        done = self.computer.install("all")
        self.assertEqual(done.returncode, 1)
        self.assertIn("is a git worktree", done.stderr)
        self.assertEqual(self.computer.calls(), calls)
        self.assertIn("ok      backups:", self.computer.install("all", "--check").stdout)
        self.assertEqual((self.computer.everything(), self.computer.record.read_text()), (before, record))

    def test_twice_is_the_same_as_once(self):
        self.works(self.computer.install("all"))
        once, record = self.computer.everything(), self.computer.record.read_text()
        self.works(self.computer.install())
        self.assertEqual(self.computer.everything(), once)
        self.assertEqual(self.computer.record.read_text(), record)

    def test_an_install_that_stops_halfway_can_be_finished_or_taken_away(self):
        for then in (ALL, []):
            self.computer = self.new()
            systemctl = self.computer.programs / "systemctl"
            stand_in = os.readlink(systemctl)
            systemctl.unlink()
            systemctl.write_text("#!/bin/sh\nexit 1\n")
            systemctl.chmod(0o755)
            self.assertNotEqual(self.computer.install("all").returncode, 0)
            self.assertFalse(self.computer.settings.exists())  # T3 Code stops chats when that changes, so it comes last
            systemctl.unlink()
            systemctl.symlink_to(stand_in)
            self.computer.config("all", *then)
            self.works(self.computer.install())
            self.assertEqual((self.computer.home / ".config/intake/phone").exists(), bool(then))

    def test_a_service_from_a_tool_can_be_restarted(self):
        self.computer.put("code/page/page.service", "[Service]\nExecStart=/bin/true\n")
        self.computer.add_on("page", 'repo = "page"\nservices = ["page.service"]\nrestart = ["page.service"]\n'
                             '[links]\n"{home}/.config/systemd/user/page.service" = "{code}/page/page.service"')
        self.computer.config("mine", "page")
        self.works(self.computer.install("mine"))
        self.works(self.computer.install())
        self.assertIn("systemctl --user restart page.service", self.computer.calls())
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

    # T3 Code itself

    def t3(self, says):
        """An add-on `mine` that says this in its [t3], as the only one on the list."""
        folder = self.computer.repo / "add-ons/mine"
        folder.mkdir(exist_ok=True)
        (folder / "add-on.toml").write_text(f"[t3]\n{says}")
        (folder / "night.json").write_text('{"name": "Night"}')
        self.computer.config("mine", "mine")

    def t3_says(self):
        says = json.loads(self.computer.settings.read_text()) if self.computer.settings.exists() else {}
        return {name: value for name, value in says.items() if name not in ("providerInstances", "defaultThemeSetAt")}

    def t3_calls(self, do):
        return [call for call in self.computer.calls() if call.startswith(f"t3 {do}")]

    def test_t3_settings_and_the_theme_are_set_and_what_was_there_comes_back(self):
        own = self.computer.put(".t3/userdata/themes/night.json", "their own")
        before = {"mine": None, "idle": {"minutes": 5}, "defaultTheme": "ember"}
        self.computer.put(".t3/userdata/settings.json", json.dumps(before))
        self.t3('theme = "night.json"\n[t3.settings]\nautoSettle = true\nidle = {minutes = 30, on = true}')
        self.works(self.computer.install("mine"))
        after = {**before, "idle": {"minutes": 30, "on": True}, "autoSettle": True, "defaultTheme": "ian-stack-night"}
        self.assertEqual(self.t3_says(), after)
        self.assertEqual(json.loads(self.computer.text(".t3/userdata/themes/ian-stack-night.json")), {"name": "Night"})
        self.works(self.computer.install())
        self.assertEqual(self.t3_calls("theme"), ["t3 theme set ian-stack-night"])  # setting it again would switch every open window
        self.computer.config("mine")
        self.works(self.computer.install())
        self.assertEqual(self.t3_says(), before)
        self.assertEqual([(file, file.read_text()) for file in own.parent.iterdir()], [(own, "their own")])

    def test_when_t3_refuses_a_theme_or_a_version_the_rest_is_put_in_place(self):
        """An unknown theme, and a preview without a terminal, which the real one refuses too."""
        self.t3('version = "preview"\ntheme = "nope"\n[t3.settings]\nsame = 1')
        self.computer.config("mine", "mine", "backups", "context-layer")
        done = self.computer.install("mine")
        self.assertEqual(done.returncode, 1)
        for line in ("defaultTheme in T3 Code's settings isn't up to date", "T3 Code is 0.1.0, and not preview", "ok      backups", "ok      context-layer"):
            self.assertIn(line, done.stdout)
        self.assertIn("No theme named nope", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(self.t3_says(), {"same": 1})
        self.t3('version = "stable"\ntheme = "ember"\n[t3.settings]\nsame = 1')
        self.works(self.computer.install())
        self.computer.config("mine")
        self.works(self.computer.install())
        self.assertEqual(self.t3_says(), {})

    def test_removing_clears_a_theme_and_keeps_a_setting_the_person_changed(self):
        self.t3('theme = "ember"\n[t3.settings]\nchanged = 1\nsame = 1')
        self.works(self.computer.install("mine"))
        settings = json.loads(self.computer.settings.read_text())
        self.computer.settings.write_text(json.dumps({**settings, "changed": 2}))
        done = self.computer.install("--check")
        self.assertIn("- changed in T3 Code's settings isn't up to date", done.stdout)
        self.assertNotIn("- same in", done.stdout)
        self.works(self.computer.install("--remove"))
        self.assertEqual(self.t3_says(), {"changed": 2})
        self.assertEqual(self.t3_calls("theme")[-1], "t3 theme clear")

    def test_a_setting_that_t3_leaves_out_because_it_is_the_default_is_fine(self):
        self.t3("[t3.settings]\nidle = {minutes = 30, on = true}\nautoSettle = true")
        self.assertIn("NOT YET mine", self.computer.install("mine", "--check").stdout)  # it was never set
        self.works(self.computer.install("mine"))
        settings = json.loads(self.computer.settings.read_text())
        del settings["autoSettle"], settings["idle"]["on"]
        self.computer.settings.write_text(json.dumps(settings))
        self.works(self.computer.install("--check"))

    def test_t3_gets_the_version_that_is_asked_for_and_only_then(self):
        nightly = "0.2.1-nightly.20261226.1"
        for wanted, have, call in (
            ("0.1.0", "0.1.0", None),
            ("0.0.9", "0.1.0", "t3 update 0.0.9 --allow-downgrade"),
            ("stable", "0.1.0", None),
            ("nightly", "0.1.0", "t3 update --channel nightly --allow-downgrade"),
            ("stable", nightly, "t3 update --channel stable --allow-downgrade"),
        ):
            with self.subTest(wanted=wanted, have=have):
                self.computer = self.new()
                (self.computer.state / "t3-version").write_text(have)
                self.t3(f'version = "{wanted}"')
                checked = self.computer.install("mine", "--check").stdout
                self.assertEqual(f"T3 Code is {have}, and not {wanted}" in checked, bool(call), checked)
                self.works(self.computer.install("mine"))
                self.assertEqual(self.t3_calls("update"), [call] if call else [])

    def test_a_t3_that_still_runs_its_old_version_is_said(self):
        self.t3('version = "0.2.0"')
        self.computer.put(".t3/userdata/server-runtime.json", json.dumps({"pid": os.getpid(), "serverVersion": "0.1.0"}))
        self.assertIn("T3 Code still runs 0.1.0. Restart it", self.computer.install("mine").stdout)
        self.computer.put(".t3/userdata/server-runtime.json", json.dumps({"pid": os.getpid(), "serverVersion": "0.2.0"}))
        self.works(self.computer.install("--check"))

    def test_t3_cannot_ask_to_restart_from_inside_a_chat(self):
        t3 = self.computer.programs / "t3"
        stand_in = os.readlink(t3)
        t3.unlink()
        (self.computer.programs / "real").mkdir()
        (self.computer.programs / "real/t3").symlink_to(stand_in)
        t3.write_text(f'#!/bin/sh\n[ "$1" = update ] && cat > "$STATE/heard"\nexec {self.computer.programs}/real/t3 "$@"\n')
        t3.chmod(0o755)
        for chat, heard in ({"T3CODE_THREAD_ID": "one"}, ""), ({}, "yes"):
            (self.computer.state / "t3-version").write_text("0.1.0")
            self.t3('version = "0.2.0"')
            done = subprocess.run([self.computer.repo / "install", "mine"], env={**self.computer.env, **chat}, cwd=self.computer.home,
                                  capture_output=True, text=True, input="yes")  # fmt: skip
            self.works(done)
            self.assertEqual((self.computer.state / "heard").read_text(), heard)

    # Updating

    def with_repos(self):
        """Ian Stack, a private config and a tool of its own, each cloned from what stands in for GitHub."""
        commit = self.computer.github()
        self.computer.config("empty")
        commit("ian-stack", tree=self.computer.repo)
        commit("another", {"code": "1"})
        commit("my-config", {"add-ons.txt": "tick\nanother\n", "add-ons/another/add-on.toml": 'tool = "another"',
                             "add-ons/tick/add-on.toml": '[services.tick]\ncommand = ["/bin/true"]'})
        shutil.rmtree(self.computer.repo)
        for repo in ("ian-stack", "my-config"):
            subprocess.run(["git", "clone", "-q", f"https://github.com/IanStacked/{repo}.git", self.computer.repo.parent / repo],
                           env=self.computer.env, check=True)  # fmt: skip
        self.works(self.computer.install("code/my-config"))
        return commit

    def test_update_gets_the_newest_of_every_repo_and_restarts_what_runs(self):
        commit = self.with_repos()
        program = self.computer.repo / "install"
        commit("ian-stack", {"install": program.read_text().replace('"""Puts', 'print("the new one")\n"""Puts', 1)})
        commit("another", {"code": "2"})
        commit("my-config", {"add-ons/hello/add-on.toml": 'page = "page.md"', "add-ons/hello/page.md": "Hello.",
                             "add-ons.txt": "tick\nanother\nhello\n"})  # fmt: skip
        before = len(self.computer.calls())
        done = self.computer.install("--update")
        self.works(done)
        self.assertIn("the new one", done.stdout)
        self.assertRegex(done.stdout, "code/another: 1 new commit\n")
        self.assertEqual(self.computer.text("code/another/code"), "2")
        self.assertIn("Hello.", self.computer.text(".config/t3-setups/ian-stack.md"))
        calls = self.computer.calls()[before:]
        self.assertIn("systemctl --user restart tick.service", calls)
        self.assertIn(f"uv tool install --reinstall {self.computer.repo.parent}/another", calls)

    def test_an_update_that_cannot_be_done_changes_nothing(self):
        commit = self.with_repos()
        commit("ian-stack", {"new": "1"})
        commit("another", {"code": "2", "extra": "theirs"})
        another = self.computer.repo.parent / "another"
        git = lambda *args: subprocess.run(["git", "-C", another, *args], env=self.computer.env, check=True)
        before, calls = self.computer.everything(), self.changing()
        for change, why in (
            (lambda: (another / "extra").write_text("mine"), "'extra' would be overwritten"),
            (lambda: (another / "extra").unlink() or (another / "code").write_text("mine"), f"{another} has changes that aren't committed."),
            (lambda: git("commit", "-qam", "mine"), f"{another} and its remote each have commits"),
            (lambda: git("checkout", "-q", "--detach"), f"{another} can't be updated"),
        ):
            change()
            done = self.computer.install("--update")
            self.assertEqual(done.returncode, 1)
            self.assertIn(why, done.stderr)
            self.assertFalse((self.computer.repo / "new").exists())
            self.assertEqual((self.computer.everything(), self.changing()), (before, calls))

    def test_an_update_brings_an_add_on_that_only_the_newest_version_has(self):
        commit = self.with_repos()
        commit("ian-stack", {"add-ons/hello/add-on.toml": 'page = "page.md"\ntool = "another"', "add-ons/hello/page.md": "Hello."})
        commit("another", {"code": "2"})
        before, calls = self.computer.everything(), self.changing()

        self.computer.config("mine", "hello", "nowhere")
        github = self.computer.state / "github"
        for change, why in (
            (lambda: None, "there is no add-on nowhere"),
            (lambda: github.rename(github.with_name("away")), f"{self.computer.repo} can't be updated"),
        ):
            change()
            done = self.computer.install("mine", "--update")
            self.assertEqual(done.returncode, 1)
            self.assertIn(why, done.stderr)
            self.assertFalse((self.computer.repo / "add-ons/hello").exists())
            self.assertEqual((self.computer.everything(), self.changing()), (before, calls))
        github.with_name("away").rename(github)

        self.computer.config("mine", "hello")
        self.works(self.computer.install("mine", "--update"))
        self.assertIn("Hello.", self.computer.text(".config/t3-setups/ian-stack.md"))
        self.assertEqual(self.computer.text("code/another/code"), "2")

    def test_an_update_moves_t3_to_the_newest_of_its_channel(self):
        commit = self.with_repos()
        commit("my-config", {"add-ons.txt": "t3\n", "add-ons/t3/add-on.toml": '[t3]\nversion = "stable"'})
        self.works(self.computer.install("--update"))
        self.assertEqual((self.computer.state / "t3-version").read_text(), "0.2.0")

    def test_an_update_pulls_a_config_in_a_folder_of_its_repo(self):
        commit = self.with_repos()
        commit("dots", {"stack/add-ons.txt": "chat-title\ncontext-layer\n"})
        dots = self.computer.home / "dots"
        subprocess.run(["git", "clone", "-q", "https://github.com/IanStacked/dots.git", dots], env=self.computer.env, check=True)
        self.works(self.computer.install("dots/stack"))
        commit("dots", {"stack/add-ons.txt": "clean-slate\n"})
        self.assertIn(f"{dots}: 1 new commit\n", self.computer.install("--update").stdout)
        self.assertIn("clean-slate:", self.computer.install("--check").stdout)

    # A computer with nothing on it

    def bootstrap(self, *args):
        return subprocess.run(["sh", "-s", "--", *args], env=self.computer.env, cwd=self.computer.home, capture_output=True,
                              text=True, input=(REPO / "bootstrap.sh").read_text())  # fmt: skip

    def nothing_yet(self):
        """No t3, no uv and no repos, but what gives them."""
        commit = self.computer.github()
        commit("ian-stack", tree=self.computer.repo)
        shutil.rmtree(self.computer.repo)
        for program in ("t3", "uv"):
            (self.computer.programs / program).unlink()
        curl = self.computer.programs / "curl"
        stand_in = self.computer.programs.parent / "stand-in"
        stand_in.symlink_to(REPO / "tests/stand-in")
        curl.write_text(f"""#!/bin/sh
echo "curl $*" >> "$STATE/calls"
case "$2" in *t3.codes*) name=t3 ;; *) name=uv ;; esac
echo "mkdir -p $HOME/.local/bin; ln -s {stand_in} $HOME/.local/bin/$name"
""")
        curl.chmod(0o755)
        gh = self.computer.programs / "gh"
        gh.unlink()
        gh.write_text('#!/bin/sh\n[ "$1" = auth ] && [ ! -e "$STATE/signed-out" ] || [ "$1" = repo ] && '
                      '{ [ "$1" = auth ] || exec git clone "https://github.com/$3.git" "$4"; }\n')  # fmt: skip
        gh.chmod(0o755)
        return commit

    def test_one_command_on_a_new_computer(self):
        self.nothing_yet()
        done = self.bootstrap()
        self.works(done)
        self.assertEqual(self.computer.text("my-config/add-ons.txt"), (REPO / "configs/starter/add-ons.txt").read_text())
        self.assertIn("claudeAgent", self.computer.setups())
        self.assertNotIn("gh auth login", done.stdout)  # only what the base needs
        self.computer.put("my-config/add-ons.txt", "clean-slate\n")
        self.works(self.bootstrap())  # again: what is the person's stays, and nothing is installed twice
        self.assertEqual(self.computer.text("my-config/add-ons.txt"), "clean-slate\n")
        self.assertEqual(len([call for call in self.computer.calls() if call.startswith("curl")]), 2)

    def test_one_command_with_a_config_of_your_own(self):
        commit = self.nothing_yet()
        commit("my-config", {"add-ons.txt": "another\n", "add-ons/another/add-on.toml": 'tool = "another"\n[t3]\nversion = "nightly"'})
        commit("another", {"code": "1"})
        (self.computer.state / "signed-out").touch()
        self.assertIn("gh auth login", self.bootstrap("IanStacked/my-config").stderr)
        self.assertEqual(self.computer.calls(), [])
        (self.computer.state / "signed-out").unlink()
        self.works(self.bootstrap("IanStacked/my-config"))
        self.assertEqual({folder.name for folder in self.computer.repo.parent.iterdir()}, {"ian-stack", "my-config", "another"})
        self.assertIn("nightly", (self.computer.state / "t3-version").read_text())

    def test_one_command_says_what_is_missing_before_it_changes_anything(self):
        self.nothing_yet()
        for program in ("git", "rsync", "gh"):
            (self.computer.programs / program).rename(self.computer.state / program)
        self.assertIn("then run this again: git rsync gh\n", self.bootstrap("IanStacked/my-config").stderr)
        self.assertIn("then run this again: git rsync\n", self.bootstrap().stderr)
        self.assertEqual(self.computer.calls(), [])
        for program in ("git", "rsync"):
            (self.computer.state / program).rename(self.computer.programs / program)
        self.computer.put("ian-stack/installed.json", "{}")  # installed from a repo in another folder
        self.assertIn("already on this computer", self.bootstrap().stderr)
        self.assertFalse(self.computer.repo.exists())

    # A config that is wrong

    def test_a_wrong_config_changes_nothing(self):
        self.works(self.computer.install("all"))
        add = self.computer.add_on
        wrong = {
            ("nothing-here",): "there is no add-on nothing-here",
            ("misspelled",): "misspelled: an add-on.toml can't say pagee",
            ("chat-title",): "chat-title needs context-layer",
            ("intake", "phone", "same-file"): "phone and same-file both provide",
            ("context-layer", "two-messages"): "both provide the command that runs with each message",
            ("no-link",): "no-link can't be used",
            ("no-link-in-a-tool", "intake"): "no-link-in-a-tool can't be used",
            ("no-service",): "The service nope.service needs a file",
            ("two-versions", "same-version"): "both provide T3 Code's version",
            ("own-entries", "same-place"): "own-entries and same-place both provide what goes in the place of codex",
            ("no-restart",): "The service nope.service needs a file",
        }
        add("misspelled", 'pagee = "page.md"')
        add("same-file", '[links]\n"~/.config/intake/phone" = "add-on.toml"')
        add("two-messages", 'message = "true"')
        add("no-link", '[links]\n"{home}/x" = "nope"')
        add("no-link-in-a-tool", '[links]\n"{home}/x" = "{tools}/intake/nope"')
        add("no-service", 'services = ["nope.service"]')
        add("two-versions", '[t3]\nversion = "stable"')
        add("same-version", '[t3]\nversion = "nightly"')
        add("same-place", '[setups.x]\ninstead_of = "codex"')
        add("no-restart", 'restart = ["nope.service"]')
        for name, says in {  # these only have to end before anything is in place, and name the add-on
            "broken": "page = ",
            "no-page": 'page = "page.md"',
            "no-page-elsewhere": 'page = "{home}/pages/mine.md"',
            "no-file": '[files]\n"{home}/x" = "nope"',
            "no-starter": '[starters]\n"{home}/x" = "nope"',
            "no-command": "install = []",
            "misspelled-service": '[services.x]\ncommand = ["x"]\nrestrat = true',
            "a-date": "[claude]\nsince = 2026-12-24",
            "flags-in-a-list": 'claude_flags = ["--verbose"]',
            "endless": "[setups.x]\nlike = 'ian-stack-gemini'\nconfig.size = inf",
            "t3-misspelled": '[t3]\nverzion = "stable"',
            "t3-no-version": '[t3]\nversion = "newest"',
            "t3-no-theme": '[t3]\ntheme = "nope.json"',
            "t3-setups": "[t3.settings]\nproviderInstances = {}",
            "unlike": '[setups.x]\nlike = "nothing"',
            "no-driver": '[setups.x]\ndisplayName = "x"',
        }.items():
            add(name, says)
            wrong[name,] = name
        for add_ons, why in wrong.items():
            with self.subTest(add_ons):
                self.computer.config("wrong", "clean-slate", *add_ons)
                before, record, calls = self.computer.everything(), self.computer.record.read_text(), self.computer.calls()
                done = self.computer.install("wrong")
                self.assertEqual(done.returncode, 1)
                self.assertIn(why, done.stderr)
                self.assertIn("Nothing was put in place or taken away.", done.stderr)
                self.assertEqual(self.computer.everything(), before)
                self.assertEqual(self.computer.record.read_text(), record)
                self.assertEqual(self.computer.calls(), calls)

    def test_a_mistake_that_shows_once_a_tool_is_fetched_changes_nothing(self):
        self.computer.add_on("no-page", 'repo = "another"\npage = "{code}/another/mine.md"')
        self.computer.config("wrong", "no-page")
        before = self.computer.everything()
        done = self.computer.install("wrong")
        self.assertIn("no-page can't be used", done.stderr)
        self.assertEqual(self.computer.everything(), before)
        self.assertFalse(self.computer.record.exists())
        self.assertEqual([call.split()[:3] for call in self.changing()], [["git", "clone", "https://github.com/IanStacked/another.git"]])

    def test_which_config(self):
        self.assertIn("There is no config mine", self.computer.install("mine").stderr)
        self.computer.config("mine", "backups")
        self.assertIn("Which config?", self.computer.install().stderr)
        self.assertFalse(self.computer.record.exists())
        self.works(self.computer.install("mine"))
        self.works(self.computer.install())  # the same one again
        self.assertEqual(self.computer.running(), ["backups-send.timer", "backups.timer"])

    def test_settings_that_cannot_be_read_change_nothing(self):
        self.computer.settings.parent.mkdir(parents=True)
        self.computer.settings.write_text("{ half")
        before = self.computer.everything()
        self.assertNotEqual(self.computer.install("all").returncode, 0)
        self.assertEqual(self.computer.everything(), before)

    def test_a_missing_program_changes_nothing(self):
        for program in ("t3", "rsync"):  # one for the base, and one for an add-on
            with self.subTest(program):
                self.computer = self.new()
                (self.computer.programs / program).unlink()
                before = self.computer.everything()
                self.assertIn(f"Install these first: {program}.", self.computer.install("all").stderr)
                self.assertEqual(self.computer.everything(), before)

    def test_claude_and_codex_are_each_optional(self):
        for there in ((), ("claude",), ("codex",)):
            with self.subTest(there):
                self.computer = self.new()
                for program in there:
                    (self.computer.programs / program).symlink_to(self.computer.programs / "t3")
                self.works(self.computer.install("all"))

    # Checking

    def test_check_tells_what_is_not_in_place_and_changes_nothing(self):
        self.computer.add_on("tick", '[services.tick]\ncommand = ["/bin/true"]')
        self.computer.config("all", *ALL, "tick")
        self.works(self.computer.install("all"))
        self.works(self.computer.install("--check"))
        (self.computer.home / ".config/shared-memory/add-ons/chat-title").unlink()
        self.computer.put(".config/t3-setups/ian-stack.md", "something else")
        (self.computer.state / "active/tick.service").unlink()
        self.computer.config("all", *(name for name in ALL if name != "phone"), "tick")
        before, changing = self.computer.everything(), self.changing()
        done = self.computer.install("--check")
        self.assertEqual(done.returncode, 1)
        for line in (
            "NOT YET Chats start with what is on the list", "NOT YET context-layer", "NOT YET chat-title", "NOT YET tick",
            "NOT YET What came off the list is gone", "ok      backups-late", "ok      intake",
        ):  # fmt: skip
            self.assertIn(line, done.stdout)
        self.assertEqual((self.computer.everything(), self.changing()), (before, changing))


def comparable(everything):
    """Without the copies of earlier settings, and with T3 Code's settings as what they say, because their order means nothing."""
    settings = ".t3/userdata/settings.json"
    found = {place: what for place, what in everything.items() if ".before-ian-stack-" not in place}
    said = json.loads(everything[settings][1]) if settings in everything else {}
    return {**found, settings: {"providerInstances": {}, **said}}


if __name__ == "__main__":
    unittest.main()
