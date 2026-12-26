"""What an agent tool hands the check-in when a message is sent, and the form it takes the text back in.

Claude Code, Codex and Antigravity (Gemini) all run a command on a message and write JSON to it, in the
terminal and in T3 Code alike.
"""
import json
from pathlib import Path

from .readers import Unreadable


def asked(hook, readers, left_out=()):
    """(chat, folder) of the chat a person just wrote in, or None when this is not that."""
    own = hook.get("session_id") or hook["conversationId"]
    # Antigravity runs its hook before every model call; the first after a message is number 0.
    if hook.get("invocationNum") or hook.get("rootConversationId", own) != own:
        return None
    transcript = hook.get("transcript_path") or hook.get("transcriptPath")
    if not transcript:
        return None                                 # a side question T3 Code asks Codex; no chat is kept of it
    if set(left_out) & {Path(transcript).resolve(), *Path(transcript).resolve().parents}:
        return None
    for reader in readers:
        try:
            thread, by_person = reader.thread(own) if hasattr(reader, "thread") else (None, False)
        except Unreadable:
            continue                                # an update changed T3's store; other chats go on
        if thread:
            return (thread, hook["cwd"]) if by_person else None
    return own, hook["cwd"]


def answer(hook, text):
    if hook.get("hookEventName") == "PreInvocation":
        return json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": text}}]} if text else {})
    return text
