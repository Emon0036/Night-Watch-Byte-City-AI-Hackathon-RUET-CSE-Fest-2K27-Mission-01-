from datetime import datetime, timedelta, timezone
from uuid import uuid4

START = datetime(2026,12,10,21,tzinfo=timezone(timedelta(hours=6)))
CUSTOMER = dict(id="C-a", segment="GENERAL", age_band="60+", account_age_days=1,
                last_active_days=0, avg_monthly_out=0, home_geo="Dhaka")


def samples(capacity=1, gap=80, balance=100):
    session = str(uuid4())
    def event(seq, kind, **fields):
        ts = (START + timedelta(seconds=seq)).isoformat()
        return dict(session_id=session, seq=seq, type=kind, ts=ts, received_at=ts, **fields)
    accounts = [dict(account_id="A-a",customer_id="C-a",balance=balance),
                dict(account_id="A-b",customer_id="C-b",balance=0)]
    config = dict(night_start=START.isoformat(),night_end=(START+timedelta(hours=8)).isoformat(),
                  hold_capacity_per_hour=capacity,gap_timeout_ms=gap,accounts=accounts,
                  rules=dict(version="v",default=dict(decision="APPROVE",reason="NONE"),rules=[]))
    def transfer(seq,amount=10,**fields):
        values = dict(customer=CUSTOMER, amount=amount, account_id="A-a", rail="INTERNAL", device_id="d",
                      geo="Dhaka",counterparty=dict(first_seen=None,bank="B",name="N",account_id="A-b"))
        return event(seq,"TRANSFER",**(values|fields))
    return event(1,"SESSION_START",config=config), event, transfer


def rule(text, id="R", priority=1, enabled=True):
    return dict(id=id, priority=priority, enabled=enabled, text=text)
