"""End to end on made-up chats and a made-up repo: every test asks through the command line."""
import json
import os
import subprocess
import time
import uuid

import pytest

from shared_memory import cli

NOW = int(time.time()) - 5 * 86400


class World:
    def __init__(self, tmp):
        self.tmp, self.repo, self.chats = tmp, tmp / "code" / "bakery", tmp / "transcripts"
        self.repo.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "git@example.com:pat/bakery.git")

    def git(self, *args, at=NOW):
        env = {**os.environ, "GIT_COMMITTER_DATE": f"{at} +0000", "GIT_AUTHOR_DATE": f"{at} +0000",
               "GIT_CONFIG_GLOBAL": os.devnull}
        who = ["-c", "user.name=Pat", "-c", "user.email=pat@example.com"]
        return subprocess.run(["git", "-C", self.repo, *who, *args], env=env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, message, at, **files):
        for name, text in files.items():
            (self.repo / f"{name}.txt").write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message, at=at)
        return self.git("rev-parse", "HEAD")

    def say(self, chat, at, kind, content, sub=None, **more):
        folder = self.chats / "-made-up" / (f"{chat}/subagents" if sub else "")
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at))
        line = {"type": kind, "uuid": str(uuid.uuid4()), "timestamp": stamp, "cwd": str(self.repo),
                "message": {"role": kind, "content": content}, **more}
        with open(folder / f"{sub or chat}.jsonl", "a") as f:
            f.write(json.dumps(line, separators=(",", ":")) + "\n")

    def person(self, chat, at, text, **more):
        self.say(chat, at, "user", text, origin={"kind": "human"}, **more)

    def agent(self, chat, at, text, **more):
        self.say(chat, at, "assistant", [{"type": "text", "text": text}], **more)

    def runs(self, chat, at, command, printed="", **more):
        use = str(uuid.uuid4())
        self.say(chat, at, "assistant",
                 [{"type": "tool_use", "id": use, "name": "Bash", "input": {"command": command}}], **more)
        self.say(chat, at + 1, "user", [{"type": "tool_result", "tool_use_id": use, "content": printed}], **more)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def ask(world, capsys):
    def ask(*words, until=None):
        before = ["--repo", str(world.repo), "--chats", str(world.chats), "--store", str(world.tmp / "links.db")]
        cli.main(before + (["--until", until] if until else []) + list(words))
        return capsys.readouterr().out
    return ask


def test_a_line_leads_through_a_squash_merge_to_the_chat_that_wrote_it(world, ask):
    # Every commit on a squash-merged main is GitHub's, so matching main's commits finds no chat.
    world.commit("Start", NOW, menu="bread\n")
    world.git("switch", "-q", "-c", "feat/rye")
    part = world.commit("Add rye to the menu", NOW + 100, menu="bread\nrye\n")
    world.runs("aaaa1111", NOW + 99, "git commit -qm 'Add rye to the menu'", f"[feat/rye {part[:7]}] Add rye")
    world.git("switch", "-q", "main")
    world.commit("Menu work (#7)\n\n* Add rye to the menu", NOW + 5000, menu="bread\nrye\n")
    out = ask("look", "menu.txt:2")
    assert "(#7)" in out and "chat aaaa1111: git printed this commit in the chat, for branch commit" in out


def test_a_squash_with_no_branch_left_is_found_by_the_pull_request_the_chat_opened(world, ask):
    world.commit("Menu work (#8)", NOW + 5000, menu="oat\n")
    world.runs("bbbb2222", NOW + 60, "gh pr create --fill", "https://example.com/pat/bakery/pull/8\n")
    world.runs("cccc3333", NOW + 60, "gh pr create --fill", "https://example.com/pat/florist/pull/8\n")
    out = ask("look", "#8")
    assert "chat bbbb2222: the chat opened this pull request" in out and "cccc3333" not in out


def test_a_quiet_commit_is_tied_by_message_and_time_and_not_to_a_chat_that_only_quotes_it(world, ask):
    world.commit("Bake at noon", NOW + 1000, hours="12\n")
    world.runs("dddd4444", NOW + 999, "git commit -qm 'Bake at noon'")
    world.runs("eeee5555", NOW + 90000, "git commit -qm 'Bake at noon'")
    out = ask("look", world.git("rev-parse", "HEAD"))
    assert "chat dddd4444: same message, same time" in out and "eeee5555" not in out


def test_a_commit_no_chat_made_says_so(world, ask):
    world.commit("Saved from the web page", NOW, menu="bread\n")
    world.person("aaaa1111", NOW, "good morning")
    assert "no chat found on this machine" in ask("look", world.git("rev-parse", "HEAD"))


def test_a_subagents_commit_counts_for_the_chat_that_started_it(world, ask):
    made = world.commit("Sweep the floor", NOW + 10, floor="clean\n")
    world.runs("ffff6666", NOW + 9, "git commit -m x", f"[main {made[:7]}] Sweep the floor", sub="agent-1")
    assert "chat ffff6666" in ask("look", made)


def test_a_bare_yes_is_found_through_the_question_it_answers(world, ask):
    # A decision that never reached a commit, whose answer holds none of its question's words.
    world.agent("aaaa1111", NOW, "Should the sourdough stay on sale? A: keep it. B: drop it.")
    world.person("aaaa1111", NOW + 5, "go with B")
    for n in range(4):
        world.person(f"other{n}", NOW + n, f"what about the oven number {n}")
    out = ask("look", "did we drop the sourdough")
    assert "sourdough stay on sale" in out and "PERSON: go with B" in out and "oven" not in out


