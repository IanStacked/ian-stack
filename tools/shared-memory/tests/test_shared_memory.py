"""End to end on made-up chats: every test fills a folder through the command line and reads the files."""
import contextlib
import io
import json
import os
import sqlite3
import time
import uuid

import pytest

from shared_memory import cli

NOW = int(time.time()) - 5 * 86400
BRIEF = "You check the ovens each morning and write down what you find, one line for each oven, "
P = "orchestration_v2_projection_"


def stamp(at):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at))


class World:
    def __init__(self, tmp, monkeypatch, capsys):
        self.tmp, self.chats, self.folder, self.capsys = tmp, tmp / "profile" / "projects", tmp / "data/chats", capsys
        self.t3 = tmp / "t3" / "statev2.sqlite"
        self.new = False                            # else the folder is one filled before folders had a start
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp / "config"))

    def say(self, chat, at, kind, content, sub=None, **more):
        folder = self.chats / "-made-up" / (f"{chat}/subagents" if sub else "")
        folder.mkdir(parents=True, exist_ok=True)
        message = {"role": kind, "content": content, **({"model": "model-a"} if kind == "assistant" else {})}
        line = {"type": kind, "uuid": str(uuid.uuid4()), "timestamp": stamp(at), "cwd": "/code/bakery",
                "message": message, **more}
        with open(folder / f"{sub or chat}.jsonl", "a") as f:
            f.write(json.dumps(line, separators=(",", ":")) + "\n")

    def person(self, chat, at, text, **more):
        self.say(chat, at, "user", text, origin={"kind": "human"}, **more)

    def agent(self, chat, at, text, **more):
        self.say(chat, at, "assistant", [{"type": "text", "text": text}], **more)

    def queued(self, chat, at, prompt, origin="human", mode="prompt"):
        """What reaches a chat while its agent is working."""
        self.say(chat, at, "attachment", "", attachment={"type": "queued_command", "commandMode": mode,
                                                         "prompt": prompt, "origin": {"kind": origin}})

    def runs(self, chat, at, command, printed="", **more):
        use = str(uuid.uuid4())
        self.say(chat, at, "assistant",
                 [{"type": "tool_use", "id": use, "name": "Bash", "input": {"command": command}}], **more)
        self.say(chat, at + 1, "user", [{"type": "tool_result", "tool_use_id": use, "content": printed}], **more)

    def fill(self, *more, fails=False):
        place = self.tmp / "data/read-so-far.db"
        if not self.new and not place.exists():
            place.parent.mkdir(exist_ok=True)
            place.touch(0o600)
            with contextlib.closing(sqlite3.connect(place)) as db:
                db.execute("PRAGMA user_version = 1")
        done = cli.main(["--data", str(self.tmp / "data"), "--chats", str(self.chats), "--t3", str(self.t3), *more,
                         "fill"])
        assert bool(done) == fails
        self.capsys.readouterr()
        return self.all()

    def files(self):
        return sorted(self.folder.iterdir())

    def all(self):
        return "\n".join(f.read_text() for f in self.files())

    def t3_store(self):
        self.t3.parent.mkdir(exist_ok=True)
        db = sqlite3.connect(self.t3)
        db.executescript(f"""
            CREATE TABLE IF NOT EXISTS {P}threads (thread_id, project_id, title, deleted_at, payload_json,
                                                             provider_instance_id);
            CREATE TABLE IF NOT EXISTS {P}runs (run_id, thread_id, provider_instance_id, payload_json);
            CREATE TABLE IF NOT EXISTS {P}turn_items (turn_item_id, thread_id, run_id, type, status, updated_at,
                                                      payload_json);
            CREATE TABLE IF NOT EXISTS projection_projects (project_id, workspace_root);""")
        return db

    def thread(self, thread, title="Rye"):
        with self.t3_store() as db:
            db.execute("INSERT OR IGNORE INTO projection_projects VALUES ('p', '/code/bakery')")
            db.execute(f"INSERT INTO {P}threads VALUES (?, 'p', ?, NULL, ?, NULL)",
                       (thread, title, json.dumps({"worktreePath": None})))

    def item(self, thread, at, kind, model="model-a", profile="main", status="completed", id=None, **item):
        run = f"{thread}:{model}"
        about = {"startedAt": stamp(at), "updatedAt": stamp(at), "createdBy": "user", **item}
        with self.t3_store() as db:
            db.execute(f"INSERT INTO {P}runs VALUES (?, ?, ?, ?)",
                       (run, thread, profile, json.dumps({"modelSelection": {"model": model}})))
            db.execute(f"DELETE FROM {P}turn_items WHERE turn_item_id = ?", (id,))
            db.execute(f"INSERT INTO {P}turn_items VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (id or str(uuid.uuid4()), thread, run, kind, status, stamp(at), json.dumps(about)))


@pytest.fixture
def world(tmp_path, monkeypatch, capsys):
    return World(tmp_path, monkeypatch, capsys)


def test_a_chat_is_one_file_named_by_its_start_with_who_when_and_what_it_made(world):
    world.person("aaaa1111", NOW, "add rye\nto the menu")
    world.say("aaaa1111", NOW, "user", [{"type": "image"}], origin={"kind": "human"})
    world.agent("aaaa1111", NOW + 60, "Adding it.")
    world.runs("aaaa1111", NOW + 120, "git commit -m 'Add rye'", "[main abc1234] Add rye\n 1 file changed")
    world.runs("aaaa1111", NOW + 180, "gh pr create --fill", "https://example.com/pat/bakery/pull/8\n")
    world.fill()
    file, = world.files()
    when = [time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW + s)) for s in (0, 60, 121, 181)]
    assert file.name == time.strftime("%Y-%m-%d_%H%M", time.localtime(NOW)) + "_aaaa1111.txt"
    assert file.read_text() == (
        f"chat aaaa1111\nfolder /code/bakery\n\n=== person, {when[0]}\nadd rye\nto the menu\n"
        f"\n=== person, {when[0]}\n[image]\n\n=== agent (model-a), {when[1]}\nAdding it.\n"
        f"\n=== commit abc1234, {when[2]}\nAdd rye\n"
        f"\n=== pull request, {when[3]}\nhttps://example.com/pat/bakery/pull/8\n")


