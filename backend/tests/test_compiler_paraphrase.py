"""Synthetic paraphrases (not hidden-test data) that pin the deterministic compiler's keyword mapping."""
import pytest

from backend.app.rules import compile_text

TAIL = ", hold it as mule activity and keep checking the rest."
OUT4 = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"


@pytest.mark.parametrize("clause,fact,op,value", [
    ("the number of different MFS agents that paid cash-outs from this account in the 90 minutes before this event, counting this one too, is at least 3", "f.agents_90m", "gte", 3),
    ("the number of different accounts that sent transfers to this payee account in the 60 minutes before this event, including this one, is 3 or more", "f.senders_to_cp_60m", "gte", 3),
    ("the number of different accounts that sent transfers to the same payee account in the 30 minutes before this event, the current event included, is 4 or more", "f.cp_senders_30m", "gte", 4),
    ("the number of different accounts that sent transfers to this payee account in the 60 minutes before this one is at least 2", "f.payers_60m", "gte", 2),
    (f"the total amount of {OUT4} from this account in the 30 minutes before this one, including this one, is more than 100000", "f.out_sum_30m_inc", "gt", 100000),
    (f"the total of {OUT4} from the account in the 30 minutes before this one is at least 30000", "f.out_sum_30m", "gte", 30000),
    (f"the account made more than 4 {OUT4} in the 25 minutes before this one", "f.out_count_25m", "gt", 4),
    (f"the account has sent 2 or more {OUT4} in the 60 minutes before this one", "f.out_cnt_60m", "gte", 2),
    ("the number of different customers seen on this device in logins or transfers in the 60 minutes before this event is 2 or more", "f.dev_people_60m", "gte", 2),
    ("the number of transfers or MFS cash-outs of 10000 Taka or more from this device in the 60 minutes before this event is 2 or more", "f.dev_big_60m", "gte", 2),
    ("the card has made at least 3 card payments of 100 Taka or less in the 10 minutes before this one", "f.small_card_10m", "gte", 3),
    ("the largest card payment with this card in the 120 minutes before this event, including this one, is at least 20000", "f.card_max_120m", "gte", 20000),
    ("the customer was last active 180 days or more before tonight", "event.customer.last_active_days", "gte", 180),
    ("the customer first paid this payee 2 days ago or less", "counterparty.first_seen_days", "lte", 2),
    ("the customer's device was changed 20 minutes ago or less", "f.mins_since_device_change", "lte", 20),
    ("the customer last logged in successfully 5 minutes ago or less", "f.mins_since_login", "lte", 5),
    ("the customer failed to log in 2 or more times in the 25 minutes before this one", "f.failed_25m", "gte", 2),
    ("the transfer is sent by RTGS", "event.rail", "eq", "RTGS"),
    ("the geo is \"Dhaka\"", "event.geo", "eq", "Dhaka"),
    ("the merchant sells \"GIFT_CARDS\"", "event.merchant.category", "eq", "GIFT_CARDS"),
])
def test_paraphrase_leaf(clause, fact, op, value):
    when, _, _ = compile_text("If " + clause + TAIL)
    assert when == {"fact": fact, "op": op, "value": value}


def test_undefined_window_stays_unknown():
    when, _, _ = compile_text(f"If the account made 5 or more {OUT4} in the 45 minutes before this one" + TAIL)
    assert when["fact"].startswith("unknown:")


def test_leading_not_covers_only_its_leaf():
    when, _, _ = compile_text("If it is not the case that the location matches the customer's home city, and the amount is at least 10000 Taka" + TAIL)
    assert when == {"all": [{"not": {"fact": "txn.geo_is_home", "op": "eq", "value": True}},
                            {"fact": "event.amount", "op": "gte", "value": 10000}]}


def test_outcome_first_two_sentences():
    when, then, stop = compile_text('Hold it for the analysts as card testing. This applies when the merchant sells "GIFT_CARDS" and the card was used online. Keep checking the rest.')
    assert when == {"all": [{"fact": "event.merchant.category", "op": "eq", "value": "GIFT_CARDS"},
                            {"fact": "event.entry_mode", "op": "eq", "value": "ONLINE"}]}
    assert then == {"decision": "HOLD", "reason": "CARD_TESTING", "freeze": False} and stop is False
