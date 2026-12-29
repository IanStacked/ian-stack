import contextlib
import io
import json
import re
import sqlite3
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path

from agent_trace import SHOWN, P, covered, main, mask

NOW = time.time()


def utc(at):
    return datetime.fromtimestamp(NOW + at, UTC).isoformat()


class Masking(unittest.TestCase):
    def test_hides_what_looks_like_a_secret(self):
        key, dashes = "abcDEF123456" * 3, "-" * 5  # put together here, so no file holds something shaped like a key
        for text in [
            f"curl -H 'Authorization: Bearer {key}'",
            f"curl -H 'authorization: basic {key}'",
            f"curl -H 'X-Api-Key: {key}'",
            f"curl -u me:{key} site",
            f"git clone https://me:{key}@host/repo",
            f"GITHUB_TOKEN={key} gh",
            f'export DB_PASS="{key} more"',
            f'export PASSWORD="$x{key}"'.replace("$x", "x$"),
            f"PASSWORD='{key}",
            f"login --password {key}",
            f"login --api-key '{key}'",
            json.dumps({"input": json.dumps({"client_secret": key})}),
            json.dumps({"accessToken": f'a"{key}'}),
            *(f"echo {start}{key}" for start in ("sk-ant-", "ghp_", "github_pat_", "sk_live_", "xoxb-", "AIza")),
            f"echo eyJhbGciOi.{key}.{key}",
            f"echo '{dashes}BEGIN RSA PRIVATE KEY{dashes}\n{key}\n{dashes}END RSA PRIVATE KEY{dashes}'",
            f"echo '{dashes}BEGIN PRIVATE KEY{dashes}\n{key}",
        ]:
            with self.subTest(text=text):
                self.assertNotIn(key, mask(text))
                self.assertIn("[hidden]", mask(text))

    def test_leaves_the_rest_readable(self):
        dashes = "-" * 5
        for text in [
            'curl -H "Authorization: Bearer $TOKEN"',
            "GITHUB_TOKEN=$(gh auth token) make",
            'login --password "$PASSWORD"',
            'token = os.environ["TOKEN"]',
            "first_pass=3 max_tokens=4096",
            "grep -rn 'token: ' src; rm -rf build; git commit -am done",
            'grep -rn "token=" src\npytest -q\ngit push',
            "grep 'token:'; echo 'done'",
            'grep "token="|wc -l; echo "done"',
            json.dumps({"q": 'grep "token=" src\ngit commit -m "done"'}),
            f"grep -r -- '{dashes}BEGIN PRIVATE KEY' .; git push",
            f"grep -r -- '{dashes}BEGIN PRIVATE KEY{dashes}' /a/long/path/to/some/folder; git push",
            f"grep -r '{dashes}BEGIN PRIVATE KEY{dashes}'\n/a/long/path/to/some/tool\ngit push",
            "login --password\ngit push",
            "TOKEN=\ngit push",
            "TOKEN= make",
            "git log --oneline 4d1d258b2f8d81c3f689a456619529cc32f9274e",
            "cat token.py secrets.md && git -C /a/b status",
        ]:
            with self.subTest(text=text):
                self.assertEqual(mask(text), text)

    def test_a_private_key_with_its_end_is_hidden_however_it_is_written(self):
        begin, end = (f"{'-' * 5}{word} RSA PRIVATE KEY{'-' * 5}" for word in ("BEGIN", "END"))
        lines = ["Proc-Type: 4,ENCRYPTED", "abcDEF123456" * 5, "short="]
        key = "\n".join([begin, *lines, end])
        inside = json.dumps({"private": key})
        for text in (
            key,
            "".join([begin, *lines, end]),
            repr([begin, *lines, end]),
            inside,
            json.dumps({"file": inside}),  # a key in JSON in a tool's input
            json.dumps({"file": json.dumps({"deeper": inside})}),
        ):
            with self.subTest(text=text):
                shown = mask(f"{text}; git push")
                for line in lines:
                    self.assertNotIn(line, shown)
                self.assertTrue(shown.endswith("; git push"))
                # Cut off before its END, the long lines still go.
                self.assertNotIn(lines[1], mask(text[: text.index(end)]))

    def test_a_mask_leaves_the_steps_after_it(self):
        dashes, line = "-" * 5, "abcDEF123456" * 5
        for before, after in [
            (f"cat > k <<E\n{dashes}BEGIN PRIVATE KEY{dashes}\n{line}\n{line}", "\nE\ngit push"),
            (f"echo '{dashes}BEGIN PRIVATE KEY{dashes}\\\\\\n{line}'", "\n/a/long/path/to/some/tool"),
            (f"echo '{dashes}BEGIN PRIVATE KEY{dashes}\n{line}\nabcD=\n{dashes}END PRIVATE KEY{dashes}'", "; git push"),
            (f"PASSWORD='{line}", "\ngit commit -m 'done'"),
            (f'PASSWORD="{line}', '\ngit commit -m "done"'),
            (f"PASSWORD='a\"{line}'", "; git push"),
            (f'PASSWORD=")&{line}"', "; git push"),
        ]:
            with self.subTest(before=before):
                shown = mask(before + after)
                self.assertNotIn(line, shown)
                self.assertNotIn("abcD=", shown)
                self.assertTrue(shown.endswith(after), shown)

    def test_long_text_does_not_hang_it(self):
        start, dashes = time.time(), "-" * 5
        for piece in ("a", "a-", "token=a.", "://a:", "--a", "token ", "Bearer a ", "token=\"|", dashes + "BEGIN PRIVATE KEY" + dashes + " \n"):
            mask(piece * (30_000 // len(piece)))
        self.assertLess(time.time() - start, 1)


class Reader(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.t3, self.leave_out = self.folder / "t3.db", self.folder / "leave-out"
        self.setups(usual={"driver": "claudeAgent"}, other={"driver": "codex"})
        self.t = sqlite3.connect(self.t3, isolation_level=None)
        self.addCleanup(self.t.close)
        self.t.executescript(f"""
            CREATE TABLE {P}threads(thread_id,project_id,deleted_at,title);
            CREATE TABLE projection_projects(project_id,workspace_root);
            INSERT INTO projection_projects VALUES ('p','/projects/shop');
            CREATE TABLE {P}runs(thread_id,run_id,provider_instance_id,ordinal,status,requested_at,completed_at,payload_json);
            CREATE TABLE {P}provider_threads(driver,provider_instance_id);
            CREATE TABLE {P}run_attempts(attempt_id,run_id);
            CREATE TABLE {P}provider_turns(run_attempt_id,payload_json);
            CREATE TABLE {P}checkpoints(checkpoint_id,run_id,status,payload_json);
            CREATE TABLE {P}turn_items(thread_id,run_id,ordinal,type,status,updated_at,payload_json);
        """)

    def setups(self, **known):
        (self.folder / "settings.json").write_text(json.dumps({"providerInstances": known}))

    def run_(self, tid, start=-100, end=-50, setup="usual", turn=1, status="completed"):
        if turn == 1:
            self.t.execute(f"INSERT INTO {P}threads VALUES (?,'p',NULL,?)", (tid, f"Name of {tid}"))
        self.t.execute(
            f"INSERT INTO {P}runs VALUES (?,?,?,?,?,?,?,?)",
            (tid, f"{tid}{turn}", setup, turn, status, utc(start), end and utc(end),
             json.dumps({"modelSelection": {"model": "model"}})),
        )  # fmt: skip

    def item(self, tid, start, end, kind="command_execution", turn=1, status="completed", **fields):
        payload = {"startedAt": utc(start), "completedAt": end and utc(end), "output": "PRIVATE", **fields}
        self.t.execute(
            f"INSERT INTO {P}turn_items VALUES (?,?,1,?,?,?,?)",
            (tid, f"{tid}{turn}", kind, status, utc(start), json.dumps(payload)),
        )

    def files(self, tid, *turns):
        """What T3 saw change in each turn. None is a snapshot it could not take."""
        self.t.execute(f"INSERT INTO {P}checkpoints VALUES (?,NULL,'ready','{{}}')", (f"{tid}-0",))
        for n, paths in enumerate(turns, 1):
            payload = {"parentCheckpointId": f"{tid}-{n - 1}", "files": [{"path": p} for p in paths or []]}
            self.t.execute(
                f"INSERT INTO {P}checkpoints VALUES (?,?,?,?)",
                (f"{tid}-{n}", f"{tid}{n}", "missing" if paths is None else "ready", json.dumps(payload)),
            )

    def used(self, tid, turn=1, status="complete", subagents=False, **counts):
        """One attempt at a turn, with what T3 counted for it."""
        usage = {"usageStatus": status, "hasSubagents": subagents, **counts}
        attempt = self.t.execute(f"SELECT count(*) FROM {P}run_attempts").fetchone()[0]
        self.t.execute(f"INSERT INTO {P}run_attempts VALUES (?,?)", (attempt, f"{tid}{turn}"))
        self.t.execute(f"INSERT INTO {P}provider_turns VALUES (?,?)", (attempt, json.dumps({"turnTokenUsage": usage})))

    def out(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()) as err:
            main(args, self.t3, self.leave_out)
        self.note = err.getvalue()
        return out.getvalue()

    def json(self, *args):
        return [json.loads(line) for line in self.out(*args, "--json").splitlines()]

    def names(self):
        return {line["name"].removeprefix("Name of ") for line in self.json() if line["line"] == "chat"}

    def test_left_out_chats_stay_out_before_their_activity_is_read(self):
        self.setups(usual={"driver": "claudeAgent"}, other={"driver": "codex"}, plain={"driver": "codex"})
        self.leave_out.write_text("# mine\nt3:plain\n")
        for tid, setup in (("private", "plain"), ("mixed", "usual"), ("unknown", None), ("removed", "no longer there"), ("gone", "usual")):
            self.run_(tid, setup=setup)
            self.item(tid, -90, -80, input="ls")
            self.used(tid)
        self.run_("mixed", setup="plain", turn=2)
        self.t.execute(f"UPDATE {P}threads SET deleted_at='then' WHERE thread_id='gone'")
        # Reading any of these would now fail.
        self.t.execute(f"UPDATE {P}turn_items SET payload_json='!'")
        self.t.execute(f"UPDATE {P}runs SET payload_json='!'")
        self.t.execute(f"UPDATE {P}provider_turns SET payload_json='!'")
        self.run_("ours")
        self.run_("ours too", setup="other")
        self.assertEqual(self.names(), {"ours", "ours too"})
        for tid in ("private", "mixed", "removed", "gone"):
            with self.assertRaises(SystemExit):
                self.out(tid)

    def test_a_folder_that_is_left_out_leaves_out_the_setups_that_keep_themselves_there(self):
        own = {"driver": "claudeAgent", "config": {"homePath": str(self.folder / "work/claude")}}
        self.setups(usual={"driver": "claudeAgent"}, own=own, other={"driver": "codex"})
        for setup in ("usual", "own", "other"):
            self.run_(setup, setup=setup)
        for line, read in (
            ("", {"usual", "own", "other"}),
            (str(self.folder / "work/claude"), {"usual", "other"}),
            (str(self.folder / "work"), {"usual", "other"}),
            (str(self.folder / "work/claude/projects"), {"usual", "other"}),
            ("~/.claude", {"own", "other"}),
        ):
            with self.subTest(line):
                self.leave_out.write_text(line + "\n")
                self.assertEqual(self.names(), read)

    def test_nothing_is_read_when_it_is_not_known_what_to_leave_out(self):
        self.run_("chat")
        self.leave_out.mkdir()
        with self.assertRaises(OSError):
            self.out()
        self.leave_out.rmdir()
        self.assertEqual(self.names(), {"chat"})
        (self.folder / "settings.json").write_text("{")
        with self.assertRaises(ValueError):
            self.out()

    def test_a_setup_t3_has_by_itself_is_read_without_being_in_the_settings(self):
        self.t.executemany(f"INSERT INTO {P}provider_threads VALUES (?,?)", [("codex", "codex"), ("claudeAgent", "removed")])
        self.run_("chat", setup="codex")
        self.run_("private", setup="removed")
        self.setups()
        self.assertEqual(self.names(), {"chat"})
        (self.folder / "settings.json").unlink()
        self.assertEqual(self.names(), {"chat"})
        self.leave_out.write_text("t3:codex\n")
        self.assertEqual(self.names(), set())

    def test_leaving_out_the_folder_t3_is_in_leaves_out_everything(self):
        self.run_("chat")
        for folder in (self.folder, self.folder.parent, self.t3):
            self.leave_out.write_text(f"{folder}\n")
            self.assertEqual(self.names(), set())

    def test_a_chat_that_names_a_private_one_does_not_show_its_name(self):
        self.run_("ours")
        self.run_("private-thread", setup="gone")
        title = 'About "my" secret plan'
        self.t.execute(f"UPDATE {P}threads SET title=? WHERE thread_id='private-thread'", (title,))
        self.item("ours", -90, -89, kind="subagent", title="Its first title", childThreadId="private-thread")
        self.item("ours", -88, -87, kind="dynamic_tool", toolName="delegate_task", input={"title": "Its first title", "role": "review"})
        self.item("ours", -86, -85, kind="dynamic_tool", toolName="t3_thread_read", input={"threadId": "private-thread"})
        self.item("ours", -84, -83, kind="dynamic_tool", toolName="search", input={"query": title})
        self.item("ours", -82, -81, input=f"grep -r '{title}' private-thread.txt; ls")
        for shown in (self.out("ours"), self.out("ours", "--json"), *(self.out("ours", str(n)) for n in range(1, 6))):
            for name in ("first title", "private-thread", "secret plan"):
                self.assertNotIn(name, shown)
        self.assertIn("grep -r '[hidden]' [hidden].txt; ls", self.out("ours"))
        self.assertIn('"role": "review"', self.out("ours"))

    def test_actions(self):
        self.run_("chat")
        long = "echo start\n" + "x" * SHOWN + " end"
        self.item("chat", -90, -80, input=long)
        self.item("chat", -85, -75, input="TOKEN=abcdef make", exitCode=2)
        self.item("chat", -70, None, kind="dynamic_tool", toolName="delegate_task", status="running",
                  input={"title": "Look", "task": "PRIVATE", "more": [{"prompt": "PRIVATE"}]})  # fmt: skip
        self.item("chat", -60, -10, kind="subagent", title="Look", prompt="PRIVATE", childThreadId="child")
        self.item("chat", -55, -54, kind="file_change", fileName="a.py", operation="edit", diffStr="PRIVATE")
        for kind in ("assistant_message", "user_message", "reasoning", "notification"):
            self.item("chat", -52, -51, kind=kind, text="PRIVATE", summary="PRIVATE")
        self.run_("child", -60, -10)
        lines = self.json("chat")
        done = [x for x in lines if x["line"] == "action"]
        self.assertEqual([x["n"] for x in done], [1, 2, 3, 4, 5])
        self.assertEqual([x["ms"] for x in done], [10000, 10000, None, 50000, 1000])
        # 15 seconds of overlapping commands, and the part of the other agent's work inside the turn.
        self.assertEqual(lines[1]["tools_ms"], 25000)
        self.assertEqual(done[0]["input"], long)
        child = json.loads(done[3]["input"])["id"]
        self.assertIn("Name of child", self.out(child))
        whole = self.out("chat")
        self.assertIn("more characters)", whole)
        self.assertRegex(whole, r"exit 2 +7 printed +\$ TOKEN=\[hidden\] make")
        self.assertRegex(whole, r"time not recorded +running")
        self.assertIn(long, self.out("chat", "1"))
        self.assertEqual([x["printed"] for x in done], [7, 7, None, None, None])
        self.assertIn("7 printed", whole)
        for text in (whole, self.out("chat", "--json"), *(self.out("chat", str(n)) for n in range(1, 6))):
            self.assertNotIn("PRIVATE", text)
            self.assertNotIn("abcdef", text)

    def test_tokens_and_files_of_a_chat(self):
        self.run_("chat", -90, -80)
        self.used("chat", inputTokens=1_000_000, cachedInputTokens=900_000, outputTokens=5_000)
        self.used("chat", inputTokens=200_000, cachedInputTokens=150_000, outputTokens=1_000)  # a second attempt
        self.run_("chat", -40, -30, turn=2)
        self.used("chat", 2, inputTokens=50_000, cachedInputTokens=0, outputTokens=500,
                  otherUsage={"inputTokens": 7_000, "outputTokens": 300})  # fmt: skip
        self.files("chat", ["a", "b"], ["b", "c"])
        chat, first, second = self.json("chat")
        self.assertEqual(first["tokens"], {"total": 1_206_000, "reread": 1_050_000, "new": 150_000, "written": 6_000,
                                           "other": None, "complete": True})  # fmt: skip
        self.assertEqual(second["tokens"]["total"], 57_800)
        self.assertEqual(chat["tokens"], {"total": 1_263_800, "reread": 1_050_000, "new": 200_000, "written": 6_500,
                                          "other": 7_300, "complete": True})  # fmt: skip
        self.assertEqual([(x["request"], x["files_changed"], x["ms"]) for x in (first, second)], [(1, 2, 10000), (2, 2, 10000)])
        self.assertEqual((chat["project"], chat["requests"], chat["files_changed"], chat["work_ms"]), ("shop", 2, 3, 20000))
        whole = self.out("chat")
        self.assertIn("\ntokens: 1.3M (1.1M re-read, 200k new, 6k written, 7k other)\n", whole)
        self.assertIn("model, tokens: 1.2M (1.1M re-read, 150k new, 6k written)\n", whole)
        self.assertRegex(self.out(), r" 1\.3M +3 ")

    def test_a_count_that_leaves_something_out_says_so(self):
        counts = {"inputTokens": 1000, "cachedInputTokens": 800, "outputTokens": 10}
        none = {"inputTokens": 0, "outputTokens": 0}
        for name, turns, total, complete in [
            ("whole", [counts], 1010, True),
            ("cut short", [{**counts, "status": "partial"}], 1010, False),
            ("agents inside not counted", [{**counts, "subagents": True}], 1010, False),
            ("agents inside counted", [{**counts, "subagents": True, "otherUsage": none}], 1010, True),
            ("split unknown", [{**counts, "cachedInputTokens": None}], 1010, True),
            ("one turn unknown", [counts, {"status": "unavailable"}], 1010, False),
            ("one turn without a record", [counts, None], 1010, False),
            ("nothing used", [{**counts, **none, "cachedInputTokens": 0}], 0, True),
            ("nothing known", [{"status": "unavailable"}], None, None),
        ]:
            with self.subTest(name):
                for n, usage in enumerate(turns, 1):
                    self.run_(name, turn=n)
                    if usage:
                        self.used(name, n, **usage)
                tokens = self.json(name)[0]["tokens"]
                self.assertEqual(tokens and (tokens["total"], tokens["complete"]), total if total is None else (total, complete))
                shown = "not recorded" if total is None else f"{'1k' if total else 0}{'' if complete else '+'} ("
                self.assertIn(f"\ntokens: {shown}", self.out(name))

    def test_agents_in_threads_of_their_own_are_left_out_and_it_says_so(self):
        counts = {"inputTokens": 1000, "cachedInputTokens": 800, "outputTokens": 10}
        inside = {"subagents": True, "otherUsage": {"inputTokens": 500, "outputTokens": 0}}
        for name, origin, more, total, complete in [
            ("own thread", "app_owned", {}, 1010, False),
            ("inside the turn", "provider_native", inside, 1510, True),
        ]:
            with self.subTest(name):
                self.run_(name)
                self.used(name, **counts, **more)
                self.item(name, -90, -80, kind="subagent", origin=origin, childThreadId=f"{name} child")
                self.run_(f"{name} child")
                self.used(f"{name} child", **counts)
                work, turn, *_ = self.json(name)
                for line in (work, turn):
                    self.assertEqual((line["tokens"]["total"], line["tokens"]["complete"]), (total, complete))
                mark = r"\+" if not complete else ""
                self.assertEqual(len(re.findall(rf"tokens: \dk{mark} \(", self.out(name))), 2)
                self.assertRegex(self.out(), rf" \dk{mark} +\? +Name of {name}\n")

    def test_the_list_picks_by_time_and_project(self):
        self.run_("old", -90000, -89000)
        self.run_("new", -90000, -89000)
        self.run_("new", -50, None, turn=2, status="running")
        self.files("new", ["a"], None)
        listed = self.out()
        self.assertNotIn("Name of old", listed)
        self.assertRegex(listed, r"shop +2 requests +17m [34]\ds +\? +\? +Name of new")
        self.assertIn("Name of old", self.out("--hours", "48", "--project", "shop"))
        self.assertIn("Nothing in the last 24 hours", self.out("--project", "bread"))

    def test_long_folder_names_are_short_only_in_the_readable_view(self):
        self.run_("chat")
        path = f"/tmp/{'folder-' * 6}/scratchpad/{'file-' * 9}.py"
        self.item("chat", -90, -80, input=f"cat {path}")
        self.assertIn(f"$ cat /tmp/…/scratchpad/{'file-' * 9}.py", self.out("chat"))
        self.assertIn(path, self.out("chat", "1"))
        self.assertIn(path, self.out("chat", "--json"))

    def test_says_when_the_records_begin_later(self):
        self.run_("chat", -7200, -7100)
        for hours, says in (("1", False), ("3", True)):
            self.json("--hours", hours)
            self.assertEqual("records here begin" in self.note, says)

    def test_ids(self):
        for n in range(20):  # more than the 16 first characters there are
            self.run_(f"chat {n}")
        ids = re.findall(r"^[0-9a-f]{6}", self.out(), re.M)
        self.assertEqual(len(ids), 20)
        first = next(i[0] for i in ids if sum(j[0] == i[0] for j in ids) > 1)
        with self.assertRaisesRegex(SystemExit, f"{first} matches"):
            self.out(first)
        with self.assertRaisesRegex(SystemExit, "No chat here"):
            self.out("zzz")
        with self.assertRaisesRegex(SystemExit, "no command or tool call 7"):
            self.out(ids[0], "7")

    def test_overlapping_time_counts_once(self):
        self.assertEqual(covered([(0, 4), (1, 2), (3, 6), (8, 9)]), 7000)
        self.assertEqual(covered([]), 0)