@pytest.mark.parametrize("command, printed, noted", [
    ("git add -A && git commit -qm 'Bake at noon' && git push -q", "", "=== commit,"),
    ("git commit -qm 'Bake at noon' && git log --oneline -1", "abc1234 Bake at noon", "=== commit abc1234,"),
    ("git commit -qm 'Bake at noon'; git log --oneline -1 origin/main", "abc1234 Older work", "=== commit,"),
    ("git commit -q -F - <<E\nBake at noon\nE\ngit log --oneline -1", "abc1234 Bake at noon", "=== commit abc1234,"),
    ("git -C \"$D\" commit -q -m \"$(cat <<'EOF'\nBake at noon\n\nMore.\nEOF\n)\"", "", "=== commit,"),
    ("bash -lc \"git commit -m 'Bake at noon'\"", "[main abc1234] Bake at noon", "=== commit abc1234,"),
    ("git commit -m 'Bake at noon'", "nothing to commit, working tree clean", None),
    ("git merge --no-commit x", "Bake at noon", None),
    ("grep -r 'git commit' .", "Bake at noon", None),
])
def test_quiet_commits_are_noted_and_commands_that_made_none_are_not(world, command, printed, noted):
    world.person("aaaa1111", NOW, "go")
    world.runs("aaaa1111", NOW + 1, command, printed)
    out = world.fill()
    assert (noted in out and "\nBake at noon\n" in out) if noted else "=== commit" not in out


def test_only_new_text_is_read_and_a_commit_split_between_two_fillings_is_noted(world, monkeypatch):
    world.person("aaaa1111", NOW, "order flour")
    use = [{"type": "tool_use", "id": "use-1", "name": "Bash", "input": {"command": "git commit -m 'Order flour'"}}]
    world.say("aaaa1111", NOW + 9, "assistant", use)
    world.fill()
    transcript = world.chats / "-made-up/aaaa1111.jsonl"
    transcript.write_bytes(b"x" * transcript.stat().st_size)    # reading it again would now lose everything
    world.say("aaaa1111", NOW + 10, "user",
              [{"type": "tool_result", "tool_use_id": "use-1", "content": "[main abc1234] Order flour"}])
    world.person("aaaa1111", NOW + 11, "and yeast")
    out = world.fill()
    assert out.count("order flour") == 1 and "=== commit abc1234" in out and "and yeast" in out
    assert world.fill() == out


