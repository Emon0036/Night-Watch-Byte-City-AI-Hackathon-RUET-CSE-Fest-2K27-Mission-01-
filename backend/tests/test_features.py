from datetime import timedelta
from types import SimpleNamespace
import pytest

from backend.app.features import REGISTRY, BUILTINS, FIELDS, resolve
from .samples import CUSTOMER, START


def ev(kind, minute, **fields):
    return dict(type=kind,ts=(START+timedelta(minutes=minute)).isoformat(),customer=CUSTOMER,**fields)


def night(history):
    return SimpleNamespace(history=history,balances={"a":990},fraud={"x"})


def test_entire_catalog_with_cross_type_history():
    a = {"account_id":"a"}
    transfer = dict(**a,amount=120, device_id="d",counterparty=dict(first_seen=None,account_id="x"))
    history = [
        ev("PASSWORD_RESET",-8,method="OTP"),
        ev("DEVICE_CHANGE",-7,new_device_id="n"),
        ev("SIM_SWAP",-6),
        ev("BENEFICIARY_ADD",-5,beneficiary=dict(account_id="x")),
        ev("LOGIN",-4,device_id="d",success=True),
        ev("LOGIN",-3,device_id="d",success=False),
        ev("TRANSFER",-2,**transfer,memo="first"),
        ev("MFS_CASHOUT",-1.5,**a,amount=9,agent_id="a1",memo=None),
        ev("CARD_TXN",-1,**a,amount=55,card_id="k"),
        ev("BILL_PAY",-.5,**a,amount=7)]
    n=night(history)
    tx=ev("TRANSFER",0,**transfer,geo="Dhaka")
    # Each feature uses a current event with the appropriate grouping key.
    card=ev("CARD_TXN",0,**a,amount=1000,card_id="k")
    cash=ev("MFS_CASHOUT",0,**a,amount=1,agent_id="a2")
    expected = {
        "agents_90m":2,"bills_20m":1,"card_30m":1,"card_cnt_5m":1,"card_count_10m":1,
        "card_max_120m":1000,"card_max_30m":55,"card_txn_15m":1,"cash_count_60m":1,
        "cash_max_45m":9,"cashouts_10m":1,"cp_senders_30m":1,"cust_amt_60m":120,
        "dev_big_60m":0,"dev_fail_30m":1,"dev_people_60m":1,"devices_60m":1,
        "failed_25m":1,"last_memo":"first","last_out_memo":None,"last_reset_method":"OTP",
        "mins_since_device_change":7,"mins_since_fail":3,"mins_since_login":4,
        "mins_since_out":0,"mins_since_reset":8,"mins_since_sim_swap":6,"new_device":"n",
        "out_cnt_60m":4,"out_new_sum_90m":120,"out_sum_30m_inc":311,
        "payers_60m":1,"senders_15m":1,"senders_to_cp_60m":1,"small_card_10m":1,"tr_max_60m":120}
    expected.update({f"failed_logins_{m}m":1 for m in [20,30,45,60]})
    expected.update({f"out_count_{m}m":4 for m in [10,15,20,25,30]})
    expected.update({f"out_sum_{m}m":191 for m in [15,30,60,90]})
    assert {"f."+k for k in expected} == set(REGISTRY)
    for k,v in expected.items():
        current = card if k.startswith(("card","small_card")) else cash if k.startswith("agents") else tx
        assert resolve("f."+k,current,n) == v,k
    builtins = {"account.balance":990,"txn.hour":21,"txn.geo_is_home":True,"txn.amount_pct_of_monthly_avg":12000,
                "counterparty.is_new":True,"counterparty.first_seen_days":None,"counterparty.confirmed_fraud":True,
                "counterparty.mins_since_beneficiary_add":5}
    assert set(builtins)==BUILTINS
    for k,v in builtins.items():
        assert resolve(k,tx,n) == v
    assert len(FIELDS)==36
    assert resolve("event.customer.home_geo",tx,n)=="Dhaka"
    assert resolve("event.customer.unlisted",tx,n) is None


@pytest.mark.parametrize("seconds,expected",[(600,1),(601,0)])
def test_window_edges_and_missing_key(seconds,expected):
    past=ev("BILL_PAY",-seconds/60,account_id="a")
    current=ev("TRANSFER",0,account_id="a")
    assert resolve("f.out_count_10m",current,night([past]))==expected
    assert resolve("f.card_count_10m",current,night([past])) is None
