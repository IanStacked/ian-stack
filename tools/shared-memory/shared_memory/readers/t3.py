"""T3 Code's store: every thread's messages and commands, whichever model ran them.

It is T3's own and an update can change it, so whatever is not in a form known here is raised, not
passed over. Known as of T3 Code 0.1.17.
"""
import contextlib
import datetime
import hashlib
import json
import re
import sqlite3
import time
from pathlib import Path

from . import Message, Note, Unreadable
from .commits import made, makes

TOLD = {"user_message", "assistant_message", "command_execution"}
PASSED_OVER = set("""notification reasoning proposed_plan todo_list user_input_request file_change file_search
web_search approval_request checkpoint run_interrupt_request run_interrupt_result system_notice error compaction
handoff fork thread_created secret_request link_request feedback_request handoff_request subagent
dynamic_tool""".split())
BUSY = {"preparing", "queued", "starting", "running", "waiting"}                                    # of a run
SETTLED, UNSETTLED = {"completed", "failed", "cancelled", "interrupted"}, {"idle", "pending", "running", "waiting"}
WRITERS = {"user": "person", "agent": "program", "system": "program"}
HOMES = {"claudeAgent": "~/.claude", "codex": "~/.codex"}      # where a profile that names no folder keeps itself
P = "orchestration_v2_projection_"