def test_a_subagents_commit_counts_for_its_chat_and_its_talk_does_not(world):
    world.person("aaaa1111", NOW, "sweep")
    world.runs("aaaa1111", NOW + 9, "git commit -m x", "[main abc1234] Sweep the floor", sub="agent-1")
    world.person("aaaa1111", NOW + 5, "sweep the floor, agent", sub="agent-1")
    out = world.fill()
    assert "=== commit abc1234" in out and "floor, agent" not in out


def test_a_chat_outlives_its_transcript(world):
    world.person("aaaa1111", NOW, "the marzipan recipe")
    world.fill()
    (world.chats / "-made-up/aaaa1111.jsonl").unlink()
    assert "marzipan" in world.fill()


def test_deleted_chats_do_not_come_back_even_when_they_go_on(world):
    for chat in ("aaaa1111", "bbbb2222", "cccc3333"):
        world.person(chat, NOW, f"hello from {chat}")
    world.fill()
    world.files()[0].unlink()
    world.person("aaaa1111", NOW + 5, "still here")
    out = world.fill()
    assert "aaaa1111" not in out and "still here" not in out and "bbbb2222" in out
    for file in world.files():
        file.unlink()
    world.folder.rmdir()
    world.person("bbbb2222", NOW + 5, "me too")
    world.person("dddd4444", NOW + 5, "a new chat")
    out = world.fill()
    assert "a new chat" in out and len(world.files()) == 1


def test_a_new_folder_keeps_only_what_is_said_from_its_first_filling_on(world):
    world.new = True
    now = int(time.time())
    for chat in ("aaaa1111", "bbbb2222"):
        world.person(chat, NOW, f"old words in {chat}")
    world.say("bbbb2222", NOW, "user", 5)           # not in a form known here, and never opened
    os.utime(world.chats / "-made-up/bbbb2222.jsonl", (NOW, NOW))
    world.thread("t-1")
    world.item("t-1", NOW, "user_message", text="old words in T3")
    assert world.fill() == ""
    world.agent("aaaa1111", now + 60, "a late answer")
    world.item("t-1", now + 60, "assistant_message", text="a late answer in T3")
    assert world.fill() == ""                       # no person has typed since the start
    world.person("aaaa1111", now + 61, "add rye")
    world.item("t-1", now + 61, "user_message", text="add oats")
    world.person("cccc3333", now + 62, "add spelt")
    out = world.fill()
    assert len(world.files()) == 3 and "old words" not in out
    assert all(t in out for t in ("a late answer\n", "a late answer in T3\n", "add rye", "add oats", "add spelt"))
    assert world.fill() == out


def test_a_folder_starts_again_when_what_was_read_so_far_is_deleted(world):
    world.person("aaaa1111", NOW, "add rye")
    out = world.fill()
    for left in (world.tmp / "data").glob("read-so-far.db*"):
        left.unlink()
    world.new = True
    assert world.fill() == out
    world.person("aaaa1111", int(time.time()) + 60, "and oats")
    assert world.fill().count("add rye") == 1 and len(world.files()) == 2


def test_a_left_out_profile_is_not_read(world):
    (world.tmp / "config/shared-memory").mkdir(parents=True)
    (world.tmp / "config/shared-memory/leave-out").write_text(f"# mine\n{world.tmp / 'profile'}\n")
    world.person("aaaa1111", NOW, "private")
    world.thread("t-1")
    world.item("t-1", NOW, "user_message", profile="own", text="private too")
    world.thread("t-2")
    world.item("t-2", NOW, "user_message", profile="other", text="not private")
    world.thread("t-3")
    world.item("t-3", NOW, "user_message", profile="since removed", text="private too")
    (world.t3.parent / "settings.json").write_text(json.dumps({"providerInstances": {
        "own": {"driver": "claudeAgent", "config": {"homePath": str(world.tmp / "profile")}}, "other": {}}}))
    out = world.fill()
    assert "not private" in out and "private too" not in out and len(world.files()) == 1
    world.fill("--chats", str(world.tmp))           # nor when a folder above it is asked for
    assert len(world.files()) == 1


