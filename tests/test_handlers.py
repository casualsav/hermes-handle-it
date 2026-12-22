import json
import re
import sys
import types
from pathlib import Path

import pytest

from support_chat_plugin import consent, handlers


class Ctx:
    """Hermes's PluginContext: dispatch_tool runs the named core tool with the kwargs given."""

    def __init__(self):
        self.dispatched = []

    def dispatch_tool(self, name, args, **kwargs):
        self.dispatched.append((name, args))
        reply = kwargs["callback"]([{"qid": "q0", **args["questions"][0], "multi_select": False}])
        return json.dumps({"responses": [{"status": "answered", "user_response": reply["answers"]["q0"]}],
                           "outcome": "answered"})


class User:
    def clarify_callback(self, questions):
        return {"answers": {"q0": questions[0]["choices"][1]}, "outcome": "answered"}


def test_the_approval_question_goes_through_hermess_clarify_tool(monkeypatch):
    ctx = Ctx()
    monkeypatch.setattr(handlers, "_ctx", ctx)

    answer = handlers._asker(User())("Take the $20 credit?", ["Accept", "Decline"])

    assert answer == "Decline"
    assert ctx.dispatched == [("clarify", {"questions": [{"question": "Take the $20 credit?",
                                                          "choices": ["Accept", "Decline"]}]})]


# --- the tools and hooks against a fake browser -----------------------------------------------

NAME = {"label": "Name", "type": "text", "required": True, "options": []}
EMAIL = {"label": "Email", "type": "email", "required": True, "options": []}
TOPIC = {"label": "Topic", "type": "select", "required": False, "options": ["Billing", "Orders"]}


class FakePage:
    """A chat page; with ``fields`` its message box only shows once the pre-chat form is filled."""

    def __init__(self, fields=None, composer=True, form_stays=False):
        self.lines = ["Northwind Help", "Live chat"]
        self.sent = []
        self.closed = False
        self.filled = None
        self.fields = list(fields or [])
        self.composer = composer and not self.fields
        self.form_stays = form_stays
        self.moved_to = self.moved_text = self.away = ""

    def turned_away(self):
        return self.away

    def _form_done(self):
        return self.filled is not None and not self.form_stays

    def text(self):
        return "\n".join(self.lines)

    def send(self, message):
        self.sent.append(message)
        self.lines += ["You", message]

    def screenshot(self, path):
        return None

    def close(self):
        self.closed = True

    def find_composer(self, open_chat=True, **_kw):
        return self.composer or self._form_done()

    def prechat_fields(self):
        return [] if self._form_done() else list(self.fields)

    def fill_prechat(self, values):
        self.filled = dict(values)
        return True


class FakeBrowser:
    def __init__(self):
        self.pages = []
        self.next_page = None
        self.down = False

    def open(self, url):
        page, self.next_page = self.next_page or FakePage(), None
        self.pages.append(page)
        return page

    def shutdown(self):
        self.down = True


class Agent:
    """The running agent Hermes passes to a tool: its session id, and nobody to ask."""

    def __init__(self, session_id):
        self.session_id = session_id


def _plan(fields, shareable):
    """Stand-in for prechat.plan: a field takes the shareable value filed under its exact label."""
    values = {f["label"]: shareable[f["label"]] for f in fields if f["label"] in shareable}
    return values, [f["label"] for f in fields if f["required"] and f["label"] not in shareable]


@pytest.fixture()
def browser(monkeypatch, tmp_path):
    fake = FakeBrowser()
    monkeypatch.setattr(handlers, "_home", tmp_path)
    consent.reset()
    monkeypatch.setattr(handlers, "_ctx", None)
    monkeypatch.setattr(handlers, "_sessions", {})
    monkeypatch.setattr(handlers, "_owners", {}, raising=False)
    monkeypatch.setattr(handlers, "_browser", fake)
    monkeypatch.setattr(handlers, "_get_browser", lambda: fake)
    monkeypatch.setattr(handlers, "prechat", types.SimpleNamespace(plan=_plan), raising=False)
    monkeypatch.setattr(handlers.ChatSession, "wait_for_reply",
                        lambda self, max_wait_s=240.0, quiet_s=3.0: {"status": "replied", "support_said": ["Dana: Hi"],
                                                                     "waited_s": 0})
    return fake


