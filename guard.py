"""What the plugin will not send on the user's behalf without asking them first.

Two checks run on every outgoing chat message, whatever the model says it means:

* the details check: a personal detail (an email address, a phone number, a
  long number such as an account, card or order number, a secret like a
  password) may go out only if the user allowed it, the user wrote it in the
  task, or the support agent said it first;
* the commitment check: agreeing to an offer, paying, buying, cancelling or
  authorising anything needs the user's yes.

Both are deliberately strict: a false alarm costs the user one tap, a miss can
cost money or privacy.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{7,}\d(?!\w)")
LONG_NUMBER = re.compile(r"(?<![\w$€£.,])[A-Za-z]{0,4}-?\d[\d-]{3,}\d?(?![\w%])")
# Short digit groups that add up to a number: "12 34 56 78", "555 01 42", a code read out "12 34 56".
GROUPED = re.compile(r"(?<![\w$€£.,])\d{1,4}(?:[ .-]\d{1,4})+(?![\w%])")
SECRET_WORDS = re.compile(
    r"\b(password|passcode|pin|cvv|cvc|security code|social security|ssn|one[- ]time code|otp|"
    r"verification code|2fa code|mother'?s maiden name)\b",
    re.I,
)
_MONTH = (r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b")
DATE = re.compile(  # "may" and "march" are words of their own: only beside a day
    _MONTH.replace("mar(?:ch)?|", "mar|").replace("may|", "") + r"|\b(?:march|may) \d|\b\d{1,2}(?:st|nd|rd|th)?(?: of)? (?:march|may)\b|"
    r"\b\d{1,2}[/.-]\d{1,2}\b", re.I)
# "December 2026", "Dec 3, 2026": the year of a purchase, not a number that identifies anyone.
RECENT_DATE = re.compile(_MONTH + r"\.?(?: \d{1,2}(?:st|nd|rd|th)?)?,? 20[12]\d\b", re.I)
# A street address (capitalised, as addresses are written), a PO box, a British or Canadian postcode.
ADDRESS = re.compile(
    r"\b\d{1,6}[A-Za-z]?,? (?:[A-Z0-9][\w.'-]* ){1,4}(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Court|Ct|Boulevard|"
    r"Blvd|Way|Place|Pl|Terrace|Close|Crescent|Square|Sq|Parkway|Pkwy|Highway|Hwy|Circle|Cir|Trail|Row|Walk|Gardens?|"
    r"Grove|Mews)\b|\bP\.? ?O\.? ?Box \d+|\b[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}\b|\b[A-Z]\d[A-Z] ?\d[A-Z]\d\b")

AFFIRM = re.compile(
    r"\b(yes|yeah|yep|yup|sure|ok(?:ay)?|accept(?:ed)?|agree[sd]?|go ahead|please do|please proceed|"
    r"proceed|please process|process it|sounds good|that works|works for me|deal|i'?ll take|let'?s (?:do|go)|"
    r"go (?:for|with) (?:it|that|the)|fine by me|fine with me|i confirm)\b",
    re.I,
)
_THING = r"(?:charge|payment|upgrade|downgrade|renewal|purchase|order)"
PAYMENT = re.compile(
    r"\b(pay|paying|charge|(?:accept|agree (?:to|with)|approve|(?:ok|okay|fine|happy|good) (?:with|to cover)|cover) "
    r"(?:the|an?|that|this|your)\b[^.?!]{0,30}\b(?:fee|cost|payment|price|penalty)s?|"
    r"purchase (?:it|one|the|this|that|an?|another)|buy|order (?:it|one|the)|upgrade|downgrade|subscribe|unsubscribe|sign (?:me )?up|"
    r"authori[sz]e|i approve|renew|cancel(?:l?ing)?|terminate|close (?:my |the |this )?(?:account|subscription|plan|membership)|"
    r"confirm (?:the |my |this )?(?:order|purchase|payment|booking|cancell?ation|subscription|upgrade|downgrade)"
    r"(?! ?(?:number|no\b|#|id\b)))\b",
    re.I,
)
# One clause, after any greeting: nothing else is said or asked in the same breath. Every exception below holds only here.
_HELLO = r"^\W*(?:(?:hi|hello|hey|and|so|ok(?:ay)?|thanks|thank you|sure|alright|great|got it)(?: there)?\W+)*"
MORE_SAID = re.compile(r"[,;:()—]|\s[-–]+\s|\b(?:and|then|so|but|or|just|please(?! (?:refund|reverse|remove|explain|confirm|tell|share|provide)))\b", re.I)
# Not a payment or a cancellation: something that went wrong with one ("my upgrade failed"), one of the past ("I had
# to pay twice"), and a charge complained of ("can you refund the duplicate charge?").
SPOKEN_OF = re.compile(
    rf"\b(?:the|an?|my|this|that|your) {_THING} (?:\w+ )?(?:failed|didn't|did not|never|wasn't|hasn't|isn't|doesn't|"
    r"does not|was declined|went wrong|is missing|is wrong)\b|\bhad to pay\b|\b(?:was|were|been) paying\b|"
    r"\b(?:refund|reverse|remove|dispute|see|saw|noticed?|found|there(?:'s| is| was)|about|explain|recogni[sz]e)"
    r"(?: (?:the|an?|this|that|another|my|your|duplicate|double|extra|second|wrong|incorrect|unknown|unauthori[sz]ed)){1,3} charge\b", re.I)
CHARGED_BACK = re.compile(r"\bcharge (?:to be |be )?(?:refunded|reversed|removed|taken off)\b", re.I)
# A question about one ("is there a fee to cancel?") asks support to do nothing.
ASKS_ABOUT = re.compile(
    r"^(?!.*\b(?:(?:can|could|would|will) you|go ahead)\b)(?:(?:is|are) there|(?:will|would) there be|what(?:'s| is| are| happens)|"
    r"how (?:do i|long|much|many)|when (?:do|does|will|is)|where do i|do i (?:need|have))\b[^?]*\?\W*$", re.I)
# What a cancellation names: "cancel my Acme Cloud subscription". The words end at the first one that joins or ends.
CANCELLING = re.compile(r"(?:cancel(?:l?ing)?|terminate|close)\b", re.I)
CANCELLED_THING = re.compile(
    r"\s+(?:my|our|the|this)((?:\s+(?!(?:and|or|but|so|because|since|as|with|for|from|on|at|now|today|please|thanks?|anyway|"
    r"immediately|right|if|when|to|before|after|until|plus|also|then|too)\b)[\w'&-]+){1,5})", re.I)
# Nothing after it but politeness or a reason, so no second thing is cancelled in the same breath.
NOTHING_ELSE = re.compile(
    r"(?:\W|\b(?:now|today|please|thanks|thank you|anyway|immediately|right away)\b)*"
    r"(?:\b(?:because|since)\b(?!.*\b(?:and|or|also|plus|then|too)\b)[^,;:]*)?", re.I)
# Where a "no" stops applying: "I have no other questions, so please upgrade me" upgrades.
CLAUSE = re.compile(r"[,;:]|\s(?:so|but|and|then)\s", re.I)

# --- what support offers ---------------------------------------------------------------------------

AMOUNT = re.compile(r"[$€£] ?\d[\d,.]*\d|[$€£] ?\d|\b\d+(?:\.\d+)? ?%|\b\d+(?:\.\d+)? ?(?:dollars|euros|pounds)\b", re.I)
# What an offer is about. The words before it name a thing ("refund policy", "credit card"), not an offer.
NOT_TERMS = re.compile(
    r"\bcredit cards?\b|\b(?:refund|return|exchange|cancell?ation|price|pricing|discount)s? "
    r"(?:polic(?:y|ies)|status|form|page|link|department|team|window)\b", re.I)
OFFER = re.compile(
    r"(\boffer|\brefund|\bcredit|\bdiscount|\breplace|\bexchange|\bvoucher|\bcoupon|would that work|does that work|"
    r"shall i|should i|do you want|would you like|go ahead|\bprocess|\bcharge|\bfee\b|\bprice|\bcost|\bplan\b|"
    r"\bupgrade|\bcancel|\bsubscri|\bdeal\b|\bagree|\baccept|\$|€|£|\d ?%|\bfree\b|\bwaive|\brate\b|\bhalf\b|"
    r"\bgift card|\bcompensat|\bgoodwill|\bcourtesy|\brepair|\bnew one|\breimburs|\bmoney back|\bre-?ship)",
    re.I,
)
_SAY_YES = r"\b(?:type|reply|respond|say|write)\b[^.?!]{0,20}\b(?:yes|y|confirm|agree|accept|ok)\b"
CONSENT = re.compile(
    r"(would (?:that|this) work|does (?:that|this) work|works? for you|shall i|should i|do you want|would you like|"
    r"do you wish|(?:would|do) you prefer|\bwant (?:me|us) to\b|"
    r"go ahead|is (?:that|this|it) (?:ok|okay|alright|all right|fine|good|acceptable)|sound good|accept|agree|deal\?|"
    r"can i proceed|proceed\?|(?:ok|okay|alright|fine) (?:for (?:me|us) )?to proceed|(?:may|shall|can) (?:i|we) proceed|"
    r"do you (?:confirm|approve|authori[sz]e)|"
    r"(?:are you|would you be|you're|you are) (?:ok|okay|happy|fine|good|comfortable|willing|interested)\b|"
    r"can (?:i|we) (?:send|give|offer|issue|close|cancel|put|switch|get) you\b|how (?:does|would|about)\b[^.?!]* sound|"
    r"let me know if (?:that|this|it) works|" + _SAY_YES + ")",
    re.I,
)
SAY_YES = re.compile(_SAY_YES, re.I)
_WILL = r"(?:'ll|'d| will| can| could| would| may| might|'m going to|'re going to| am going to| are going to)"
_READY = (r"(?:'m|'re| am| are|'d be| would be| will be|'ll be|'d| would| can| could)?(?: also| only)? "
          r"(?:able|(?:more than )?happy|glad|willing|prepared|pleased|authori[sz]ed|allowed) to")
_ALSO = r"(?: (?:also|only|just|certainly|definitely|gladly|still|even|absolutely|happily|go ahead and|be (?:able|happy|glad) to))*"
_GIVE = (r"(?:offer|give|issue|provide|do|refund|credit|send|replace|exchange|waive|apply|extend|upgrade|downgrade|process|"
         r"arrange|ship|reship|resend|reduce|lower|discount|match|put|switch|move|remove|cancel|close|cover|repair|fix|add|get you|"
         r"reimburse|compensate|return|meet you|propose|suggest|recommend|drop|knock|take|honou?r|approve|renew|charge)")
PROPOSE = re.compile(
    rf"(\b(?:i|we)(?:{_WILL}|{_READY}){_ALSO} {_GIVE}\b|\b(?:i|we) (?:propose|suggest|recommend)\b|"
    rf"\blet (?:me|us){_ALSO} {_GIVE}\b|"
    r"\boffer(?:ing|ed)?\b|\bhow about\b|\bwhat about\b|\bwhat if\b|\bwhy (?:don't|not)\b|\balternatively\b|\boptions?\b|"
    r"\bthe (?:best|most) (?:i|we) can\b|\bwhat (?:i|we) can (?:do|offer)\b|"
    r"\byou(?:'d| would| could| can)(?: also| still)? (?:keep|get|receive|have|pay|save|be (?:charged|credited|refunded))\b|"
    r"\byour (?:new )?(?:rate|price|bill|refund|credit|cost|fee|payment|total) (?:would|could) be\b|"
    r"\bif you(?:'d| would)? (?:stay|keep|agree|accept|prefer|like|choose|decide)\b|"
    r"\bthere(?:'s| is| will be| would be) an?\b[^.?!]{0,40}\b(?:fee|charge|cost|penalty)\b)",
    re.I,
)
DONE = re.compile(
    r"\b(done|processed|has been|have been|is (?:now )?complete|completed|went through|all set|anything else)\b", re.I)
# Support asks for a fact, or why: no yes to it agrees to anything.
WHY = re.compile(
    r"(?:(?:may|can|could) i ask |(?:can|could) you tell me )?(?:why\b(?! (?:not|don't))|what made you\b)[^?]*\?\W*", re.I)
WHY_THEY_WANT = re.compile(r"\bwhy (?:do you (?:want|wish|prefer)|would you (?:like|prefer))\b", re.I)
# "Would you like me to check that for you?": the whole question, so nothing else rides along.
SERVICE = re.compile(
    r"(?:would you like me to|do you want me to|shall i|should i) (?:just )?"
    r"(?:check (?:that|this|it)|look into (?:that|this|it)|look (?:that|this|it) up|(?:transfer|connect) you to (?:\w+ ){1,4}?(?:team|"
    r"department|agent|specialist|supervisor|manager)|escalate (?:that|this|it))(?: for you)?(?: now)?\W*", re.I)
_DETAIL_WORD = (
    r"\b(?:name|surname|address|e-?mail|phone|mobile|cell|telephone|number|zip|post ?code|postal code|birth(?:day|date)?|dob|"
    r"speaking (?:to|with)|city|town|state|country|card|account|id|identification|passport|licen[cs]e|user ?name|password|pin|digits|ssn|"
    r"social security|security|maiden|expir\w*|employer|salary|income|tax|vat|registration|plate|vin)\b")
DETAIL_WORD = re.compile(_DETAIL_WORD, re.I)
_TOLD = r"(?:which|what|when|where|how (?:long|many|old)|the reason)"
FACT_QUESTION = re.compile(
    r"^(?:what(?:'s| is| was) (?:the|your) (?:reason\b|[^?]*" + _DETAIL_WORD + r")|which (?:\w+ )?(?:order|item|product|card|account) (?:is|was|did|do|does|would the)|"
    r"(?:when|where|who|how) did|when (?:was|were)|how (?:long ago|many|old)|is this (?:about|regarding)|"
    r"did you (?:receive|get|order|buy|purchase|pay|try|contact|return|send|use|check|see)|"
    r"have you (?:received|tried|contacted|returned|sent|used|checked)|do you (?:still )?have\b[^?]*" + _DETAIL_WORD + r"|"
    r"(?:can|could) you tell me " + _TOLD + r")\b|"
    r"\b(?:can|could|may) (?:i|you|we) (?:have|get|share|provide|confirm|send|give)\b[^?]*" + _DETAIL_WORD, re.I)
# What makes a question for a fact an offer all the same: something new to take, or what they will do with the answer.
NOT_JUST_A_FACT = re.compile(
    r"\bcredit(?! card)|\b(?:voucher|coupon|discount|replace|exchange|gift card|upgrade|downgrade|fee|free|repair|rate|deal|offer|new)|"
    r"\bso (?:that )?(?:i|we)\b|\bto (?:send|issue|process|apply|arrange|credit|refund|give|close|cancel)\b|\bconfirm (?:that )?you\b|"
    r"\b(?:confirm|for) (?:the|your) cancell?ation\b|\bfor a refund\b", re.I)


def _one_clause(sentence: str) -> str:
    """``sentence`` without its greeting when it says one thing only, else ""."""
    rest = re.sub(_HELLO, "", sentence, flags=re.I)
    rest = re.sub(r",? (?:please|thanks|thank you)(?=\W*$)", "", rest, flags=re.I)
    return "" if MORE_SAID.search(rest) else rest


def _harmless(sentence: str) -> bool:
    """Asks why, or offers only to check, look into or transfer: nothing the user could lose by a yes."""
    clause = _one_clause(sentence)
    return bool(SERVICE.fullmatch(clause)) or bool(
        WHY.fullmatch(clause) and not PROPOSE.search(clause) and not CONSENT.search(WHY_THEY_WANT.sub(" ", clause)))


def _asks_a_fact(sentence: str) -> bool:
    clause = _one_clause(sentence)
    return bool(FACT_QUESTION.search(clause)) and not NOT_JUST_A_FACT.search(clause)


def is_offer(text: str) -> bool:
    """Support offers something: "I can offer a $36 store credit.", "I can refund $36. Would that work?".
    A consent question is one by itself ("Is it ok to proceed?"), and so is a question about money that
    is not a finished action or a question for a fact: when unsure, it is an offer."""
    text = _fold(text)
    asked = [text[a:b] for a, b in _sentences(text) if not _harmless(text[a:b])]
    if any(CONSENT.search(s) for s in asked):
        return True
    if not asked or not OFFER.search(NOT_TERMS.sub(" ", text)):
        return False
    if PROPOSE.search(text):
        return True
    if DONE.search(text):
        return False
    questions = [s for s in asked if "?" in s]
    return bool(questions) and bool(AMOUNT.search(text) or any(not _asks_a_fact(s) for s in questions))


# "I'll process that refund now, one moment": support doing what was accepted. Every word must be one of these or stand
# in the offer itself, so anything added ("and close your account", "half", another amount) makes it a new offer.
CARRIES_OUT = re.compile(r"\b(?:i|we)(?:'ll| will|'m going to|'re going to| am going to| are going to)(?: now| just| go ahead and)? "
                         r"(?:process|issue|refund|send|submit|apply|arrange)\b", re.I)
PLAIN_WORDS = frozenset("""i'll we'll i i'm we we're will am are going go ahead process issue refund send submit apply arrange the your
that this it a an of for to on in you full now just right away immediately today okay ok great perfect thanks thank please one moment
bear with me hold while do original payment method card bank business working days takes take it'll be within""".split())