def test_a_t3_setup_is_left_out_by_its_id_and_one_that_shares_its_folder_is_not(world):
    (world.tmp / "config/shared-memory").mkdir(parents=True)
    (world.tmp / "config/shared-memory/leave-out").write_text("t3:bare\n")
    for thread, setup, text in (("t-1", "bare", "test one"), ("t-2", "usual", "add rye"),
                                ("t-3", "since removed", "add oats"), ("t-4", "usual", "add spelt")):
        world.thread(thread)
        world.item(thread, NOW, "user_message", profile=setup, text=text)
    out = world.fill()
    assert "add rye" in out and "add oats" in out and "test one" not in out and len(world.files()) == 3
    world.item("t-4", NOW + 60, "user_message", profile="bare", text="test two")
    world.item("t-4", NOW + 61, "user_message", profile="usual", text="test three")
    assert world.fill() == out                      # once it has run on that setup, nothing more is added
    told = check(world, "--chat", "me", "--folder", "/code/bakery")
    assert "test" not in told


def test_files_and_folder_are_readable_only_by_their_owner(world):
    world.folder.mkdir(parents=True, mode=0o755)
    world.person("aaaa1111", NOW, "hello")
    world.fill()
    assert world.folder.stat().st_mode & 0o777 == 0o700
    for file in [*world.files(), *(world.tmp / "data").glob("read-so-far*")]:
        assert file.stat().st_mode & 0o777 == 0o600


def test_machine_text_is_not_taken_for_a_person(world):
    world.say("aaaa1111", NOW, "user", "<task-notification>done", origin={"kind": "task-notification"})
    world.say("aaaa1111", NOW, "user", "rules", isMeta=True)
    world.say("bbbb2222", NOW, "user", "proof the pretzel", promptSource="sdk", entrypoint="sdk-cli")
    world.agent("bbbb2222", NOW + 1, "Proofed.")
    world.fill()
    assert world.files() == []


def test_what_a_person_types_while_the_agent_works_is_kept_and_what_programs_send_then_is_not(world):
    world.person("aaaa1111", NOW, "start the oven")
    world.queued("aaaa1111", NOW + 60, "no, use the small oven")
    world.queued("aaaa1111", NOW + 61, [{"type": "text", "text": "this one"}, {"type": "image"}])
    world.queued("aaaa1111", NOW + 62, "note from another chat", origin="peer")
    world.queued("aaaa1111", NOW + 63, "a task ended", origin="task-notification", mode="task-notification")
    world.agent("aaaa1111", NOW + 120, "Switched.")
    out = world.fill()
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW + 60))
    assert f"=== person, {when}\nno, use the small oven\n" in out and "this one\n[image]\n" in out
    assert out.count("=== person") == 3 and out.index("small oven") < out.index("Switched.")
    assert "another chat" not in out and "a task ended" not in out


def test_a_chat_a_program_opened_is_kept_only_once_a_person_types_in_it(world):
    for n in range(3):
        world.person(f"brief{n}", NOW + n, BRIEF + f"starting with oven number {n}")
        world.agent(f"brief{n}", NOW + n + 1, f"Oven {n} is fine.")
    world.fill()
    assert world.files() == []
    world.person("brief1", NOW + 60, "check it again")
    out = world.fill()
    assert len(world.files()) == 1 and "=== person" in out and "check it again" in out
    assert "=== program" in out and "Oven 1 is fine." in out


def test_a_chats_name_is_noted_when_it_gets_one_and_not_each_time_it_is_repeated(world):
    world.person("aaaa1111", NOW, "hello")
    world.fill()
    for name in ("Rye", "Rye", "Rye and oats"):
        with open(world.chats / "-made-up/aaaa1111.jsonl", "a") as f:
            f.write(json.dumps({"type": "custom-title", "customTitle": name}, separators=(",", ":")) + "\n")
        world.fill()
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW))
    assert world.all().count("=== name") == world.all().count(f"=== name, {when}") == 2


def test_a_t3_chat_is_one_file_across_models_and_not_also_its_claude_transcript(world):
    world.thread("t-1")
    world.item("t-1", NOW, "user_message", text="add rye", attachments=[{"type": "image"}])
    world.person("native-1", NOW, "add rye", entrypoint="t3-code")
    world.item("t-1", NOW + 1, "assistant_message", text="Added.")
    world.item("t-1", NOW + 2, "command_execution", input="git commit -m Rye", output="[main abc1234] Rye")
    world.fill()
    world.item("t-1", NOW + 60, "user_message", model="model-b", profile="second", text="and oats")
    world.item("t-1", NOW + 61, "assistant_message", model="model-b", profile="second", text="Oats too.")
    out = world.fill()
    assert len(world.files()) == 1 and out.count("add rye") == 1 and "[image]" in out
    assert "folder /code/bakery" in out and "=== name" in out and "=== commit abc1234" in out
    assert "=== agent (model-a)" in out and "=== agent (model-b)" in out