class T3:
    def __init__(self, store, left_out=()):
        self.store, self.places, named = Path(store), [store], {str(f) for f in left_out}
        self.setups = {name.removeprefix("t3:") for name in named if name.startswith("t3:")}
        self.left_out = {name for name in named if not name.startswith("t3:")}
        if self.left_out & {str(p) for p in [self.store.resolve(), *self.store.resolve().parents]}:
            self.places = []

    @contextlib.contextmanager
    def _open(self):
        try:
            with contextlib.closing(sqlite3.connect(f"{self.store.resolve().as_uri()}?mode=ro", uri=True)) as db:
                yield db
        except (sqlite3.Error, KeyError, TypeError, ValueError, AttributeError) as e:
            raise Unreadable(f"T3 Code's store {self.store} is not in a form known here "
                             f"({type(e).__name__}: {e})") from e

    def grown(self, states, start):
        if not self.places:
            return
        ours = int(re.search(r"\d*$", self.store.stem)[0] or 0)
        for other in self.store.parent.glob("statev*.sqlite"):
            if int(re.search(r"\d*$", other.stem)[0] or 0) > ours:
                raise Unreadable(f"T3 Code has a newer store, {other}, than the one read here")
        with self._open() as db:
            threads = db.execute(f"SELECT i.thread_id, max(i.updated_at) FROM {P}turn_items i "
                                 f"JOIN {P}threads t USING (thread_id) WHERE t.deleted_at IS NULL "
                                 "GROUP BY i.thread_id").fetchall()
            left = self._left_out_threads(db)
        start = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(start))
        for thread, updated in threads:
            if thread not in left and updated > start and updated > states.get(f"t3:{thread}", {}).get("since", ""):
                yield f"t3:{thread}", thread

    def _left_out_threads(self, db):
        """The threads that ran, even once, on a profile the person leaves out, or were moved to one."""
        ran = db.execute(f"SELECT thread_id, provider_instance_id FROM {P}runs "
                         f"UNION SELECT thread_id, provider_instance_id FROM {P}threads "
                         "WHERE provider_instance_id IS NOT NULL").fetchall()
        left = {thread for thread, name in ran if name in self.setups}
        if not self.left_out:
            return left
        try:
            profiles = json.loads((self.store.parent / "settings.json").read_text())["providerInstances"]
        except (OSError, ValueError, KeyError) as e:
            raise Unreadable(f"which profile T3 Code's chats ran on is not known ({type(e).__name__}: {e})") from e
        read = set()
        for name, profile in profiles.items():
            home = (profile.get("config") or {}).get("homePath") or HOMES.get(profile.get("driver"))
            home = Path(home).expanduser().resolve() if home else None
            if not home or not self.left_out & {str(p) for p in (home / "projects", home, *home.parents)}:
                read.add(name)
        # A profile since removed from T3 Code may have been a left-out one, so it counts as one.
        return left | {thread for thread, name in ran if name not in read}

    def thread(self, session):
        """The thread a model's own session belongs to, or None for a session T3 did not start.

        A thread has one session for each model it has run on."""
        if not self.places:
            return None
        with self._open() as db:
            thread = db.execute(f"SELECT thread_id FROM {P}provider_threads WHERE "
                                "json_extract(payload_json, '$.nativeThreadRef.nativeId') = ?", (session,)).fetchone()
            return thread[0] if thread else None

    def others(self, chat):
        """The chats open beside this one, last active first, and the ids of those that must not be named.

        A helper, which works for another chat, gets None for what is open."""
        if not self.places:
            raise Unreadable(f"T3 Code's store {self.store} is left out")
        with self._open() as db:
            left = self._left_out_threads(db)
            busy = {thread for thread, status in db.execute(f"SELECT thread_id, status FROM {P}runs") if status in BUSY}
            seen, helper = [], False
            for id, title, project, root, about in db.execute(
                    f"SELECT t.thread_id, t.title, p.title, p.workspace_root, t.payload_json FROM {P}threads t "
                    "LEFT JOIN projection_projects p USING (project_id) "
                    "WHERE t.deleted_at IS NULL AND t.archived_at IS NULL ORDER BY t.updated_at DESC"):
                about = json.loads(about)
                if id == chat:
                    helper = _helps(about)
                elif id not in left and not about.get("settledAt") and not _helps(about):
                    seen.append({"id": id, "title": title, "busy": id in busy,
                                 "project": project or (Path(root).name if root else "")})
        return {"open": None if helper else seen, "left_out": sorted(left)}

    def read(self, source, state):
        thread, since = source.removeprefix("t3:"), state.get("since", "")
        taken, records = set(state.get("taken", ())), []
        with self._open() as db:
            title, settings, root = db.execute(
                f"SELECT t.title, t.payload_json, p.workspace_root FROM {P}threads t "
                "LEFT JOIN projection_projects p USING (project_id) WHERE t.thread_id = ?", (thread,)).fetchone()
            folder = json.loads(settings)["worktreePath"] or root or ""
            models = {run: json.loads(about)["modelSelection"]["model"] for run, about in
                      db.execute(f"SELECT run_id, payload_json FROM {P}runs WHERE thread_id = ?", (thread,))}
            for id, kind, status, updated, run, item in db.execute(
                    f"SELECT turn_item_id, type, status, updated_at, run_id, payload_json FROM {P}turn_items "
                    "WHERE thread_id = ? AND updated_at >= ? ORDER BY updated_at", (thread, since)):
                since = max(since, updated)
                if kind not in TOLD | PASSED_OVER or status not in SETTLED | UNSETTLED:
                    raise ValueError(f"an item of kind {kind}, {status}")
                key = hashlib.sha256(id.encode()).hexdigest()[:12]
                if kind in PASSED_OVER or status in UNSETTLED or key in taken:
                    continue                        # an unsettled one is updated again when it settles
                new = list(_item(kind, status, json.loads(item), folder, models.get(run, "")))
                if new:
                    taken.add(key)
                    records += new
        if records:
            records.append(Note(records[-1].time, "name", title))
        return records, {"since": since, "taken": sorted(taken)}


def _helps(about):
    """Whether T3 keeps a thread out of its own list of chats: it works for another one, or went on elsewhere."""
    line = about.get("lineage") or {}
    return bool(line.get("relationshipToParent") == "subagent" or line.get("sideChat") or line.get("workflowStep")
                or about.get("delegatedFrom") or (about.get("handoff") or {}).get("state") == "departed")


def _item(kind, status, item, folder, model):
    time = datetime.datetime.fromisoformat((item["startedAt"] or item["updatedAt"]).replace("Z", "+00:00")).timestamp()
    if kind == "command_execution":
        if makes(item["input"]):
            failed = status != "completed" or item.get("exitCode") not in (0, None)
            yield from made(item["input"], item.get("output") or "", failed, time)
        return
    if item.get("textOmitted"):
        raise ValueError("a message without its text")
    text = "\n".join([item["text"]] * bool(item["text"]) + [f"[{a['type']}]" for a in item.get("attachments") or ()])
    if not text.strip():
        return
    if kind == "assistant_message":
        yield Message(time, "agent", text, folder, model)
    else:
        yield Message(time, _writer(item), text, folder)


def _writer(item):
    by_itself = item.get("scheduledTaskId") or item.get("senderThreadId")
    return "program" if by_itself else WRITERS[item["createdBy"]]
