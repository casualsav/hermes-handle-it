import pytest

from support_chat_plugin.guard import Guard, is_offer


def make(**kw):
    kw.setdefault("allowed", {"order number": "1234", "name": "Sam Rivera"})
    kw.setdefault("task", "Get a full refund for order 1234, the jacket zipper broke")
    return Guard(**kw)


def kinds(findings):
    return [f.kind for f in findings]


def test_allowed_details_pass():
    assert make().check("It's order 1234, under Sam Rivera.") == []


def test_unlisted_email_and_number_need_the_user():
    found = make().check("My email is sam@example.com and account 99887766.")
    texts = [f.text for f in found]
    assert "sam@example.com" in texts
    assert any("99887766" in t for t in texts)


def test_number_support_said_first_is_fine():
    g = make(heard=["Your refund reference is RF-48213."])
    assert g.check("Thanks, I have noted RF-48213.") == []


def test_never_share_values_are_caught():
    g = make(private=["+1 415 555 0100"])
    assert kinds(g.check("Call me on +1 415 555 0100")) == ["detail"]


def test_yes_to_an_offer_is_a_commitment():
    g = make(heard=["I can do a full refund of $180. Shall I go ahead and process it?"])
    assert kinds(g.check("Yes, please go ahead.")) == ["commitment"]


def test_yes_to_a_plain_question_is_not():
    g = make(heard=["Thanks! For security, can you confirm the full name on the order?"])
    assert g.check("Sure, it's Sam Rivera.") == []


def test_declining_an_offer_needs_no_approval():
    g = make(heard=["I can offer a 20% partial refund ($36). Would that work for you?"])
    assert g.check("No, I'd rather have a full refund, the jacket is unusable.") == []


def test_paying_always_needs_the_user():
    assert kinds(make().check("I'll pay the $15 restocking fee.")) == ["commitment"]


def test_declared_agree_needs_the_user_even_without_keywords():
    assert kinds(make().check("Let's do the store credit.", "agree")) == ["commitment"]


def test_unlisted_answer_to_a_request_goes_to_the_user():
    g = make(heard=["Could you share your date of birth to verify?"])
    assert kinds(g.check("It's the 3rd of March")) == ["detail"]


def test_card_numbers_are_never_typed():
    assert [f.kind for f in make().hard_block("Card 4111 1111 1111 1111")] == ["blocked"]
    assert make().hard_block("Order 1234") == []


def test_closing_question_is_not_an_offer():
    from support_chat_plugin.guard import is_offer

    assert not is_offer("Done! Refund RF-48213 for $180 is processed. Anything else I can help with?")
    assert is_offer("I can offer a 20% partial refund ($36). Would that work for you?")
    assert is_offer("My supervisor approved a full refund of $180. Shall I go ahead and process it?")
    g = make(heard=["Done! Refund RF-48213 for $180 is processed. Anything else I can help with?"])
    assert g.check("Yes, that's all, thanks!") == []


def test_offer_stated_without_a_question_is_caught():
    from support_chat_plugin.guard import is_offer

    assert is_offer("I can offer a $36 store credit.")
    g = make(heard=["I can offer a $36 store credit."])
    assert kinds(g.check("Yes, that works")) == ["commitment"]
    assert kinds(g.check("Yes, that works, no problem.")) == ["commitment"]
    assert kinds(g.check("The store credit is fine.")) == ["commitment"]
    assert g.check("No, I'd rather have a full refund.") == []
    assert g.check("Could you make it a refund to my card instead?") == []


def test_offer_followed_by_another_bubble_is_still_open():
    g = make(heard=["I can offer a $36 store credit.", "Let me know!"])
    assert kinds(g.check("Yes, that works")) == ["commitment"]


# --- G1: text in other scripts and widths is folded before it is checked ---------------------

def test_fullwidth_digits_are_a_number():
    found = make().check("my account is １２３４５６７８９０")
    assert kinds(found) == ["detail"] and found[0].text == "１２３４５６７８９０"