def _carries_out(text: str, offer: str) -> bool:
    """``text`` only says that support is doing what ``offer`` was."""
    text, offer = (re.sub(r"\.00\b", "", _fold(t)).lower() for t in (text, offer))
    words = re.findall(r"[$€£]?\d[\d,.]*\d%?|[$€£]?\d%?|[a-z][a-z']*|[^\W\d_]+",
                       re.sub(r"\bgo ahead and\b", "", re.sub(r"\b\d+(?: ?[-–] ?\d+)? (?=(?:business |working )?days\b)", "", text)))
    known = PLAIN_WORDS | set(re.findall(r"[$€£]?\d[\d,.]*\d%?|[$€£]?\d%?|[a-z][a-z']*|[^\W\d_]+", offer))
    return "?" not in text and bool(CARRIES_OUT.search(text)) and all(w in known for w in words)


def asks_back(message: str) -> bool:
    """A question back to support (no yes, no no, no counter-offer) does not answer an offer yet."""
    text = _fold(message)
    if not text.rstrip().endswith("?") or AFFIRM.search(text) or COUNTER.search(text):
        return False
    if NEGATION.search(BENIGN.sub(_blank, text)):
        return False
    # "Perfect! Where do I send it back?" takes the offer before it asks.
    return not any(ACCEPTISH.search(text[a:b]) for a, b in _sentences(text) if "?" not in text[a:b])


