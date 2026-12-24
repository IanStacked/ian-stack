"""Claude Code's transcripts: one JSON object a line, only ever added to."""
import datetime
import json
import os
import re
from pathlib import Path

from . import Command, Message, Outcome

COMMITS = re.compile(r"\bgit\b[^\n;|&]*\bcommit\b")
OPENS_PULL = re.compile(r"\bgh\s+pr\s+create\b")
MADE = re.compile(r"\[[^\]\n]*?\b([0-9a-f]{7,40})\]")
PULL = re.compile(r"https://[\w.-]+/[\w.-]+/[\w.-]+/pull/\d+")
MACHINE_TEXT = ("<", "This session is being continued", "[Request interrupted")
T3_TOOLS = "[T3 Code: this message came through T3 Code's tools"


class Claude:
    name = "claude"

    def __init__(self, folders=()):
        self.folders = [Path(f).expanduser() for f in folders] or self.usual_folders()

    @staticmethod
    def usual_folders():
        """~/.claude and any sibling such as ~/.claude-work, plus CLAUDE_CONFIG_DIR."""
        homes = set(Path.home().glob(".claude*"))
        if os.environ.get("CLAUDE_CONFIG_DIR"):
            homes.add(Path(os.environ["CLAUDE_CONFIG_DIR"]))
        return sorted(h / "projects" for h in homes if (h / "projects").is_dir())

    def files(self):
        for folder in self.folders:
            for base, _, names in os.walk(folder):
                for name in names:
                    if name.endswith(".jsonl"):
                        yield os.path.join(base, name)

    def read(self, path, offset=0):
        # A subagent's file sits under <chat>/subagents/. Its commits count for the chat that
        # started it; its talk is left out.
        parts = Path(path).parts
        sub = "subagents" in parts
        chat = parts[parts.index("subagents") - 1] if sub else Path(path).stem
        records, waiting = [], set()            # commands whose output has not come yet
        whole = offset == 0
        with open(path, "rb") as f:
            f.seek(offset)
            for raw in f:
                if not raw.endswith(b"\n"):
                    break                       # still being written; read it next time
                start, offset = offset, offset + len(raw)
                if b'"tool_use_id"' in raw:
                    # Most of a transcript is tool output. Only what a commit or pull request
                    # command printed matters; on a later read that command may be behind us.
                    if whole and not any(uid in raw for uid in waiting):
                        continue
                elif b'"user"' not in raw and b'"assistant"' not in raw:
                    continue
                new = list(self._line(raw, chat, start, sub))
                waiting |= {r.uid.encode() for r in new if isinstance(r, Command)}
                records += new
        return records, offset

    def _line(self, raw, chat, offset, sub):
        result = b'"tool_use_id"' in raw
        command = b"commit" in raw or b"pr create" in raw
        if not result and not command and (sub or b"text" not in raw and b'"user"' not in raw):
            return
        try:
            line = json.loads(raw)
            time = datetime.datetime.fromisoformat(line["timestamp"].replace("Z", "+00:00")).timestamp()
            content = line["message"]["content"]
        except (ValueError, KeyError, TypeError):
            return
        blocks = content if isinstance(content, list) else []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_result":
                printed = _plain(block.get("content"))
                commits, pulls = MADE.findall(printed), PULL.findall(printed)
                if commits or pulls:
                    yield Outcome(block.get("tool_use_id"), commits[-1] if commits else None,
                                  pulls[-1] if pulls else None)
            elif block.get("type") == "tool_use":
                words = str((block.get("input") or {}).get("command", ""))
                if COMMITS.search(words) or OPENS_PULL.search(words):
                    yield Command(chat, time, block["id"], offset, line.get("cwd") or "")
        if sub or result:
            return
        who = _who(line, content)
        text = _plain(content)
        if who and text.strip():
            yield Message(chat, time, who, line.get("uuid") or f"{chat}:{offset}", offset, text)

    def text(self, path, offset):
        return _plain(self._content(path, offset))

    def command(self, path, offset):
        content = self._content(path, offset)
        return "\n".join(str((b.get("input") or {}).get("command", "")) for b in content
                         if isinstance(b, dict) and b.get("type") == "tool_use")

    @staticmethod
    def _content(path, offset):
        with open(path, "rb") as f:
            f.seek(offset)
            return json.loads(f.readline())["message"]["content"]


def _plain(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def _who(line, content):
    if line.get("type") == "assistant":
        return "agent"
    if line.get("type") != "user" or line.get("isMeta") or line.get("isCompactSummary"):
        return None
    origin = line.get("origin")
    if origin:
        return "person" if origin.get("kind") == "human" else None
    source, text = line.get("promptSource"), _plain(content)
    # T3 Code sends what a person types as "sdk" too. What its tools send says so in its first words.
    if source == "sdk" and line.get("entrypoint") == "t3-code":
        if text.startswith(T3_TOOLS):
            return None
    elif source in ("sdk", "system"):
        return None
    return None if text.startswith(MACHINE_TEXT) else "person"