def test_a_t3_message_still_being_written_is_taken_once_when_it_is_whole(world):
    world.thread("t-1")
    world.item("t-1", NOW, "user_message", text="add rye")
    world.item("t-1", NOW + 1, "assistant_message", status="running", id="m", text="Add")
    assert "Add\n" not in world.fill()
    world.item("t-1", NOW + 5, "assistant_message", id="m", text="Added.")
    world.fill()
    world.item("t-1", NOW + 9, "assistant_message", id="m", text="Added.")
    assert world.fill().count("Added.") == 1


def test_a_t3_chat_only_agents_wrote_in_is_left_out(world):
    world.thread("t-1")
    world.item("t-1", NOW, "user_message", createdBy="agent", text="add rye")
    world.fill()
    assert world.files() == []


@pytest.mark.parametrize("change", ["table", "kind", "writer", "newer"])
def test_a_t3_store_in_an_unknown_form_is_said_in_the_folder_and_holds_up_no_other_chat(world, change, monkeypatch):
    world.person("aaaa1111", NOW, "hello")
    world.thread("t-1")
    world.item("t-1", NOW, "user_message" if change != "kind" else "spoken_message", text="add rye",
               createdBy="user" if change != "writer" else "somebody")
    if change == "table":
        with world.t3_store() as db:
            db.execute(f"ALTER TABLE {P}turn_items RENAME TO {P}entries")
    newer = world.t3.with_name("statev3.sqlite")
    if change == "newer":
        newer.touch()
    out = world.fill(fails=True)
    assert "hello" in out and "T3 Code" in world.files()[0].read_text()
    asks = {"session_id": "me", "transcript_path": "/x/me.jsonl", "cwd": "/code/bakery"}
    add_on(world, "hello", "echo hello")
    assert "hello" in check(world, stdin=asks, monkeypatch=monkeypatch)
    if change == "newer":
        newer.unlink()                              # once it can be read again, what was missed is there
        out = world.fill()
        assert "add rye" in out and "T3 Code" not in out


@pytest.mark.parametrize("odd", [
    {"origin": "human"}, {"timestamp": 5}, {"cwd": 5}, {"message": {"content": 5}},
    {"message": {"content": [{"type": "text", "text": {"parts": []}}]}},
    {"type": "custom-title", "customTitle": ["Rye"]}])
def test_a_transcript_in_an_unknown_form_is_said_in_the_folder_and_holds_up_no_other_chat(world, odd):
    for chat in ("aaaa1111", "bbbb2222", "cccc3333"):
        world.person(chat, NOW, f"hello from {chat}")
    world.thread("t-1")
    world.item("t-1", NOW, "user_message", text="add rye")
    transcript = world.chats / "-made-up/bbbb2222.jsonl"
    whole = transcript.read_text()
    line = odd if "customTitle" in odd else {**json.loads(whole), **odd}
    transcript.write_text(whole + json.dumps(line, separators=(",", ":")) + "\n")
    for _ in range(2):                              # and it is said for as long as it lasts
        out = world.fill(fails=True)
        assert "hello from aaaa1111" in out and "hello from cccc3333" in out and "add rye" in out
        assert "hello from bbbb2222" not in out and len(world.files()) == 4
        assert str(transcript) in (world.folder / "0-NOT-UP-TO-DATE.txt").read_text()
    transcript.write_text(whole)
    assert "hello from bbbb2222" in world.fill() and not (world.folder / "0-NOT-UP-TO-DATE.txt").exists()


@pytest.mark.parametrize("odd, kept", [
    ({"type": "custom-title", "customTitle": "Bake \ud83e"}, "\nBake ?\n"),
    ({"cwd": "/code/\ud83e"}, "folder /code/?\n"), ({"cwd": "/code/\0"}, "folder /code/?\n"),
    ({"message": {"content": "rye \ud83e"}}, "\nrye ?\n")])