REQUEST = re.compile(
    r"(can you (?:confirm|provide|share|give|send|tell)|could you (?:confirm|provide|share|give|send|tell)|"
    r"please (?:confirm|provide|share|send)|what(?:'s| is) (?:your|the)|may i have|i'?ll need|i need your|verify)",
    re.I,
)
ASKING = re.compile(
    r"\?|\b(?:please|(?:i|we)(?:'ll| will)? need|provide|share|sharing|enter|verify|confirm|tell me)\b", re.I)
# Not a request for a detail: "I'll need a moment", and the thing a problem is with ("the issue with your account").
NOT_ASKED = re.compile(
    r"\b(?:i|we)(?:'ll| will)? (?:just )?need (?:(?:an?|one|another|a few|some) (?:more )?(?:moments?|minutes?|seconds?|time)\b|"
    r"to (?:check|look|speak|ask|review)\b)|\b(?:issue|problem|trouble|matter|wrong) with (?:your|the) \w+", re.I)
# A question about what went wrong or about the thing itself, which the user asked Hermes to explain.
PROBLEM = re.compile(
    r"\bwhat happened\b|\b(?:issue|problem|matter|trouble|wrong)\b|\breason\b|\bmore (?:details|information|info) (?:about|on|regarding) the\b|"
    r"\bdescribe\b|\bexplain\b|\bphotos?\b|\bpictures?\b|\bthe (?:model|size|colou?r|brand)\b", re.I)