def _start(parent_agent=None, **args):
    out = json.loads(handlers.start({"url": "https://shop.test/help", "task": "Full refund for order 1234",
                                     "shareable": {"order number": "1234"}, **args}, parent_agent=parent_agent))
    return out


ACCEPT = {"message": "Yes, I accept the $36 partial refund.", "intent": "agree"}


def test_every_approval_ask_gets_its_own_rule_key(browser):
    sid = _start()["session_id"]

    first = handlers.pre_tool_call("support_chat_send", {"session_id": sid, **ACCEPT})
    second = handlers.pre_tool_call("support_chat_send", {"session_id": sid, **ACCEPT})

    assert first["action"] == second["action"] == "approve"
    assert first["rule_key"].startswith(f"support_chat:{sid}:")
    assert first["rule_key"] != second["rule_key"]


def _offer(sid):
    handlers._sessions[sid].turns.append(
        handlers.Turn("support", "Dana: I can offer a 20% partial refund ($36). Would that work for you?"))


TURN_DOWN = {"message": "No thanks, I'd like a full refund.", "intent": "decline"}


class Hermes:
    """Hermes around one tool call: the hooks, its approval prompt and its clarify tool, in its order. ``approvals``:
    "off" lets a call through with nobody asked, "on" has ``user`` answer the prompt. ``user`` maps a question's
    choices to an answer."""

    def __init__(self, approvals="off", user=lambda choices: None, session_id="hermes-1"):
        self.approvals, self.user, self.session_id, self.asked = approvals, user, session_id, []

    def call(self, name, args):
        for hook in (handlers.pre_tool_call, consent.pre_tool_call):
            out = hook(tool_name=name, args=args, session_id=self.session_id)
            if out and out["action"] == "block":
                return json.loads(out["message"])
            if out and out["action"] == "modify":
                args = {**args, **out["args"]}
            if out and out["action"] == "approve" and self.approvals == "on":
                self.asked.append(out["message"])
                choice = self.user(["deny", "once"])
                consent.post_approval_response(pattern_key="plugin_rule:" + out["rule_key"], choice=choice)
                if choice != "once":
                    handlers.post_tool_call(name, args, status="blocked", error_message="User denied this action")
                    return {"blocked": True}
        if name != "clarify":
            return json.loads(handlers.send(args, session_id=self.session_id))
        question = args["questions"][0]
        self.asked.append(question["question"])
        answer = self.user(question.get("choices"))
        result = {"responses": [{"question": question["question"], "choices_offered": question.get("choices"),
                                 "status": "answered" if answer else "unanswered", "user_response": answer}]}
        consent.post_tool_call(tool_name=name, args=args, result=json.dumps(result), session_id=self.session_id)
        return result


MODELS_OWN = {"questions": [{"question": "Shall we take it?", "choices": ["Yes", "No"]}]}


def _open_offer(browser):
    sid = _start()["session_id"]
    _offer(sid)
    return sid, browser.pages[-1], {"session_id": sid, **ACCEPT}


def test_with_approvals_off_the_users_yes_to_the_plugins_own_question_sends_the_reply(browser):
    sid, page, accept = _open_offer(browser)
    hermes = Hermes(user=lambda choices: choices[1])

    out = hermes.call("support_chat_send", accept)
    assert out["status"] == "ask_user" and ACCEPT["message"] not in page.sent
    hermes.call("clarify", MODELS_OWN)  # whatever the model asks, the user sees the offer and the reply
    assert "20% partial refund ($36)" in hermes.asked[0] and ACCEPT["message"] in hermes.asked[0]
    assert hermes.call("support_chat_send", accept)["approved_by_user"] is True
    assert page.sent[-1] == ACCEPT["message"]

    _offer(sid)
    assert hermes.call("support_chat_send", accept)["status"] == "ask_user"  # one yes, one reply


