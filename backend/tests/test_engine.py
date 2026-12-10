import asyncio
import json
import time
from copy import deepcopy

import httpx
import pytest

from backend.app.main import app
from backend.app.session_manager import Sessions
from backend.app.validation import decode, EventError, validate
from .samples import samples, CUSTOMER, rule


@pytest.mark.parametrize("raw,code", [(b"null","MALFORMED_JSON"),(b"[]","MALFORMED_JSON"),
    (b'{"x":NaN}',"MALFORMED_JSON"),(b'{',"MALFORMED_JSON"),(b'{}',"MISSING_FIELD")])
def test_http_error_shape(raw,code):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
            r = await c.post("/decide", content=raw)
            assert (r.status_code,r.json()) == (400,{"error":code})
    asyncio.run(run())


@pytest.mark.parametrize("change,code", [
    ({"amount":0},"INVALID_FIELD"),({"amount":True},"INVALID_FIELD"),({"amount":1.5},"INVALID_FIELD"),
    ({"seq":False},"INVALID_FIELD"),({"ts":"2026-02-30T01:01:01+06:00"},"INVALID_FIELD"),
    ({"received_at":"2026-12-10T21:00:00Z"},"INVALID_FIELD"),({"memo":1},"INVALID_FIELD"),
    ({"rail":"ACH"},"INVALID_FIELD"),({"customer":None},"MISSING_FIELD"),({"type":"BAD"},"UNKNOWN_TYPE")
])
def test_invalid(change,code):
    _,_,transfer = samples()
    with pytest.raises(EventError) as err:
        validate(transfer(2)|change)
    assert err.value.code == code


def test_envelope_projection_and_nested_fields():
    _,_,transfer = samples()
    event = transfer(2)
    assert validate(event|{"secret":"ignored","memo":None}) == event|{"memo":None}
    del event["counterparty"]["first_seen"]
    with pytest.raises(EventError,match="MISSING_FIELD"):
        validate(event)


def test_every_event_type():
    start,event,transfer = samples()
    money = dict(customer=CUSTOMER,account_id="A-a",amount=1)
    events = [start,transfer(2),event(2,"SESSION_END"),event(2,"RULES_UPDATE",rules=start["config"]["rules"]),
              event(2,"ANALYST_VERDICT",ref_seq=1,verdict="LEGIT"),event(2,"SIM_SWAP",customer=CUSTOMER)]
    for kind,fields in [
        ("PASSWORD_RESET",dict(method="OTP",device_id="dev")),("LOGIN",dict(success=False,device_id="d",geo="")),
        ("DEVICE_CHANGE",dict(new_device_id="b",old_device_id="a")),
        ("BENEFICIARY_ADD",dict(beneficiary=dict(account_id="X",name="",bank="")))]:
        events.append(event(2,kind,customer=CUSTOMER,**fields))
    for kind,fields in [("BILL_PAY",dict(biller_category="E")),("SALARY_CREDIT",dict(source="s")),
        ("REMITTANCE_IN",dict(source_country="BD")),("MFS_CASHOUT",dict(agent_id="a",geo="c")),
        ("CARD_TXN",dict(card_id="k",merchant=dict(id="m",country="WO",category="g"),entry_mode="POS"))]:
        events.append(event(2,kind,**money,**fields))
    assert len(set(e["type"] for e in events)) == 15
    for e in events:
        assert decode(json.dumps(e)) == e


def test_gaps_pending_duplicates_and_isolation():
    async def run():
        sessions = Sessions()
        start,event,transfer = samples(gap=100)
        submit = sessions.submit
        with pytest.raises(EventError,match="UNKNOWN_SESSION"):
            await submit(transfer(2))
        await submit(start)
        d4 = asyncio.create_task(submit(transfer(4)))
        await asyncio.sleep(.01)
        cancel = asyncio.create_task(submit(transfer(4)))
        await asyncio.sleep(0)
        cancel.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancel
        with pytest.raises(EventError,match="PAYLOAD_MISMATCH"):
            await submit(transfer(4,11))
        with pytest.raises(EventError,match="UNKNOWN_ACCOUNT"):
            await submit(transfer(2,account_id="A-missing"))
        with pytest.raises(EventError,match="UNKNOWN_ACCOUNT"):
            await submit(transfer(2,counterparty=dict(account_id="A-missing")))
        other,_,tx = samples(balance=3)
        await submit(other)
        assert (await submit(tx(2,3)))[1]["balance_after"] == 0
        assert not d4.done()
        assert (await submit(transfer(2)))[1]["balance_after"] == 90
        before = time.monotonic()
        assert (await d4)[1]["balance_after"] == 80
        assert .04 < time.monotonic()-before < 1
        with pytest.raises(EventError,match="STALE_SEQ"):
            await submit(transfer(3))
        await submit(event(5,"SESSION_END"))
        assert (await submit(transfer(2)))[1]["balance_after"] == 90
        with pytest.raises(EventError,match="PAYLOAD_MISMATCH"):
            await submit(transfer(2,12))
    asyncio.run(run())


@pytest.mark.parametrize("verdict,balances",[("FRAUD",(90,10)),("LEGIT",(80,20))])
def test_hold_capacity_verdict_and_failed_update(verdict,balances):
    async def run():
        sessions = Sessions()
        start,event,tx = samples()
        config = start["config"]["rules"]
        config["default"]["decision"] = "HOLD"
        config["rules"] = [rule("Cannot compile")]
        assert (await sessions.submit(start))[0] == 422
        assert (await sessions.submit(start))[0] == 422
        assert (await sessions.submit(tx(2)))[1]["decision"] == "HOLD"
        update = event(3,"RULES_UPDATE",rules=deepcopy(config))
        update["rules"]["default"]["decision"]="DECLINE"
        assert (await sessions.submit(update))[0] == 422
        second = (await sessions.submit(tx(4)))[1]
        assert second["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
        await sessions.submit(event(5,"ANALYST_VERDICT",ref_seq=2,verdict=verdict))
        await sessions.submit(event(6,"ANALYST_VERDICT",ref_seq=2,verdict=verdict))
        night = sessions.sessions[start["session_id"]].night
        assert tuple(night.balances.values()) == balances
        assert night.fraud == ({"A-b"} if verdict == "FRAUD" else set())
    asyncio.run(run())


def test_freeze_funds_credits_and_verdict_on_decline():
    async def run():
        start,event,tx=samples()
        start["config"]["rules"]["rules"]=[rule("If the amount is at least 1 Taka, decline it as mule activity and freeze the account and keep checking the rest.")]
        sessions = Sessions()
        await sessions.submit(start)
        assert (await sessions.submit(tx(2,101)))[1]["reason_codes"] == ["INSUFFICIENT_FUNDS"]
        assert (await sessions.submit(tx(3,100)))[1]["actions"] == [{"type":"FREEZE","account_id":"A-a"}]
        assert (await sessions.submit(tx(4,101)))[1]["reason_codes"] == ["ACCOUNT_FROZEN"]
        for i,(kind,fields) in enumerate([("SALARY_CREDIT",{"source":"s"}),("REMITTANCE_IN",{"source_country":"BD"})],5):
            assert (await sessions.submit(event(i,kind,customer=CUSTOMER,account_id="A-a",amount=1,**fields)))[1]["balance_after"] == 96+i
        await sessions.submit(event(7,"ANALYST_VERDICT",ref_seq=3,verdict="FRAUD"))
        assert sessions.sessions[start["session_id"]].night.fraud == {"A-b"}
    asyncio.run(run())