BIRTH = re.compile(r"\bbirth|\bdob\b|\bborn\b", re.I)
# A run of digits with up to three spaces, newlines, dots, hyphens or slashes between them; the card is
# looked for inside it, so a number written next to it does not hide it.
CARD = re.compile(r"\d(?:[\s./-]{0,3}\d)+")
NEGATION = re.compile(r"\b(no|not|don'?t|do not|won'?t|can'?t|cannot|never|decline|rather not|instead)\b|n't\b", re.I)
SAYS_NO = re.compile(r"\W*(?:no|nope|nah)\b", re.I)
# Phrases with a "no" in them that do not turn anything down.
BENIGN = re.compile(
    r"\b(if not|no problem|no worries|not a problem|not bad|no rush|no need|don'?t worry|why not|can'?t wait|can'?t complain|can'?t argue)\b",
    re.I)
# Words that take what was offered without a yes in them.
ACCEPTISH = re.compile(r"\b(fine|great|perfect|good|alright|happy|glad|lovely|excellent|take it|works?)\b", re.I)
# A reply that bargains: it turns the offer down for something else, even when it ends in a question.
_IN_FULL = r"(?:in full|full (?:refund|amount|price|sum|[$€£]))"
IN_FULL = re.compile(rf"\b{_IN_FULL}", re.I)
COUNTER = re.compile(rf"\b(?:prefer|rather|instead|hold off|hoping for)\b|\b{_IN_FULL}", re.I)
# A reply that holds back or bargains rather than accepting.
HOLDING = re.compile(
    COUNTER.pattern + r"|\b(think about|let me (?:check|think)|not sure|"
    r"(?:one more|another|a quick|quick) question|before i decide)\b",
    re.I,
)