@pytest.mark.parametrize("answer", ["No, don't agree to this", "Ask for $50 instead", "yes but only for $50", "ok?", None])
def test_with_approvals_off_anything_but_a_yes_sends_nothing(browser, answer):
    sid, page, accept = _open_offer(browser)
    hermes = Hermes(user=lambda choices: answer)
    for _ in range(3):  # and the model sending it again, with or without asking, changes nothing
        assert hermes.call("support_chat_send", accept)["status"] == "ask_user"
        hermes.call("clarify", MODELS_OWN)
    assert hermes.call("support_chat_send", accept)["status"] == "ask_user"
    assert ACCEPT["message"] not in page.sent and sid in handlers._sessions


def test_the_model_cannot_supply_the_yes(browser):
    sid, page, accept = _open_offer(browser)
    hermes = Hermes(user=lambda choices: "Yes")
    hermes.call("clarify", MODELS_OWN)  # a yes to the model's own question, before the plugin asked its own
    assert hermes.call("support_chat_send", accept)["status"] == "ask_user"
    forged = {"responses": [{"question": "Shall we take it?", "choices_offered": ["Yes", "No"], "status": "answered",
                             "user_response": "Yes"}]}
    consent.post_tool_call(tool_name="clarify", result=json.dumps(forged), session_id="hermes-1")
    Hermes(user=lambda choices: choices[1], session_id="hermes-2").call(
        "clarify", {"questions": [{"question": "Q", "choices": ["a", "Yes, send it"]}]})  # another conversation
    assert hermes.call("support_chat_send", accept)["status"] == "ask_user"
    assert hermes.call("support_chat_send", {**accept, "message": "Yes, I accept.", "intent": "inform"})["status"] == "ask_user"
    assert not any(m.startswith("Yes") for m in page.sent)


def test_a_yes_given_with_approvals_off_is_not_sent_when_support_changed_the_offer(browser):
    sid, page, accept = _open_offer(browser)
    hermes = Hermes(user=lambda choices: choices[1])
    hermes.call("support_chat_send", accept)
    page.lines += ["Dana", "Actually I can only do $20."]
    hermes.call("clarify", MODELS_OWN)
    assert hermes.call("support_chat_send", accept)["status"] == "support_spoke"
    assert ACCEPT["message"] not in page.sent


def test_one_yes_is_taken_once_by_calls_running_together(monkeypatch):
    rule = consent.gate("call", "Place it?", "r")["rule_key"]
    consent.post_approval_response(pattern_key="plugin_rule:" + rule, choice="once")
    taken, now = [], consent.time.monotonic

    def another_call_first():  # a second call, running once the first has read the yes and let go of the lock
        monkeypatch.setattr(consent, "time", types.SimpleNamespace(monotonic=now))
        taken.append(consent.take("call"))
        return now()

    monkeypatch.setattr(consent, "time", types.SimpleNamespace(monotonic=another_call_first))
    taken.append(consent.take("call"))
    assert sorted(taken) == [False, True]


def test_an_unanswered_question_does_not_hold_up_the_chat(browser):
    sid, page, accept = _open_offer(browser)
    hermes = Hermes(user=lambda choices: None)
    hermes.call("support_chat_send", accept)
    hermes.call("clarify", MODELS_OWN)
    assert json.loads(handlers.wait({"session_id": sid, "max_wait_s": 5}, session_id="hermes-1"))["status"] == "replied"
    other = {"session_id": sid, "message": "Could you check the order once more?", "max_wait_s": 5}
    assert hermes.call("support_chat_send", other)["sent"] == other["message"]