def test_a_match_is_shown_even_when_the_agent_kept_talking_after_it(world, ask):
    world.agent("aaaa1111", NOW, "The baguette tin is cracked. Replace it?")
    world.agent("aaaa1111", NOW + 1, "Checking the shelves meanwhile.")
    world.person("aaaa1111", NOW + 5, "yes")
    out = ask("look", "baguette tin")
    assert "tin is cracked" in out and "PERSON: yes" in out


def test_talk_near_the_repos_name_comes_before_the_same_words_elsewhere(world, ask):
    for n, place in enumerate(["florist", "garage", "bakery", "school"]):
        world.agent(f"chat{n}", NOW, f"Looking at the {place} now.")
        world.person(f"chat{n}", NOW + 60, f"paint the door green, thanks {n}")
    assert ask("look", "door paint colour").index("thanks 2") < 400


def test_what_became_of_a_change(world, ask):
    first = world.commit("Add prices", NOW, prices="1\n2\n3\n")
    world.commit("fix: price of rye", NOW + 10, prices="1\n9\n3\n")
    out = ask("look", first)
    assert "2 of the 3 lines it added are still there" in out and "fix: price of rye" in out
    world.git("revert", "--no-edit", "HEAD", at=NOW + 20)
    assert "REVERTED by" in ask("look", world.git("rev-parse", "HEAD~1"))
    assert "REVERTED" not in ask("look", first)


def test_lines_still_stand_after_their_file_is_renamed(world, ask):
    # Counted at its old path, a moved file reads as "0 of the 4 lines", as if the change were gone.
    world.commit("Write the menu", NOW, menu="bread\nrye\noat\nbun\n")
    world.git("mv", "menu.txt", "carte.txt")
    moved = world.commit("Rename the menu", NOW + 10)
    world.git("mv", "carte.txt", "café.txt")
    world.commit("Rename it again", NOW + 20)
    world.commit("fix: spell rye", NOW + 30, café="bread\nRye\noat\nbun\n")
    out = ask("look", "café.txt:1")
    assert "3 of the 4 lines it added are still there" in out and "fix: spell rye" in out
    assert "It added no lines" in ask("look", moved)     # moving a file writes none of its lines


def test_lines_in_a_file_with_an_accented_name_are_counted(world, ask):
    # Git quotes such a name in its lists, and blame finds no file by the quoted name.
    made = world.commit("Open the café", NOW, café="tea\ncake\n")
    assert "2 of the 2 lines it added are still there" in ask("look", made)


def test_nothing_from_the_cutoff_on_is_shown_even_by_number(world, ask):
    world.person("aaaa1111", NOW, "the oven is blue")
    world.person("aaaa1111", NOW + 86400 * 2, "the oven is red")
    cutoff = time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW + 86400))
    for thing in ("oven", "chat:1", "chat:2"):
        assert "red" not in ask("look", thing, until=cutoff)
    assert "red" in ask("look", "oven")


def test_the_store_holds_no_text_and_takes_in_only_what_is_new(world, ask):
    world.person("aaaa1111", NOW, "the marzipan recipe is under the mat")
    assert "marzipan" in ask("look", "marzipan")
    kept = (world.tmp / "links.db").read_bytes()
    assert b"under the mat" not in kept
    world.person("aaaa1111", NOW + 5, "and the nougat recipe too")
    out = ask("look", "recipe")
    assert out.count("under the mat") == 1 and "nougat" in out


def test_machine_text_is_not_taken_for_a_person(world, ask):
    world.say("aaaa1111", NOW, "user", "<task-notification>croissant done", origin={"kind": "task-notification"})
    world.say("aaaa1111", NOW, "user", "croissant rules", isMeta=True)
    assert "nothing found" in ask("look", "croissant")


def test_a_message_typed_in_t3_code_is_a_persons_and_one_its_tools_sent_is_not(world, ask):
    # T3 Code writes what a person types as "sdk" with no origin, as it does what an agent sends.
    t3 = {"promptSource": "sdk", "entrypoint": "t3-code"}
    sent = "[T3 Code: this message came through T3 Code's tools, not from the user typing in this chat.]\n\n"
    world.say("aaaa1111", NOW, "user", sent + "proof the ciabatta overnight", **t3)
    world.say("aaaa1111", NOW + 5, "user", "proof the focaccia overnight", **t3)
    world.say("aaaa1111", NOW + 6, "user", [{"type": "text", "text": "and the brioche, as pictured"},
                                            {"type": "image"}], **t3)
    world.say("bbbb2222", NOW, "user", "proof the pretzel overnight", promptSource="sdk", entrypoint="sdk-cli")
    out = ask("look", "ciabatta focaccia brioche pretzel")
    assert "PERSON: proof the focaccia" in out and "PERSON: and the brioche" in out
    assert "ciabatta" not in out and "pretzel" not in out


def test_talk_that_mentions_the_transcript_format_is_still_read(world, ask):
    # The reader skips most tool output unparsed; that must not swallow a message about it.
    world.agent("aaaa1111", NOW, 'The "tool_use_id" of a tool_result names the brioche command.')
    assert "brioche command" in ask("look", "brioche")


def test_output_that_arrives_after_an_earlier_look_still_ties_its_commit(world, ask):
    made = world.commit("Order flour", NOW + 10, flour="1\n")
    use = [{"type": "tool_use", "id": "use-1", "name": "Bash", "input": {"command": "git commit -F note"}}]
    world.say("aaaa1111", NOW + 9, "assistant", use)
    assert "no chat found" in ask("look", made)
    world.say("aaaa1111", NOW + 10, "user",
              [{"type": "tool_result", "tool_use_id": "use-1", "content": f"[main {made[:7]}] Order flour"}])
    assert "chat aaaa1111: git printed this commit" in ask("look", made)
