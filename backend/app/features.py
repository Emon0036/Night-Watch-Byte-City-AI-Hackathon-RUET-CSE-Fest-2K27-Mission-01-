from dataclasses import dataclass
from datetime import date, datetime

OUT = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
A, U, K, V, X = "account_id", "customer.id", "card_id", "device_id", "counterparty.account_id"
T, M, C, B = OUT
L = "LOGIN"


@dataclass(frozen=True)
class Feature:
    key: str
    types: tuple
    window: int | None
    op: str
    field: str | None
    include: bool
    condition: str | None


REGISTRY = {}


def register(name, key, types, window=None, op="count", field=None, include=False, condition=None):
    REGISTRY["f." + name] = Feature(key, (types,) if isinstance(types, str) else types,
                                    window, op, field, include, condition)


register("agents_90m", A, M, 90, "distinct", "agent_id", True)
register("bills_20m", A, B, 20)
for name, minutes in [("card_30m", 30), ("card_cnt_5m", 5), ("card_count_10m", 10), ("card_txn_15m", 15)]:
    register(name, K, C, minutes)
register("card_max_120m", K, C, 120, "max", "amount", True)
register("card_max_30m", K, C, 30, "max", "amount")
register("cash_count_60m", U, M, 60)
register("cash_max_45m", A, M, 45, "max", "amount")
register("cashouts_10m", A, M, 10)
register("cp_senders_30m", X, T, 30, "distinct", A, True)
register("cust_amt_60m", U, (T,L), 60, "sum", "amount")
register("dev_big_60m", V, (T,M), 60, condition="big")
register("dev_fail_30m", V, L, 30, condition="failed")
register("dev_people_60m", V, (L,T), 60, "distinct", U)
register("devices_60m", U, L, 60, "distinct", V)
register("failed_25m", U, L, 25, condition="failed")
for minutes in (20,30,45,60):
    register(f"failed_logins_{minutes}m", U, L, minutes, condition="failed")
register("last_memo", A, T, op="latest", field="memo")
register("last_out_memo", A, (T,M), op="latest", field="memo")
register("last_reset_method", U, "PASSWORD_RESET", op="latest", field="method")
for suffix, key, types, condition in [
    ("device_change", U, "DEVICE_CHANGE", None), ("fail", U, L, "failed"),
    ("login", U, L, "success"), ("out", A, OUT, None), ("reset", U, "PASSWORD_RESET", None),
    ("sim_swap", U, "SIM_SWAP", None)
]:
    register("mins_since_" + suffix, key, types, op="minutes", condition=condition)
register("new_device", U, "DEVICE_CHANGE", op="latest", field="new_device_id")
register("out_cnt_60m", A, OUT, 60)
for minutes in (10,15,20,25,30):
    register(f"out_count_{minutes}m", A, OUT, minutes)
register("out_new_sum_90m", A, T, 90, "sum", "amount", condition="new")
register("out_sum_30m_inc", A, OUT, 30, "sum", "amount", True)
for minutes in (15,30,60,90):
    register(f"out_sum_{minutes}m", A, OUT, minutes, "sum", "amount")
for name, minutes, include in [("payers_60m",60,False),("senders_15m",15,True),("senders_to_cp_60m",60,True)]:
    register(name, X, T, minutes, "distinct", A, include)
register("small_card_10m", K, C, 10, condition="small")
register("tr_max_60m", A, T, 60, "max", "amount")

BUILTINS = set("""account.balance txn.hour txn.geo_is_home txn.amount_pct_of_monthly_avg counterparty.is_new
counterparty.first_seen_days counterparty.confirmed_fraud counterparty.mins_since_beneficiary_add""".split())
FIELDS = {"event."+p for p in """type amount account_id customer.id customer.segment customer.age_band
customer.account_age_days customer.last_active_days customer.avg_monthly_out customer.home_geo geo device_id
rail memo counterparty.account_id counterparty.bank counterparty.name counterparty.first_seen agent_id card_id
merchant.id merchant.category merchant.country entry_mode biller_category source source_country success
old_device_id new_device_id method beneficiary.account_id beneficiary.bank beneficiary.name ref_seq verdict""".split()}


def get(event, path):
    value = event
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def qualifies(event, predicate):
    if predicate == "failed":
        return event.get("success") is False
    if predicate == "success":
        return event.get("success") is True
    if predicate == "new":
        return get(event, "counterparty.first_seen") is None
    if predicate == "big":
        return event.get("amount", 0) >= 10000
    if predicate == "small":
        return event["amount"] <= 100
    return True


def elapsed(current, previous):
    return int((datetime.fromisoformat(current["ts"]) - datetime.fromisoformat(previous["ts"])).total_seconds())


def historical(spec, event, history):
    key = get(event, spec.key)
    if key is None:
        return None
    values = []
    count = 0
    from itertools import chain
    candidates = chain((event,) if spec.include else (), reversed(history))
    for past in candidates:
        seconds = elapsed(event, past)
        if spec.window is not None and seconds > spec.window * 60:
            break
        if past["type"] not in spec.types or get(past, spec.key) != key or not qualifies(past, spec.condition):
            continue
        count += 1
        if spec.op == "minutes":
            return seconds // 60
        if spec.field:
            value = get(past, spec.field)
            if spec.op == "latest":
                return value
            if value is not None:
                values.append(value)
    if spec.op == "count":
        return count
    if spec.op == "sum":
        return sum(values)
    if spec.op == "distinct":
        return len(set(values))
    if spec.op == "max":
        return max(values, default=None)
    return None


def resolve(name, event, night):
    if name in FIELDS:
        return get(event, name[6:])
    if name in REGISTRY:
        return historical(REGISTRY[name], event, night.history)
    if name == "account.balance":
        return night.balances[event[A]]
    if name == "txn.hour":
        return int(event["ts"][11:13])
    if name == "txn.geo_is_home" and "geo" in event:
        return event["geo"] == get(event, "customer.home_geo")
    if name == "txn.amount_pct_of_monthly_avg":
        return event["amount"] * 100 // max(1, get(event, "customer.avg_monthly_out"))
    if event["type"] == T:
        first = get(event, "counterparty.first_seen")
        if name == "counterparty.is_new":
            return first is None
        if name == "counterparty.first_seen_days" and first:
            return (date.fromisoformat(event["ts"][:10]) - date.fromisoformat(first)).days
        if name == "counterparty.confirmed_fraud":
            return get(event, X) in night.fraud
        if name == "counterparty.mins_since_beneficiary_add":
            for past in reversed(night.history):
                if past["type"] == "BENEFICIARY_ADD" and get(event,U) == get(past,U) and get(event,X) == get(past,"beneficiary.account_id"):
                    return elapsed(event,past) // 60
    return None