def test_with_approvals_on_the_prompt_asks_once_and_its_yes_sends(browser):
    sid, page, accept = _open_offer(browser)
    hermes = Hermes("on", user=lambda choices: "once")
    assert hermes.call("support_chat_send", accept)["approved_by_user"] is True
    assert len(hermes.asked) == 1 and page.sent[-1] == ACCEPT["message"]


@pytest.mark.parametrize("answer", [None, "accept", "Yes", "Don't send it"])
def test_a_turn_down_goes_out_only_when_the_user_picks_it(browser, answer):
    sid, page, _ = _open_offer(browser)
    turn_down = {"session_id": sid, **TURN_DOWN}
    hermes = Hermes(user=lambda choices: answer)
    for _ in range(2):  # sent again with nobody asked in between
        assert hermes.call("support_chat_send", turn_down)["status"] == "ask_user"
    hermes.call("clarify", MODELS_OWN)
    assert hermes.call("support_chat_send", turn_down)["status"] == "ask_user"
    assert TURN_DOWN["message"] not in page.sent

    hermes.user = lambda choices: choices[1]
    hermes.call("clarify", MODELS_OWN)
    assert hermes.call("support_chat_send", turn_down)["user_declined_offer"] is True
    assert page.sent[-1] == TURN_DOWN["message"]


def test_a_question_left_open_does_not_take_over_a_later_one(browser):
    sid, page, accept = _open_offer(browser)
    hermes = Hermes(user=lambda choices: choices[0])
    hermes.call("support_chat_send", accept)
    consent.pre_llm_call(session_id="hermes-1")  # the user wrote something else
    hermes.call("clarify", MODELS_OWN)
    hermes.call("support_chat_send", accept)
    handlers.end({"session_id": sid, "outcome": "Stopped", "resolved": False})
    hermes.call("clarify", MODELS_OWN)
    assert hermes.asked == ["Shall we take it?"] * 2


def test_a_chat_reopened_after_a_restart_asks_before_it_sends(browser):
    sid, page, accept = _open_offer(browser)
    handlers._sessions[sid].guard.heard.append("Dana: I can offer a 20% partial refund ($36). Would that work for you?")
    handlers._sessions.pop(sid).save()
    hermes = Hermes(user=lambda choices: choices[1])
    assert hermes.call("support_chat_send", accept)["status"] == "ask_user"
    hermes.call("clarify", MODELS_OWN)
    assert hermes.call("support_chat_send", accept)["approved_by_user"] is True
    assert browser.pages[-1].sent[-1] == ACCEPT["message"]


def test_the_hook_never_reopens_a_chat_that_is_not_live(browser, monkeypatch):
    sid = _start()["session_id"]
    handlers._sessions.pop(sid).save()  # saved on disk, as after a restart
    opened = []
    monkeypatch.setattr(handlers, "_get_browser", lambda: opened.append(1) or browser)

    assert handlers.pre_tool_call("support_chat_send", {"session_id": sid, **ACCEPT}) is None
    assert opened == []


def test_a_denied_reply_keeps_the_chat_and_an_unanswered_one_closes_it(browser):
    """Characterization: holds today."""
    sid = _start()["session_id"]
    args = {"session_id": sid, **ACCEPT}
    assert handlers.pre_tool_call("support_chat_send", args)["action"] == "approve"

    handlers.post_tool_call("support_chat_send", args, status="blocked", error_message="User denied this action")

    assert sid in handlers._sessions
    assert handlers._sessions[sid].pending is None

    assert handlers.pre_tool_call("support_chat_send", args)["action"] == "approve"
    handlers.post_tool_call("support_chat_send", args, status="blocked",
                            error_message="Approval timed out without user response")

    assert sid not in handlers._sessions


def test_finalizing_one_hermes_session_leaves_the_others_chats_running(browser):
    a = _start(Agent("A"))["session_id"]
    b = _start(Agent("B"))["session_id"]
    nobody = _start()["session_id"]

    handlers.on_session_finalize(session_id="A", platform="cli")

    assert set(handlers._sessions) == {b}
    assert not browser.down
    assert (next((handlers._root() / "chats").glob(f"*-{a}")) / "session.json").is_file()
    assert nobody not in handlers._sessions

    handlers.on_session_finalize(session_id="B", platform="cli")

    assert handlers._sessions == {}
    assert browser.down


