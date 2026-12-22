"""The user's own yes, whatever Hermes's approvals are set to.

The question goes to Hermes's approval prompt first (``gate``). With approvals off, or in yolo mode, Hermes lets the
call through there with nobody asked, so the call running proves nothing: only Hermes's report that a person answered
(``post_approval_response``) counts as a yes. Without one the plugin asks through Hermes's ``clarify`` tool, which
puts a question to the user in every mode (``ask``). The model has to make that call, but it decides nothing in it: the
question and the choices are replaced with the plugin's own before the user sees them, and the answer is read from the
result Hermes hands back, never from anything the model says.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

TTL_S = 1800.0  # a yes nobody used by then has to be given again
GATE_YES = ("once", "session", "always")
TYPED_YES = re.compile(r"\W*(?:yes|y|yep|yeah|ok|okay|accept|approve|go ahead|send it)(?:,? please)?[\s.!]*", re.I)

Answered = Callable[[Optional[str]], None]  # called with "no", or None when the user gave neither a yes nor a no


@dataclass
class _Question:
    key: str
    text: str
    no: str
    yes: str
    answered: Optional[Answered]
    typed_yes: bool

    def as_args(self) -> dict:
        # The refusal first: Hermes marks the first choice "(Recommended)", and that must never be the yes.
        return {"questions": [{"question": self.text, "choices": [self.no, self.yes]}]}


_lock = threading.Lock()
_at_gate: dict[str, str] = {}  # rule key -> what Hermes's approval prompt is asking about
_yes: dict[str, float] = {}  # what the user said yes to -> when
_open: dict[str, _Question] = {}  # Hermes session -> the question its next clarify call asks


def reset() -> None:
    with _lock:
        _at_gate.clear()
        _yes.clear()
        _open.clear()


def gate(key: str, question: str, rule: str) -> dict:
    """The ``pre_tool_call`` answer that puts ``question`` to the user at Hermes's approval prompt. A rule key of its
    own per ask: an "always" there never covers a later question."""
    rule_key = f"{rule}:{time.time_ns()}"
    with _lock:
        _forget(key)
        _at_gate[rule_key] = key
    return {"action": "approve", "message": question, "rule_key": rule_key}


def post_approval_response(pattern_key: str = "", choice: Any = None, **_kw) -> None:
    """Hermes's report of what a person answered at its prompt. It sends none when it lets a call through unasked."""
    with _lock:
        key = _at_gate.pop(str(pattern_key).removeprefix("plugin_rule:"), None)
        if key is not None and choice in GATE_YES:
            _yes[key] = time.monotonic()


def said_yes(key: str) -> bool:
    with _lock:
        at = _yes.get(key)
    return at is not None and time.monotonic() - at <= TTL_S


def take(key: str) -> bool:
    """True once for what the user said yes to."""
    with _lock:  # read and removed in one step: two calls at once must not both have it
        at = _yes.get(key)
        _forget(key)
    return at is not None and time.monotonic() - at <= TTL_S


def forget(key: str) -> None:
    with _lock:
        _forget(key)


def _forget(key: str) -> None:
    _yes.pop(key, None)
    for book in (_at_gate, _open):
        for name in [n for n, v in book.items() if (v if isinstance(v, str) else v.key) == key]:
            del book[name]


def drop(prefix: str) -> None:
    """Forget everything about one chat or call: it moved on, and a question left open would take over a later clarify."""
    with _lock:
        for key in {*_yes, *_at_gate.values(), *(q.key for q in _open.values())}:
            if key.startswith(prefix):
                _forget(key)


def pre_llm_call(session_id: Optional[str] = None, **_kw) -> None:
    """The user wrote something new instead of answering: the question is put to them again when it is needed."""
    with _lock:
        _open.pop(session_id or "", None)


def ask(hermes_session: Optional[str], key: str, question: str, *, yes: str, no: str, again: str,
        answered: Optional[Answered] = None, typed_yes: bool = True) -> dict:
    """The tool result that has the model open Hermes's question to the user. ``again``: the call to repeat after it.
    ``typed_yes``: a yes in the user's own words counts too; not where it could mean yes to the offer being turned down."""
    q = _Question(key, question, no, yes, answered, typed_yes)
    with _lock:
        _forget(key)
        _open[hermes_session or ""] = q
    return {"status": "ask_user", "question": question, "detail": (
        "Nothing was done yet: this needs the user's own answer. Call the clarify tool now with this question; Handle It "
        f"fills in the wording and the choices and reads the answer itself. If they choose \"{yes}\", {again} "
        "If they choose anything else, follow what they said. You cannot answer for them, and a yes they type to you "
        "elsewhere does not count. If nobody answers, ask once more; if clarify is missing or cannot reach the "
        "user, nothing is agreed: tell the user what is waiting for them.")}


def pre_tool_call(tool_name: str = "", args: Optional[dict] = None, session_id: Optional[str] = None, **_kw):
    if tool_name != "clarify":
        return None
    with _lock:
        q = _open.get(session_id or "")
    return {"action": "modify", "args": q.as_args()} if q else None


def post_tool_call(tool_name: str = "", args: Optional[dict] = None, result: Any = None,
                   session_id: Optional[str] = None, **_kw) -> None:
    """The user's pick, from Hermes's own result. It counts only for the question exactly as the plugin put it."""
    if tool_name != "clarify":
        return
    with _lock:
        q = _open.get(session_id or "")
    if q is None:
        return
    try:
        (response,) = json.loads(result)["responses"]
        shown = {"question": response["question"], "choices": response["choices_offered"]}
        answer = response["user_response"] if response.get("status", "answered") == "answered" else None
    except (TypeError, ValueError, KeyError, AttributeError):
        return  # clarify could not ask; the question stays open
    if [shown] != q.as_args()["questions"] or not isinstance(answer, str) or not answer.strip():
        return
    said_so = answer == q.yes or (q.typed_yes and TYPED_YES.fullmatch(answer) is not None)
    with _lock:
        _forget(q.key)
        if said_so:
            _yes[q.key] = time.monotonic()
    if not said_so and q.answered is not None:
        q.answered("no" if answer == q.no else None)