def test_what_cannot_be_stored_in_a_transcript_is_replaced_and_its_chat_kept(world, odd, kept):
    for chat in ("aaaa1111", "bbbb2222", "cccc3333"):
        world.person(chat, NOW, f"hello from {chat}")
    transcript = world.chats / "-made-up/bbbb2222.jsonl"
    whole = transcript.read_text()
    line = json.dumps(odd if "customTitle" in odd else {**json.loads(whole), **odd}, separators=(",", ":")) + "\n"
    transcript.write_text(line + whole)
    out = world.fill()
    assert kept in out and all(f"hello from {chat}" in out for chat in ("aaaa1111", "bbbb2222", "cccc3333"))
    with open(transcript, "a") as f:
        f.write(line)                               # and when it comes to a chat that has its file
    out = world.fill()
    assert world.fill() == out


# The check-in

def check(world, *more, stdin=None, monkeypatch=None):
    if stdin is not None:
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(stdin)))
    assert cli.main(["--data", str(world.tmp / "data"), "--chats", str(world.chats), "--t3", str(world.t3),
                     "check-in", *more]) == 0
    return world.capsys.readouterr().out


def add_on(world, name, does, mode=0o755):
    place = world.tmp / "config/shared-memory/add-ons"
    place.mkdir(parents=True, exist_ok=True)
    (place / name).write_text(f"#!/bin/sh\n{does}\n")
    (place / name).chmod(mode)


def session(world, thread, native):
    with world.t3_store() as db:
        db.execute(f"CREATE TABLE IF NOT EXISTS {P}provider_threads (thread_id, payload_json)")
        db.execute(f"INSERT INTO {P}provider_threads VALUES (?, ?)",
                   (thread, json.dumps({"nativeThreadRef": {"nativeId": native}})))


def test_a_t3_chat_is_its_thread_on_every_model_whoever_sent_the_message(world, monkeypatch):
    add_on(world, "chat", "echo for $SHARED_MEMORY_CHAT")
    def hook(**about):
        return check(world, stdin={"cwd": "/code/bakery", **about}, monkeypatch=monkeypatch)
    claude = {"session_id": "s-claude", "transcript_path": "/x/claude.jsonl"}
    codex = {"session_id": "s-codex", "transcript_path": "/x/codex.jsonl"}
    gemini = {"conversationId": "s-gemini", "rootConversationId": "s-gemini", "transcriptPath": "/x/g.jsonl",
              "hookEventName": "PreInvocation", "lastUserInput": "hi"}
    world.thread("t-1")
    for native in ("s-claude", "s-codex", "s-gemini"):
        session(world, "t-1", native)
    for at, sender in enumerate(("user", "agent", "system")):
        world.item("t-1", NOW + at, "user_message", createdBy=sender, text="status?")
        assert "for t-1\n" in hook(**claude) and "for t-1\n" in hook(**codex)
        assert hook(session_id="helper", transcript_path=None) == ""
        assert json.loads(hook(**gemini, invocationNum=1)) == {}
        step, = json.loads(hook(**gemini, invocationNum=0))["injectSteps"]
        assert "for t-1\n" in step["systemMessage"]["systemMessage"]
    assert "for own\n" in hook(session_id="own", transcript_path="/x/own.jsonl")


def test_a_left_out_profiles_chats_are_told_nothing(world, monkeypatch):
    add_on(world, "hello", "echo hello")
    (world.tmp / "config/shared-memory/leave-out").write_text(str(world.tmp / "own"))
    def hook(profile):
        about = {"session_id": "me", "transcript_path": str(world.tmp / profile / "projects/x/me.jsonl"), "cwd": "/"}
        return check(world, stdin=about, monkeypatch=monkeypatch)
    assert hook("own") == "" and "hello" in hook("other")


def test_add_ons_show_under_their_names_and_a_slow_or_broken_one_holds_nothing_up(world, monkeypatch):
    monkeypatch.setattr("shared_memory.check_in.SECONDS", 0.5)
    for name, does in (("broken", "exit 3"), ("orders", "echo 2 orders in $SHARED_MEMORY_FOLDER"),
                       ("quiet", "true"), ("slow", "sleep 30 & sleep 30")):
        add_on(world, name, does)
    add_on(world, "off", "echo never", mode=0o644)
    began = time.monotonic()
    out = check(world, "--chat", "me", "--folder", "/code/bakery")
    assert time.monotonic() - began < 3
    assert out.split("\n=== Add-on: ")[1:] == ["broken\n[failed with exit code 3]\n",
                                                "orders\n2 orders in /code/bakery\n",
                                                "slow\n[stopped after 0.5 seconds]\n\n"]