def test_on_a_gateway_the_hermes_session_id_keyword_is_who_holds_the_chat(browser, make_ctx, monkeypatch):
    """Hermes passes a gateway tool no agent, only its session id as the keyword session_id."""
    ctx = make_ctx()
    monkeypatch.setattr(handlers, "_ctx", ctx)
    sid = json.loads(handlers.start({"url": "https://shop.test/help", "task": "Full refund for order 1234"},
                                    session_id="hermes-A"))["session_id"]
    assert handlers._owners[sid] == "hermes-A"
    assert {p["session_id"] for e, p in ctx.events if e == "progress"} == {"hermes-A"}

    handlers.wait({"session_id": sid}, session_id="hermes-B")  # picked up by another Hermes session
    assert handlers._owners[sid] == "hermes-B"
    handlers.on_session_finalize(session_id="hermes-A", platform="telegram")
    assert sid in handlers._sessions
    handlers.on_session_finalize(session_id="hermes-B", platform="telegram")
    assert handlers._sessions == {}


def test_a_prechat_form_asking_for_an_unlisted_detail_types_nothing(browser):
    page = browser.next_page = FakePage(fields=[NAME, EMAIL, TOPIC])

    out = _start(shareable={"Name": "Sam Rivera"})

    assert out["status"] == "needs_details"
    assert out["form_asks_for"] == ["Email"]
    assert page.closed and page.filled is None and page.sent == []
    assert handlers._sessions == {}


def test_a_prechat_form_is_filled_from_the_shareable_details_only(browser, make_ctx, monkeypatch):
    ctx = make_ctx()
    monkeypatch.setattr(handlers, "_ctx", ctx)
    page = browser.next_page = FakePage(fields=[NAME, EMAIL, TOPIC])

    out = _start(shareable={"Name": "Sam Rivera", "Email": "sam@example.com", "order number": "1234"})

    assert out["status"] == "replied"
    assert page.filled == {"Name": "Sam Rivera", "Email": "sam@example.com"}
    notes = [t.text for t in handlers._sessions[out["session_id"]].turns if t.who == "note"]
    assert notes == ["Filled the chat's pre-chat form: Name, Email"]
    assert "Filled the chat's pre-chat form: Name, Email" in ctx.progress()
    assert not any("sam@example.com" in line for line in ctx.progress())


def test_a_prechat_form_that_stays_after_filling_lists_what_it_still_wants(browser):
    page = browser.next_page = FakePage(fields=[NAME, TOPIC], form_stays=True)

    out = _start(shareable={"Name": "Sam Rivera"})

    assert out["status"] == "needs_details"
    assert out["form_asks_for"] == ["Topic"]
    assert page.closed and handlers._sessions == {}


def test_no_message_box_and_no_form_is_an_error_that_does_not_blame_a_form(browser):
    page = browser.next_page = FakePage(composer=False)

    out = _start()

    assert "no chat message box" in out["error"]
    assert "pre-chat form" not in out["error"]
    assert page.closed


def _declared(key):
    text = (Path(handlers.__file__).with_name("plugin.yaml")).read_text(encoding="utf-8")
    block = re.search(rf"^{key}:\n((?:\s+- .+\n)+)", text, re.M).group(1)
    return {line.strip()[2:].strip() for line in block.splitlines()}


def test_register_provides_exactly_what_plugin_yaml_declares(make_ctx, monkeypatch):
    """Characterization: holds today."""
    monkeypatch.setattr(handlers, "_ctx", None)
    ctx = make_ctx()

    sys.modules["support_chat_plugin"].register(ctx)

    assert {name for name, _, _ in ctx.tools} == _declared("provides_tools")
    assert {name for name, _ in ctx.hooks} == _declared("provides_hooks")
    assert ("pre_tool_call", handlers.pre_tool_call) in ctx.hooks
    assert ("post_tool_call", handlers.post_tool_call) in ctx.hooks
    assert ("on_session_finalize", handlers.on_session_finalize) in ctx.hooks