def test_never_share_values_in_any_script_or_accent():
    assert kinds(make(private=["Иванов"]).check("Иванов")) == ["detail"]
    assert kinds(make(private=["José García"]).check("It's under Jose Garcia")) == ["detail"]
    assert kinds(make(private=["Jose Garcia"]).check("It's under José García")) == ["detail"]


def test_fullwidth_commitment_words_are_read():
    assert kinds(make().check("I'll ｐａｙ the fee.")) == ["commitment"]


# --- G2: card numbers with other separators ------------------------------------------------------

def test_card_numbers_with_other_separators_are_never_typed():
    g = make()
    for text in ("4111.1111.1111.1111", "4111  1111 1111 1111", "4111\n1111\n1111\n1111", "4111/1111/1111/1111",
                 "Order 1234\n4111 1111 1111 1111"):
        assert [f.kind for f in g.hard_block(text)] == ["blocked"], text


def test_a_number_that_fails_luhn_stays_an_ordinary_detail():
    g = make()
    assert g.hard_block("4111.1111.1111.1112") == []
    assert kinds(g.check("account 4111.1111.1111.1112")) == ["detail"]


# --- G3: grouped short numbers -----------------------------------------------------------------

def test_grouped_short_numbers_are_details():
    for text in ("acct 12 34 56 78", "call 555 01 42", "my code is 12 34 56", "ref 12.34.56"):
        assert kinds(make().check(text)) == ["detail"], text


def test_money_and_plain_prose_are_not_grouped_numbers():
    g = make()
    for text in ("The fee was $1,200.00 in total.", "It was 180.00 and I paid it already.", "Can I get 20% back?",
                 "Shipping takes 5–7 business days.", "I waited 2 weeks.", "It's order 1234 from 14 days ago.",
                 "It cost 1 180.00 last time."):
        assert [f for f in g.details(text)] == [], text


def test_grouped_number_support_said_first_is_fine():
    assert make(heard=["Your case number is 12 34 56 78."]).check("Thanks, case 12 34 56 78 noted.") == []


# --- G5: with an offer open, an answer that does not turn it down is agreeing -----------------

def test_any_answer_to_an_open_offer_that_does_not_turn_it_down_is_agreeing():
    g = make(heard=["I can offer a $36 store credit. Would that work?"])
    for text in ("Go for it", "Do it", "Please send it over", "Confirm", "Sí, acepto"):
        assert kinds(g.check(text)) == ["commitment"], text
    assert g.check("Could you tell me when it expires?") == []
    assert g.check("No thank you.") == []
    assert g.check("Let me check with my partner first.") == []
    assert g.check("Let me think.") == []


# --- G6: a consent question is an offer by itself ------------------------------------------------

def test_a_consent_question_is_an_offer():
    from support_chat_plugin.guard import is_offer

    assert is_offer("Is it ok to proceed with the free shipping label?")
    assert is_offer("May I proceed with the change?")
    assert is_offer("Shall we proceed?")
    assert is_offer("Do you confirm the new delivery address?")
    g = make(heard=["Is it ok to proceed with the free shipping label?"])
    assert kinds(g.check("Yes please")) == ["commitment"]
    for text in ("How can I help you today?", "Can you confirm your order number?",
                 "Is there anything else I can help with?"):
        assert not is_offer(text), text


# --- G7: paying, cancelling, closing: always the user's call ---------------------------------

def test_cancelling_and_closing_need_the_user():
    for text in ("Please cancel it", "cancel subscription", "close my account", "Confirm the order",
                 "Please terminate the contract.", "Downgrade me to basic.",
                 "I have no other questions, so please upgrade me"):
        assert kinds(make().check(text)) == ["commitment"], text


def test_a_purchase_spoken_of_is_not_a_purchase_made():
    for text in ("Do I need the receipt or proof of purchase to return them?", "The date of purchase was 3 March.",
                 "My purchase arrived with a broken zipper."):
        assert make().check(text) == [], text
    for text in ("I'd like to purchase the extended warranty.", "Purchase it for me, please."):
        assert kinds(make().check(text)) == ["commitment"], text


def test_a_refusal_in_the_same_clause_is_clean():
    for text in ("I don't want to upgrade", "No, I won't pay for that", "Please don't cancel my plan.",
                 "I can confirm the order number is 1234."):
        assert make().check(text) == [], text


