"""Explicit checks for Problem Statement / Rule Language criteria not pinned elsewhere. Synthetic data only."""
import asyncio

import httpx

from backend.app.main import app
from backend.app.session_manager import Sessions
from .samples import samples, rule, CUSTOMER

CUSTOMER_B = CUSTOMER | {"id": "C-b"}


def run(coro):
    return asyncio.run(coro)


def test_invalid_event_changes_nothing_and_does_not_take_its_turn():
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            start, _, tx = samples(gap=60000)
            assert (await c.post("/decide", json=start)).json()["decision"] == "ACK"
            bad = await c.post("/decide", json=tx(2, amount=0))
            assert (bad.status_code, bad.json()) == (400, {"error": "INVALID_FIELD"})
            missing = tx(2); del missing["rail"]
            assert (await c.post("/decide", json=missing)).json() == {"error": "MISSING_FIELD"}
            good = await c.post("/decide", json=tx(2))  # corrected event with the same seq is accepted
            assert good.status_code == 200 and good.json()["balance_after"] == 90
    run(go())


def test_sessions_with_identical_ids_are_isolated():
    async def go():
        sessions = Sessions()
        text = "If the amount is at least 1, decline it as mule activity and freeze the account and keep checking the rest."
        a, _, tx_a = samples()
        b, _, tx_b = samples()
        a["config"]["rules"]["rules"] = [rule(text)]
        await sessions.submit(a); await sessions.submit(b)
        assert (await sessions.submit(tx_a(2)))[1]["actions"] == [{"type": "FREEZE", "account_id": "A-a"}]
        second = (await sessions.submit(tx_b(2)))[1]
        assert (second["decision"], second["balance_after"]) == ("APPROVE", 90)
        assert sessions.sessions[b["session_id"]].night.frozen == set()
    run(go())


def test_facts_echo_every_enabled_rule_including_after_stop_but_not_disabled_or_event_fields():
    async def go():
        sessions = Sessions()
        start, _, tx = samples()
        start["config"]["rules"]["rules"] = [
            rule("If the amount is at least 1, hold it as mule activity and don't check any further rules.", "R1", 1),
            rule("If the customer's SIM was swapped 60 minutes ago or less, decline it as an account takeover and keep checking the rest.", "R2", 2),
            rule("If the available balance is less than 5, decline it as mule activity and keep checking the rest.", "R3", 3, False),
            rule("If either the amount is 1 or more or the account has sent 1 or more outgoing payments (transfers, MFS cash-outs, "
                 "card payments or bill payments) in the 10 minutes before this one, approve it with no fraud reason and keep checking the rest.", "R4", 4),
        ]
        await sessions.submit(start)
        body = (await sessions.submit(tx(2)))[1]
        assert body["matched_rules"] == ["R1"] and body["decision"] == "HOLD"
        assert body["facts"] == {"f.mins_since_sim_swap": None, "f.out_count_10m": 0}
    run(go())


def test_fraud_verdict_marks_payee_for_other_customers_without_reversal():
    async def go():
        sessions = Sessions()
        start, event, tx = samples()
        start["config"]["accounts"][1]["balance"] = 50
        start["config"]["rules"]["rules"] = [rule("If the payee has been confirmed as a fraudster by the analysts, decline it as mule activity and keep checking the rest.")]
        await sessions.submit(start)
        payee = dict(account_id="X-9", bank="B", name="N", first_seen=None)
        first = (await sessions.submit(tx(2, rail="NPSB", counterparty=payee)))[1]
        assert (first["decision"], first["facts"]) == ("APPROVE", {"counterparty.confirmed_fraud": False})
        assert (await sessions.submit(event(3, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD")))[1]["decision"] == "ACK"
        other = (await sessions.submit(tx(4, rail="NPSB", counterparty=payee, customer=CUSTOMER_B, account_id="A-b")))[1]
        assert (other["decision"], other["reason_codes"], other["balance_after"]) == ("DECLINE", ["MULE_ACTIVITY"], 50)
        assert sessions.sessions[start["session_id"]].night.balances["A-a"] == 90  # approved fraud is not reversed
    run(go())


def test_hold_capacity_is_per_dhaka_date_and_hour():
    async def go():
        sessions = Sessions()
        start, _, tx = samples(capacity=1)
        start["config"]["rules"]["default"]["decision"] = "HOLD"
        await sessions.submit(start)
        assert (await sessions.submit(tx(2)))[1]["decision"] == "HOLD"
        over = (await sessions.submit(tx(3)))[1]
        assert (over["decision"], over["reason_codes"]) == ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"])
        ts = "2026-12-10T22:00:00+06:00"
        assert (await sessions.submit(tx(4) | {"ts": ts, "received_at": ts}))[1]["decision"] == "HOLD"
    run(go())


def test_internal_transfer_credit_on_approve_and_only_on_legit_after_hold():
    async def go():
        sessions = Sessions()
        start, event, tx = samples(capacity=5)
        await sessions.submit(start)
        await sessions.submit(tx(2))
        night = sessions.sessions[start["session_id"]].night
        assert night.balances == {"A-a": 90, "A-b": 10}
        await sessions.submit(event(3, "RULES_UPDATE", rules=dict(version="2", default=dict(decision="HOLD", reason="NONE"), rules=[])))
        assert (await sessions.submit(tx(4)))[1]["balance_after"] == 80
        assert night.balances["A-b"] == 10
        await sessions.submit(event(5, "ANALYST_VERDICT", ref_seq=4, verdict="LEGIT"))
        await sessions.submit(event(6, "ANALYST_VERDICT", ref_seq=4, verdict="FRAUD"))  # already resolved: no effect
        assert night.balances == {"A-a": 80, "A-b": 20}
    run(go())
