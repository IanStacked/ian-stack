"""Claude Code's transcripts: one JSON object a line, only ever added to."""
import datetime
import json
import os
from pathlib import Path

from . import Message, Note
from .commits import made, makes

NAMED = (b'{"type":"custom-title"', b'{"type":"ai-title"')
SAID = (b'"user"', b'"assistant"', b'"queued_command"')
MACHINE_TEXT = ("<", "This session is being continued", "[Request interrupted")
T3_TOOLS = "[T3 Code: this message came through T3 Code's tools"


class Claude:
    def __init__(self, folders=(), left_out=(), t3_has_its_own=False):
        self.left_out = {str(f) for f in left_out}
        folders = [Path(f).expanduser().resolve() for f in folders or self.usual_folders()]
        self.places = [f for f in folders if not self.left_out & {str(f), *map(str, f.parents)}]
        self.t3_has_its_own = t3_has_its_own        # what T3 Code ran is then read from T3's store

    @staticmethod
    def usual_folders():
        """~/.claude and any sibling such as ~/.claude-work, plus CLAUDE_CONFIG_DIR."""
        homes = set(Path.home().glob(".claude*"))
        if os.environ.get("CLAUDE_CONFIG_DIR"):
            homes.add(Path(os.environ["CLAUDE_CONFIG_DIR"]))
        return sorted(h / "projects" for h in homes if (h / "projects").is_dir())

    def grown(self, states, start):
        for folder in self.places:
            for base, inside, names in os.walk(folder):
                inside[:] = [d for d in inside if os.path.join(base, d) not in self.left_out]
                for name in names:
                    path = os.path.join(base, name)
                    try:
                        if not name.endswith(".jsonl"):
                            continue
                        about = os.stat(path)
                        if about.st_mtime < start or about.st_size <= states.get(path, {}).get("offset", 0):
                            continue
                    except OSError:
                        continue                    # deleted since it was listed
                    # A subagent's file sits under <chat>/subagents/ and belongs to that chat.
                    parts = Path(base).parts
                    yield path, parts[parts.index("subagents") - 1] if "subagents" in parts else name[:-6]

    def read(self, path, state):
        sub = "subagents" in Path(path).parts       # its commits count for the chat; its talk is left out
        records, offset, time = [], state.get("offset", 0), state.get("time", 0)
        waiting = dict(state.get("waiting", {}))    # commit commands whose output has not come yet
        with open(path, "rb") as f:
            f.seek(offset)
            for raw in f:
                if not raw.endswith(b"\n"):
                    break                           # still being written; read it next time
                offset += len(raw)
                if b'"tool_use_id"' in raw:
                    # Most of a transcript is tool output. Only a commit or pull request command's matters.
                    if not any(uid.encode() in raw for uid in waiting):
                        continue
                elif not raw.startswith(NAMED) and not any(kind in raw for kind in SAID):
                    continue
                try:
                    line = json.loads(raw)
                    if raw.startswith(NAMED):
                        if not sub:
                            records.append(Note(time, "name", line.get("customTitle") or line.get("aiTitle") or ""))
                        continue
                    time = datetime.datetime.fromisoformat(line["timestamp"].replace("Z", "+00:00")).timestamp()
                    # What is typed while the agent works is kept as an attachment, not as a message.
                    queued = line.get("type") == "attachment"
                    content = line["attachment"]["prompt"] if queued else line["message"]["content"]
                except (ValueError, KeyError, TypeError):
                    continue
                if not (self.t3_has_its_own and line.get("entrypoint") == "t3-code"):
                    records += _line(line, content, time, sub, waiting)
        # A name's line has no time: it gets that of the line before it, or of the first one after it.
        first = next((r.time for r in records if r.time), time)
        records = [r if r.time else r._replace(time=first) for r in records]
        return records, {"offset": offset, "time": time, **({"waiting": waiting} if waiting else {})}


def _line(line, content, time, sub, waiting):
    result = False
    for block in content if isinstance(content, list) else []:
        kind = block.get("type") if isinstance(block, dict) else None
        if kind == "tool_use":
            command = str((block.get("input") or {}).get("command", ""))
            if makes(command):
                waiting[block["id"]] = command
        elif kind == "tool_result":
            result = True
            command = waiting.pop(block.get("tool_use_id"), None)
            if command:
                yield from made(command, _plain(block.get("content")), block.get("is_error"), time)
    who = None if sub or result else _who(line, content)
    text = _plain(content, "[image]")
    if who and text.strip():
        model = line["message"].get("model") or "" if who == "agent" else ""
        yield Message(time, who, text, line.get("cwd") or "", model)


def _plain(content, image=""):
    if isinstance(content, str):
        return content
    texts = (b.get("text", "") if b.get("type") == "text" else image if b.get("type") == "image" else ""
             for b in content or [] if isinstance(b, dict))
    return "\n".join(t for t in texts if t)


def _who(line, content):
    if line.get("type") == "assistant":
        # The harness writes its own errors as if the agent had said them.
        return None if line["message"].get("model") == "<synthetic>" else "agent"
    if line.get("type") == "attachment":
        queued = line["attachment"]
        typed = queued.get("type") == "queued_command" and queued.get("commandMode") == "prompt"
        return "person" if typed and (queued.get("origin") or {}).get("kind") == "human" else None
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