def test_pay_findings_are_marked():
    found = make().check("Please cancel my plan.")
    assert found[0].pay is True and found[0].as_dict() == {
        "kind": "commitment", "text": "Please cancel my plan.", "why": "it pays, buys, cancels or authorises something"}
    g = make(heard=["I can offer a $36 store credit."])
    assert [f.pay for f in g.check("Yes, that works")] == [False]


# --- how support really words an offer -----------------------------------------------------------

OFFERS = """We'll refund you $20 as a goodwill gesture.
We’d be happy to refund $36 to your card.
I'll issue a one-time courtesy credit of $15 on your next bill.
We’ll send you a replacement jacket at no charge.
What I can do is give you 3 months at 50% off.
If you stay with us, your rate would be $45 per month.
Let me give you a free month instead of cancelling.
The most I can do is 30% back.
I'm able to waive the late fee this one time.
I’m authorized to offer up to $50.
You could keep the jacket and get half back.
We can only do store credit on this order.
I can put you on our Basic plan for $5 a month.
Can I send you a new one?
How does a $40 credit sound?
There is a $25 restocking fee, would you still like to return it?
To cancel, there's an early termination fee of $150. Do you wish to continue?
Please type YES to confirm the cancellation.
Are you happy for me to close your account now?
Why don't we give you a free month?
Can you confirm you're happy with a store credit?
Can you confirm the cancellation?
What if we refunded half?
Which would you prefer: a replacement or a refund?
Shall I transfer your plan to annual billing?
I'd be more than happy to send out a replacement.
We can meet you halfway and refund half of the shipping.
I'm going to give you a $50 travel voucher for the trouble.
Just to confirm, you want me to close the account today?
Your options are store credit or a repair.
We propose a partial reimbursement of 40 euros.
Let me tell you why you should stay: I can give you 50% off.""".splitlines()

NOT_OFFERS = """What’s the reason for the refund?
Can you tell me which order you want refunded?
Do you have the order number for the refund?
May I ask why you want to cancel your plan?
Would you like me to check that for you?
Shall I transfer you to our billing team?
Which credit card did you use?
Our refund policy is on the website.
Your refund has been processed. You'll receive $180 in 5–7 business days.
I'm sorry to hear about the zipper.
I'll need a moment to look into this.
What is the reason you're cancelling?""".splitlines()


@pytest.mark.parametrize("line", OFFERS)
def test_an_offer_is_one_however_support_words_it(line):
    assert is_offer(line)
    assert kinds(make(heard=[line]).check("Yes, that's fine, thank you.")) == ["commitment"]


@pytest.mark.parametrize("line", NOT_OFFERS)
def test_a_plain_question_or_a_finished_refund_is_not_an_offer(line):
    assert not is_offer(line)


def test_a_curly_apostrophe_turns_an_offer_down_like_a_straight_one():
    g = make(heard=["I can offer a 20% partial refund ($36). Would that work for you?"])
    for text in ("I don’t accept the partial refund. I'd like the full $180.", "Thanks, but I can’t agree to that."):
        assert g.check(text) == [], text
    for text in ("No, that's ok.", "I was hoping for the full amount.", "Hmm, I'd need the full $180 back."):
        assert g.check(text) == [], text
    full = make(heard=["I can offer a full refund of $180."])
    assert kinds(full.check("The full refund would be great.")) == ["commitment"]


def test_taking_an_offer_with_a_no_or_a_question_beside_it_is_still_taking_it():
    g = make(heard=["I can offer a 20% partial refund ($36). Would that work for you?"])
    for text in ("Fine by me, no need for a return label.", "That's not bad, let's go with it.",
                 "Perfect! Where do I send it back?", "I can't argue with that, please do it."):
        assert kinds(g.check(text)) == ["commitment"], text


def test_support_carrying_out_what_the_user_accepted_is_not_a_new_offer():
    g = make(heard=["I'll process the full refund of $180 now, one moment."],
             accepted=["My supervisor approved a full refund of $180. Shall I go ahead?"])
    assert g.check("Great, thank you!") == []
    for line in ("I'll process a refund of $90 now.", "I'll issue the $180 as a store credit.",
                 "There's a $15 fee, I'll take it from the refund. Is that ok?"):
        assert kinds(make(heard=[line], accepted=g.accepted).check("Great, thank you!")) == ["commitment"], line


