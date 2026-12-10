"""Controlled-English phrases used by the deterministic compiler."""
import re
from .features import REGISTRY

FIELD_PHRASES = [
    ("txn.amount_pct_of_monthly_avg", r"percent|percentage"),
    ("account.balance", r"balance|still spend|available funds"),
    ("txn.hour", r"dhaka.*hour|hour.*dhaka|local hour"),
    ("txn.geo_is_home", r"matches.*home|at home|same.*home|home.*(?:matches|same)"),
    ("counterparty.confirmed_fraud", r"confirmed.*fraud|fraudster"),
    ("counterparty.mins_since_beneficiary_add", r"(?:added|saved).*beneficiary|since.*beneficiary"),
    ("counterparty.first_seen_days", r"days.*first paid|first paid.*days"),
    ("counterparty.is_new", r"never paid|payee is new|new payee"),
    ("f.last_out_memo", r"(?:latest|last|most recent).*cash.out.*memo|memo.*(?:latest|last|most recent).*cash.out"),
    ("f.last_memo", r"(?:latest|last|most recent).*transfer.*memo|memo.*(?:latest|last|most recent).*transfer"),
    ("f.last_reset_method", r"(?:latest|last|most recent).*reset.*method|method.*(?:latest|last).*reset"),
    ("f.new_device", r"new device.*(?:latest|last).*change"),
    ("f.mins_since_sim_swap", r"sim.*swap|swap.*sim"),
    ("f.mins_since_device_change", r"(?:since|latest|last).*device change|changed.*device.*ago|device (?:was |got )?(?:changed|switched)"),
    ("f.mins_since_reset", r"(?:since|latest|last).*reset|reset.*ago"),
    ("f.mins_since_fail", r"(?:since|latest|last).*fail"),
    ("f.mins_since_login", r"(?:since|latest|last).*successful(?:ly)? log|logged in successfully|log(?:ged)? in (?:that )?(?:worked|succeeded)"),
    ("f.mins_since_out", r"(?:since|latest|last).*outgoing"),
    ("event.customer.avg_monthly_out", r"average monthly|monthly average"),
    ("event.customer.account_age_days", r"account age|days.*opened|opened.*days"),
    ("event.customer.last_active_days", r"last active|days.*inactiv"),
    ("event.customer.age_band", r"age band|aged "),
    ("event.customer.segment", r"segment|elderly customer|student customer|salaried customer"),
    ("event.customer.home_geo", r"home (?:geo|city|district)|usual (?:city|district)"),
    ("event.beneficiary.bank", r"(?:saved payee|beneficiary).*bank"),
    ("event.beneficiary.name", r"(?:saved payee|beneficiary).*name"),
    ("event.beneficiary.account_id", r"(?:beneficiary|saved payee).*account"),
    ("event.counterparty.first_seen", r"date.*first paid|first.seen"),
    ("event.counterparty.bank", r"payee.*bank|counterparty.*bank"),
    ("event.counterparty.name", r"payee.*name|counterparty.*name"),
    ("event.counterparty.account_id", r"payee.*account"),
    ("event.merchant.category", r"merchant.*(?:category|sells)|category.*merchant"),
    ("event.merchant.country", r"merchant.*country|country.*merchant"),
    ("event.merchant.id", r"merchant"),
    ("event.entry_mode", r"entry mode|card.*(?:online|pos)|how.*card.*used"),
    ("event.biller_category", r"biller|kind of bill|bill category"),
    ("event.source_country", r"source country|remittance.*(?:country|came from)"),
    ("event.source", r"salary.*(?:source|payer)|who paid the salary"),
    ("event.old_device_id", r"old device|device before"),
    ("event.new_device_id", r"new device|device after"),
    ("event.device_id", r"device"),
    ("event.agent_id", r"agent"),
    ("event.card_id", r"card (?:id|identifier|used)"),
    ("event.ref_seq", r"reference sequence|earlier.*seq"),
    ("event.verdict", r"verdict"),
    ("event.method", r"reset method|method.*reset"),
    ("event.success", r"login.*(?:worked|succeeded|success)"),
    ("event.memo", r"memo|free text"),
    ("event.geo", r"city|district|location|where.*made|\bgeo\b"),
    ("event.rail", r"rail|sent by|via (?:rtgs|npsb|beftn)"),
    ("event.account_id", r"account (?:id|identifier)|source account"),
    ("event.customer.id", r"customer (?:id|identifier)"),
    ("event.amount", r"\bamount\b"),
    ("event.type", r"event type|type of event|(?:it is|it's|this is) (?:a|an) "),
]


def historical_name(s, minutes):
    inc = bool(re.search(r"including (?:this|the current)|counting (?:this|the current)|current (?:event|one|payment) (?:also counts|included|too)"
                         r"|counts? this (?:one|event) too|this (?:one|event|payment) (?:also counts|included|too)|as well as this", s))
    total = bool(re.search(r"sum|total|combined", s))
    maximum = bool(re.search(r"largest|maxim|biggest|highest", s))
    if "outgoing" in s or all(k in s for k in ("transfer","cash-out","card","bill")):
        if total:
            return f"out_sum_{minutes}m" + ("_inc" if inc else "")
        if not inc:
            return f"out_{'cnt' if minutes == 60 else 'count'}_{minutes}m"
    if "fail" in s or "unsuccessful" in s:
        if "device" in s:
            return f"dev_fail_{minutes}m"
        return f"failed_{minutes}m" if minutes == 25 else f"failed_logins_{minutes}m"
    if "card" in s:
        if maximum:
            if inc == (minutes == 120):
                return f"card_max_{minutes}m"
        elif "100" in s and re.search(r"small|at most|or less|no more", s):
            return f"small_card_{minutes}m"
        elif not inc:
            return {30:"card_30m",5:"card_cnt_5m",10:"card_count_10m",15:"card_txn_15m"}.get(minutes)
    if "bill" in s:
        return f"bills_{minutes}m"
    if re.search(r"different|distinct|unique", s):
        if "agent" in s and inc:
            return f"agents_{minutes}m"
        if "payee" in s or "sender" in s:
            if inc:
                return {15:"senders_15m",30:"cp_senders_30m",60:"senders_to_cp_60m"}.get(minutes)
            return f"payers_{minutes}m"
        if "device" in s:
            return f"dev_people_{minutes}m" if "transfer" in s else f"devices_{minutes}m"
    if "device" in s and "10000" in s:
        return f"dev_big_{minutes}m"
    if "transfer" in s and total:
        if "login" in s or "log in" in s:
            return f"cust_amt_{minutes}m"
        if "new" in s or "never paid" in s or "first" in s:
            return f"out_new_sum_{minutes}m"
    if "transfer" in s and maximum:
        return f"tr_max_{minutes}m"
    if re.search(r"cash.out", s):
        if maximum:
            return f"cash_max_{minutes}m"
        return f"cash_count_{minutes}m" if "customer" in s else f"cashouts_{minutes}m"
    return None


def keyword(s):
    window = re.search(r"(?:in|during|over|within)\s+(?:(?:the|past|last|previous|preceding)\s+)*(\d+) minutes?", s)
    if window:
        name = "f." + str(historical_name(s, int(window[1])))
        return name if name in REGISTRY else "unknown:" + s
    for name, pattern in FIELD_PHRASES:
        if re.search(pattern, s):
            return name
    return "unknown:" + s