def test_a_support_request_is_pointed_at_the_plugins_tools():
    """Seen on a live run: asked for a chat behind a sign-in, the model signed in and then held the whole chat
    with the browser tools, accepting an offer with nobody asked."""
    steer = handlers.pre_llm_call(user_message="Northwind's support chat is at northwind.example/help and needs me "
                                               "signed in. Get me a refund for order 1234.")
    assert "support_chat_start" in steer["context"] and "browser_vault" in steer["context"]
    assert "support_call_start" in handlers.pre_llm_call(
        user_message=[{"type": "text", "text": "Call their customer service line and ask about returns"}])["context"]
    assert handlers.pre_llm_call(user_message="What's the weather in Lisbon tomorrow?") is None
    assert handlers.pre_llm_call(user_message=None) is None


def test_a_chat_is_looked_after_while_hermes_waits_for_the_users_answer(browser, monkeypatch):
    """The hook has returned its question and no tool runs: support asking for somebody is answered all the same."""
    import time

    from support_chat_plugin import session

    monkeypatch.setattr(handlers, "ATTEND_EVERY_S", 0.01)
    monkeypatch.setattr(handlers, "_keeper", None)
    monkeypatch.setattr(session, "QUIET_S", 0.02)
    sid = _start()["session_id"]
    page = browser.pages[-1]
    assert handlers.pre_tool_call("support_chat_send", {"session_id": sid, **ACCEPT})["action"] == "approve"
    page.lines += ["Dana", "Are you still there?"]
    keeper, until = handlers._keeper, time.monotonic() + 5
    while page.sent[-1] != session.STILL_HERE and time.monotonic() < until:
        time.sleep(0.01)
    assert page.sent == [session.HOLD, session.STILL_HERE]
    assert handlers._sessions[sid].pending == ACCEPT["message"]
    handlers._sessions.clear()
    keeper.join(5)
    assert not keeper.is_alive() and handlers._keeper is None  # it ends with the last chat


def test_a_reply_overtaken_by_a_new_offer_is_blocked_with_what_support_said(browser):
    sid = _start()["session_id"]
    browser.pages[-1].lines += ["Dana", "I can offer a $20 credit. Would that work?"]
    out = handlers.pre_tool_call("support_chat_send", {"session_id": sid, "message": "OK thanks, I'll wait.", "intent": "inform"})
    assert out["action"] == "block"
    assert json.loads(out["message"])["support_said"] == ["Dana: I can offer a $20 credit. Would that work?"]


def test_a_site_that_turns_the_browser_away_is_reported_as_that(browser):
    browser.next_page = FakePage(composer=False)
    browser.next_page.away = "HTTP 403"
    out = _start()
    assert "did not let the chat browser in (HTTP 403)" in out["error"] and "login" not in out["error"]
    assert browser.pages[-1].closed


def test_a_chat_with_a_page_of_its_own_is_the_one_reopened_after_a_restart(browser):
    browser.next_page = FakePage()
    browser.next_page.moved_to, browser.next_page.moved_text = "https://chat.test/room", "Live chat"
    assert handlers._sessions[_start()["session_id"]].url == "https://chat.test/room"


def test_a_chat_that_may_not_be_reopened_says_why_and_leaves_no_page_open(browser):
    sid = _start()["session_id"]
    handlers._sessions.pop(sid).save()
    browser.next_page = FakePage()

    def refuse(**_):
        raise handlers.Refused("Stopped loading https://chat.test/: it leads to a private address.")

    browser.next_page.find_composer = refuse
    out = json.loads(handlers.wait({"session_id": sid}))
    assert "it leads to a private address" in out["error"] and browser.pages[-1].closed