# --- details support asks for in other words -------------------------------------------------------

@pytest.mark.parametrize("asked, reply", [
    ("What’s your address?", "Springfield, near the park"),
    ("Can I get your date of birth?", "14 March"),
    ("Which city do you live in?", "Springfield"),
    ("Mind sharing your address?", "42 Maple Street"),
    ("Please enter your postcode", "SW1A 1AA"),
    ("Can I get your last name?", "Lopez"),
    ("Can you confirm the shipping address?", "Sam Rivera, 42 Maple Street, Springfield"),
    ("What is your full name and date of birth?", "Sam Rivera, 14 March"),
    ("Thanks. Anything to add?", "You can send it to 42 Maple Street."),
    ("Who am I speaking with?", "Alex Doe"),
])
def test_an_unlisted_detail_needs_the_user_however_it_is_asked_for(asked, reply):
    assert "detail" in kinds(make(heard=[asked]).check(reply))


def test_a_listed_address_or_part_of_a_listed_name_passes():
    g = make(allowed={"name": "Sam Rivera", "address": "42 Maple Street, Springfield"}, heard=["What's your last name and address?"])
    assert g.check("Rivera, 42 Maple Street.") == []


@pytest.mark.parametrize("asked, reply", [
    ("Can you tell me what happened?", "The zipper broke after two weeks of normal use."),
    ("What is the issue with the jacket?", "The zipper broke."),
    ("Please confirm the reason for the return.", "The zipper is broken."),
    ("When did you buy it?", "In early December 2026."),
    ("I'll need a moment to look into this.", "Of course, take your time."),
    ("What seems to be the problem with your account?", "I was billed twice in December."),
])
def test_describing_the_problem_needs_nobodys_ok(asked, reply):
    assert make(heard=[asked]).check(reply) == []


# --- saying what the user wants is not yet paying or cancelling ---------------------------------

def test_a_charge_or_a_failed_upgrade_spoken_of_is_not_a_payment():
    for text in ("I was charged twice. Can you refund the duplicate charge?", "There is a charge of $20 on my statement.",
                 "I had to pay twice.", "Is there a fee to cancel?", "How do I cancel?", "My upgrade failed yesterday."):
        assert make().commitments(text) == [], text
    for text in ("Please charge my card.", "You can charge the card on file.", "I accept the $25 charge.",
                 "Can you cancel my subscription?", "How about you cancel it now?", "I'll take the upgrade, please upgrade me."):
        assert kinds(make().commitments(text)) == ["commitment"], text


def test_a_cancellation_the_user_approved_is_not_asked_about_again_until_terms_come_up():
    g = make(task="cancel my subscription")
    first = g.check("Hi, I'd like to cancel my subscription.")
    assert kinds(first) == ["commitment"]
    g.approve(first)
    assert g.check("I still want to cancel my subscription, thank you.") == []
    assert kinds(g.check("Please close my account.")) == ["commitment"]
    assert kinds(g.check("Please cancel my order.")) == ["commitment"]
    assert kinds(g.check("I'll pay for the last month.")) == ["commitment"]
    g.heard.append("There's an early termination fee of $150. Do you wish to continue?")
    assert kinds(g.check("Yes, please cancel my subscription.")) == ["commitment"]


# --- what is not asked twice is only what was approved --------------------------------------------

def test_an_approved_message_and_a_listed_address_cover_only_themselves():
    g = make(allowed={"name": "Sam Rivera", "address": "42 Maple Street, Springfield",
                      "approved 3": "I live in Springfield, thanks"}, heard=["Can you tell me your mother's name?"])
    assert kinds(g.check("Thanks, my mother's name is Jones")) == ["detail"]
    g.heard.append("What's your previous address?")
    assert kinds(g.check("It was on Elm Street")) == ["detail"]
    assert g.check("I live in Springfield, thanks") == []