def test_add_ons_are_told_which_other_chats_are_open_and_which_not_to_name(world):
    place = world.tmp / "others.json"
    add_on(world, "others", f"cat > {place}")

    def told(chat, *left_out):
        (world.tmp / "config/shared-memory/leave-out").write_text("\n".join(left_out))
        check(world, "--chat", chat)
        return json.loads(place.read_text())

    assert told("rye") == {"open": None, "left_out": []}  # no T3 Code
    with world.t3_store() as db:
        db.executescript(f"""
            ALTER TABLE {P}threads ADD COLUMN archived_at; ALTER TABLE {P}threads ADD COLUMN updated_at;
            ALTER TABLE {P}runs ADD COLUMN status;
            ALTER TABLE projection_projects ADD COLUMN title;
            INSERT INTO projection_projects VALUES ('p', '/code/bakery', 'The bakery'), ('q', '/code/mill', NULL);""")

    def chat(id, *ran, project="p", setup="main", archived=None, deleted=None, **about):
        with world.t3_store() as db:
            db.execute(f"INSERT INTO {P}threads VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (id, project, id.title(), deleted, json.dumps(about), setup, archived, id))
            for profile, status in ran or [("main", "completed")]:
                db.execute(f"INSERT INTO {P}runs VALUES (?, ?, ?, '{{}}', ?)", (id, id, profile, status))

    def names(chat, *left_out):
        return [other["title"] for other in told(chat, *left_out)["open"]]

    chat("rye")
    chat("oats", ("main", "completed"), ("main", "running"))
    chat("spelt", ("main", "rolled_back"), ("main", "completed"), project="q")
    chat("fork", lineage={"relationshipToParent": "fork"})
    chat("settled", settledAt="2099-01-01")
    chat("archived", archived="2099-01-01")
    chat("deleted", deleted="2099-01-01")
    helpers = {"review": {"lineage": {"relationshipToParent": "subagent"}}, "aside": {"lineage": {"sideChat": {"by": "rye"}}},
               "step": {"lineage": {"workflowStep": {"by": "rye"}}},
               "delegated": {"delegatedFrom": {"threadId": "rye"}}, "moved": {"handoff": {"state": "departed"}}}
    for id, about in helpers.items():
        chat(id, **about)
    assert told("rye")["open"] == [
        {"id": "spelt", "title": "Spelt", "busy": False, "project": "mill"},
        {"id": "oats", "title": "Oats", "busy": True, "project": "The bakery"},
        {"id": "fork", "title": "Fork", "busy": False, "project": "The bakery"},
    ]
    assert all(told(helper)["open"] is None for helper in helpers)

    chat("once-bare", ("bare", "completed"), ("main", "completed"))
    chat("now-bare", setup="bare")  # moved there, and not yet run
    assert names("rye", "t3:bare") == ["Spelt", "Oats", "Fork"]
    assert told("rye", "t3:bare")["left_out"] == ["now-bare", "once-bare"]
    home = world.tmp / "bare"
    (world.t3.parent / "settings.json").write_text(json.dumps({"providerInstances": {
        "main": {"driver": "claudeAgent", "config": {"homePath": str(world.tmp / "main")}},
        "bare": {"driver": "claudeAgent", "config": {"homePath": str(home)}}}}))
    assert names("rye", str(home)) == ["Spelt", "Oats", "Fork"]
    assert told("rye", str(world.t3.parent)) is None

    place.unlink()  # a chat that is left out is told nothing
    check(world, "--chat", "once-bare")
    assert place.exists()
    place.unlink()
    (world.tmp / "config/shared-memory/leave-out").write_text("t3:bare")
    check(world, "--chat", "once-bare")
    assert not place.exists()

    with world.t3_store() as db:  # more than fits in a variable
        db.executemany(f"INSERT INTO {P}runs VALUES (?, ?, 'bare', '{{}}', 'completed')",
                       [(at, str(uuid.uuid4())) for at in range(4000)])
    assert len(told("rye", "t3:bare")["left_out"]) == 4002

    with world.t3_store() as db:
        db.execute(f"UPDATE {P}threads SET payload_json = 'odd' WHERE thread_id = 'fork'")
    assert told("rye") is None