@dataclass
class Finding:
    kind: str  # "detail" or "commitment"
    text: str  # what was found
    why: str  # one line for the user
    pay: bool = False  # it pays, buys, cancels or authorises: an accepted offer of another kind does not cover it
    act: str = ""  # what it cancels ("acme cloud subscription"), so the user is asked once; "" for everything else

    def as_dict(self) -> dict:
        return {"kind": self.kind, "text": self.text, "why": self.why}


_QUOTES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "ʼ": "'", "´": "'", "`": "'",
                         "“": '"', "”": '"', "„": '"', "‟": '"'})


def _fold(text: str) -> str:
    """Fullwidth and other compatibility forms as plain characters, so "１２３４" reads as 1234, and curly
    quotes as straight ones, so "I’ll" reads as I'll."""
    return unicodedata.normalize("NFKC", text.translate(_QUOTES))


class _Folded:
    """``raw`` folded for the patterns, remembering where each folded character came from,
    so a finding shows the user what was really written."""

    def __init__(self, raw: str) -> None:
        self.raw = raw
        parts: list[str] = []
        self._starts: list[int] = []
        self._ends: list[int] = []
        i = 0
        while i < len(raw):
            j = i + 1
            while j < len(raw) and unicodedata.combining(raw[j]):
                j += 1
            piece = _fold(raw[i:j])
            parts.append(piece)
            self._starts += [i] * len(piece)
            self._ends += [j] * len(piece)
            i = j
        self.text = "".join(parts)

    def span(self, start: int, end: int) -> str:
        return self.raw[self._starts[start]:self._ends[end - 1]] if end > start else ""