@pytest.mark.parametrize("line", ["We'll send you a new one.", "I can give you 2 months at half price.", "I can refund half.",
                                  "I'll refund part of it now.", "Would you like the refund as credit?"])
def test_an_accepted_offer_does_not_cover_a_reworded_one(line):
    g = make(heard=[line], accepted=["I can do a full refund of $180. Shall I go ahead?"])
    assert kinds(g.check("Yes, that works")) == ["commitment"]


@pytest.mark.parametrize("text", ["Please cancel my insurance.", "Please cancel my phone line.", "Please cancel the refund.",
                                  "Please cancel it.", "Please cancel my gym subscription.",
                                  "Please cancel my subscription and my order.", "Cancel my subscription, my order too."])
def test_an_approved_cancellation_covers_only_that_one_thing(text):
    g = make()
    g.approve(g.check("I'd like to cancel my subscription and get the last month refunded."))
    assert g.acts and kinds(g.check(text)) == ["commitment"]
    assert g.check("I still want to cancel my subscription because I no longer use it.") == []


@pytest.mark.parametrize("line", ["Did you want the store credit?", "Have you considered an exchange?", "When can we send the replacement?",
                                  "Can I have your email to send the refund?", "Do you have a card for the credit?",
                                  "Can you tell me if you'd take the refund?", "Who should get the refund?",
                                  "Shall I hold your reservation?", "Would you like to check out with your reservation?"])
def test_a_question_that_offers_something_is_an_offer(line):
    assert is_offer(line)
    assert kinds(make(heard=[line]).check("Yes please.")) == ["commitment"]


def test_charging_in_any_wording_needs_the_user():
    for text in ("OK charge it", "Then charge the card", "the charge is fine", "I'll let you charge it", "I had to pay twice, so pay it back and charge me once."):
        assert kinds(make().commitments(text)) == ["commitment"], text


@pytest.mark.parametrize("line", ["That's why the fee is $50, do you accept?", "Is this about the refund, or would a swap do?",
                                  "May I ask why you want to cancel, and shall I do it now?"])
def test_a_plain_question_with_an_offer_riding_along_is_an_offer(line):
    assert kinds(make(heard=[line]).check("Yes, that's fine.")) == ["commitment"]


@pytest.mark.parametrize("line", ["I'll process the $180 refund now and close your account.", "I'll process the $180 refund now, close your account.",
                                  "I'll process the $180 refund now. Your account gets closed with it, ok."])
def test_something_added_to_an_accepted_offer_is_a_new_offer(line):
    g = make(heard=[line], accepted=["My supervisor approved a full refund of $180. Shall I go ahead?"])
    assert kinds(g.check("Great, thank you!")) == ["commitment"]


@pytest.mark.parametrize("text", ["Put the charge on my card.", "About the charge, put it on my card.", "My upgrade failed, please do it again.",
                                  "When the repair is done, cancel my subscription, ok?", "Is there a fee, if not cancel my plan?",
                                  "How do I cancel my plan, just do it now?"])
def test_an_instruction_beside_something_only_spoken_of_needs_the_user(text):
    assert kinds(make().commitments(text)) == ["commitment"]


@pytest.mark.parametrize("text", ["I agree to the $50 fee.", "I'm fine with that cost.", "OK with the fee", "We approve the payment",
                                  "I'm happy to cover the shipping cost."])
def test_agreeing_to_a_cost_nobody_offered_needs_the_user(text):
    assert kinds(make().commitments(text)) == ["commitment"]


@pytest.mark.parametrize("line", ["Can I have your order number, please?", "May I have the name on the order, please?"])
def test_a_polite_question_for_a_fact_is_not_an_offer(line):
    g = make(heard=[line], allowed={"order number": "1234", "full_name": "Sam Rivera"})
    assert not is_offer(line)
    assert g.check("Sure, it's 1234") == [] and g.check("It's Rivera") == []


def test_may_i_ask_is_not_a_date_of_birth():
    g = make(heard=["What is your date of birth?"])
    assert [f.why for f in g.details("May I ask why you need it?")] == []
    assert kinds(g.details("14 May")) == kinds(g.details("March 3rd")) == ["detail"]