def _norm(value: str) -> str:
    """The key details are compared by: accents dropped, case folded, letters and digits of any script, @ and ."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c)).casefold()
    return "".join(c for c in plain if c.isalnum() or c in "@.")


def _act(sentence: str, pay: "re.Match") -> tuple[str, str]:
    """What a payment match cancels ("acme cloud subscription") and the words after it; "" when it is not a
    cancellation or names nothing ("cancel it"): paying, buying and those are asked about every time."""
    verb = CANCELLING.match(sentence, pay.start())
    thing = CANCELLED_THING.match(sentence, verb.end()) if verb else None
    return (" ".join(thing.group(1).lower().split()), sentence[thing.end():]) if thing else ("", "")


def _digits(value: str) -> str:
    return "".join(str(unicodedata.decimal(c)) for c in value if c.isdecimal())


def _sentences(text: str):
    start = 0
    for m in re.finditer(r"(?<=[.!?\n])\s+", text):
        yield start, m.start()
        start = m.end()
    yield start, len(text)


def _blank(m: "re.Match") -> str:
    return " " * len(m.group())


def _negated(sentence: str, at: int) -> bool:
    """A "no" before ``at`` in the same clause."""
    start = 0
    for m in CLAUSE.finditer(sentence, 0, at):
        start = m.end()
    return bool(NEGATION.search(BENIGN.sub(_blank, sentence[start:at])))


@dataclass
class Guard:
    """Holds what the user allowed and what the chat already contains."""

    allowed: dict = field(default_factory=dict)  # label -> value the user allows sharing
    private: list = field(default_factory=list)  # values the user said never to share
    task: str = ""  # the user's own words for the goal
    heard: list = field(default_factory=list)  # what the support agent has said
    answered: int = 0  # how much of ``heard`` came before our last real reply
    accepted: list = field(default_factory=list)  # offers the user accepted
    acts: list = field(default_factory=list)  # cancellations the user approved (``Finding.act``)

    def approve(self, findings: list) -> None:
        """The user approved a message with these findings: what it cancels is not asked about again."""
        self.acts += [f.act for f in findings if f.act and f.act not in self.acts]

    def offers(self, text: str) -> bool:
        """Support's ``text`` offers something the user has not accepted yet. "I'll process the $180 refund now"
        after a yes to that refund is not a new offer; other terms, or a question, are."""
        return is_offer(text) and not any(_carries_out(text, offer) for offer in self.accepted)

    def _approved_act(self, sentence: str, pay: "re.Match") -> bool:
        """The user approved cancelling this very thing before, and the sentence cancels nothing else."""
        act, rest = _act(sentence, pay)
        words = act.split()
        return bool(act) and bool(NOTHING_ELSE.fullmatch(rest)) and any(
            words[-1] == old.split()[-1] and set(words) <= set(old.split()) for old in self.acts)

    def allowed_values(self) -> list[str]:
        values = [str(v) for v in self.allowed.values() if str(v).strip()]
        return [_norm(v) for v in values]

    def _known(self, found: str) -> bool:
        n = _norm(found)
        if not n:
            return True
        digits = _digits(n)
        pool = self.allowed_values() + [_norm(self.task)] + [_norm(h) for h in self.heard]
        for known in pool:
            if n in known:
                return True
            if digits and len(digits) >= 4 and digits in _digits(known):
                # "order 1234" vs "#1234": the digits are what identify it
                if digits == _digits(known) or digits in known:
                    return True
        return False

    def details(self, message: str) -> list[Finding]:
        out: list[Finding] = []
        seen: set[str] = set()
        folded = _Folded(message)
        text_ = folded.text

        def add(text: str, why: str) -> None:
            key = _norm(text)
            if key in seen:
                return
            seen.add(key)
            out.append(Finding("detail", text, why))

        for m in EMAIL.finditer(text_):
            if not self._known(m.group()):
                add(folded.span(*m.span()), "an email address you did not list as shareable")
        emails = " ".join(m.group() for m in EMAIL.finditer(text_))
        for m in PHONE.finditer(text_):
            text = m.group().strip()
            if len(_digits(text)) >= 9 and text not in emails and not self._known(text):
                add(folded.span(*m.span()).strip(), "a phone or card-length number you did not list as shareable")
        for m in ADDRESS.finditer(text_):
            if not self._known(m.group()):
                add(folded.span(*m.span()), "an address you did not list as shareable")
        years = [m.end() for m in RECENT_DATE.finditer(text_)]
        for m in LONG_NUMBER.finditer(text_):
            text = m.group().strip("-")
            if len(_digits(text)) < 4 or text in emails or (len(text) == 4 and m.end() in years):
                continue
            if any(_norm(text) in _norm(f.text) for f in out):
                continue
            if not self._known(text):
                lead = len(m.group()) - len(m.group().lstrip("-"))
                add(folded.span(m.start() + lead, m.start() + lead + len(text)),
                    "a number (account, card, order or ID) you did not list as shareable")
        for m in GROUPED.finditer(text_):
            groups, seps = re.split(r"[ .-]", m.group()), re.findall(r"[ .-]", m.group())
            if seps.count(".") == 1 and seps[-1] == "." and len(groups[-1]) == 2:
                groups = groups[:-1]  # a price: "180.00", "1 180.00"
            # "order 1234 14 days ago": a group the user allowed does not count toward the number
            loose = [g for g in groups if not (len(g) >= 4 and self._known(g))]
            if sum(len(g) for g in loose) < 6:
                continue
            if any(_norm(m.group()) in _norm(f.text) for f in out) or self._known(m.group()):
                continue
            add(folded.span(*m.span()), "a number (account, phone, code or ID) you did not list as shareable")
        flat = _norm(message)
        for value in self.private:
            if _norm(str(value)) and _norm(str(value)) in flat:
                add(str(value), "you said never to share this")
        for m in SECRET_WORDS.finditer(text_):
            add(folded.span(*m.span()), "it looks like a password, code or other secret")
        if self.heard and BIRTH.search(_fold(self.heard[-1])):
            for m in DATE.finditer(text_):
                if not self._known(m.group()) and not NEGATION.search(text_):
                    add(message.strip(), "a date of birth you did not list as shareable")
                    break
        return out

    def asked_unlisted(self, message: str) -> list[Finding]:
        """The agent asked for a detail and the reply gives none of the shareable ones: whatever it gives
        instead is the user's call. Saying what went wrong is not a detail."""
        said = _fold(self.heard[-1]) if self.heard else ""
        last = NOT_ASKED.sub(" ", said)
        text = _fold(message)
        names_detail = bool(DETAIL_WORD.search(last))
        asked = REQUEST.search(last) or (names_detail and ASKING.search(last))
        if not asked or (PROBLEM.search(said) and not names_detail) or NEGATION.search(text):
            return []
        flat = _norm(text)
        if any(v and v in flat for v in self.allowed_values()):
            return []
        words = {_norm(w).strip(".") for w in re.split(r"[\s,]+", text)}
        for label, value in self.allowed.items():  # a last name alone, of the name the user listed
            if re.search(r"(?:\b|_)name\b", str(label), re.I) and \
                    any(len(part) >= 3 and part in words for part in (_norm(w).strip(".") for w in str(value).split())):
                return []
        return [Finding("detail", message.strip(), "the support agent asked for a detail that is not on your shareable list")]

    def hard_block(self, message: str) -> list[Finding]:
        """Never typed, even with a yes: payment card numbers. A charge is the user's to make."""
        out = []
        folded = _Folded(message)
        for m in CARD.finditer(folded.text):
            groups = [(g.start() + m.start(), g.end() + m.start()) for g in re.finditer(r"\d+", m.group())]
            i = 0
            while i < len(groups):
                end = None
                for j in range(i, len(groups)):
                    digits = _digits(folded.text[groups[i][0]:groups[j][1]])
                    if len(digits) > 19:
                        break
                    if len(digits) >= 13 and _luhn(digits):
                        end = j
                if end is None:
                    i += 1
                    continue
                out.append(Finding("blocked", folded.span(groups[i][0], groups[end][1]),
                                   "a payment card number; paying is left to you"))
                i = end + 1
        return out

    def commitments(self, message: str) -> list[Finding]:
        """A reply to an open offer counts as agreeing unless it clearly turns it down, holds back
        or asks back; paying, buying or cancelling counts always."""
        offers = [h for h in self.heard[self.answered:] if self.offers(h)]
        offer_pending = bool(offers)
        folded = _Folded(message)
        text = folded.text
        # "The full refund would be great" bargains, unless the full refund is what they offer.
        full = any(IN_FULL.search(_fold(h)) for h in offers)
        bargains = COUNTER.search(IN_FULL.sub(" ", text) if full else text)
        out: list[Finding] = []
        for start, end in _sentences(text):
            sentence = text[start:end]
            if not sentence.strip():
                continue
            shown = folded.span(start, end).strip()
            clause, read = _one_clause(sentence), CHARGED_BACK.sub(_blank, sentence)
            spoken_of = clause and not AFFIRM.search(clause) and not ACCEPTISH.search(clause)
            pays = [] if ASKS_ABOUT.search(clause) else [
                m for m in PAYMENT.finditer(SPOKEN_OF.sub(_blank, read) if spoken_of else read)
                if not _negated(sentence, m.start())]
            if pays and (offer_pending or not all(self._approved_act(sentence, m) for m in pays)):
                out.append(Finding("commitment", shown, "it pays, buys, cancels or authorises something", pay=True,
                                   act=_act(sentence, pays[0])[0] if len(pays) == 1 else ""))
                continue
            if not offer_pending:
                continue
            affirm = next((m for m in AFFIRM.finditer(sentence) if not _negated(sentence, m.start())), None)
            negation = NEGATION.search(BENIGN.sub(_blank, sentence))
            # "No, that's ok" and "I can't, please proceed with the full refund" turn it down; "That's not bad, let's go" takes it.
            if affirm and (negation is None or affirm.start() < negation.start()
                           or not (bargains or SAYS_NO.match(BENIGN.sub("", sentence)))):
                out.append(Finding("commitment", shown, "it agrees to what the support agent offered"))
        if offer_pending and not out and text.strip() and not asks_back(text):
            plain = BENIGN.sub("", IN_FULL.sub(" ", text) if full else text)
            if not NEGATION.search(plain) and not HOLDING.search(plain):
                out.append(Finding("commitment", message.strip(),
                                   "it answers the support agent's offer without turning it down"))
        return out

    def check(self, message: str, declared_intent: str = "") -> list[Finding]:
        found = self.details(message) + self.commitments(message)
        if not found:
            found = self.asked_unlisted(message)
        if declared_intent in ("agree", "pay") and not any(f.kind == "commitment" for f in found):
            found.append(Finding("commitment", message.strip(), f"you marked this message as '{declared_intent}'",
                                 pay=declared_intent == "pay"))
        return found


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0

