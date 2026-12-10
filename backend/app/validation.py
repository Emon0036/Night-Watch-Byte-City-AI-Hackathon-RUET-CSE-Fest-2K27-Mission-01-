"""Decode and project the documented event shape before touching session state."""
import json
import re
from datetime import date, datetime


class EventError(Exception):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status


def invalid():
    raise EventError("INVALID_FIELD")


def reject_constant(_):
    raise ValueError("non-JSON constant")


def decode(raw):
    try:
        value = json.loads(raw, parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise EventError("MALFORMED_JSON") from None
    if type(value) is not dict:
        raise EventError("MALFORMED_JSON")
    return validate(value)


def timestamp(value):
    if type(value) is not str or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+06:00", value):
        invalid()
    try:
        datetime.fromisoformat(value)
    except ValueError:
        invalid()
    return value


def nullable_date(value):
    if value is None:
        return None
    if type(value) is not str or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        invalid()
    try:
        date.fromisoformat(value)
    except ValueError:
        invalid()
    return value


def nonnegative(value):
    if type(value) is not int or value < 0:
        invalid()
    return value


def enum(words):
    return frozenset(words.split())


def check(value, schema):
    if isinstance(schema, type):
        if type(value) is not schema:
            invalid()
    elif isinstance(schema, frozenset):
        if type(value) is not str or value not in schema:
            invalid()
    elif isinstance(schema, dict):
        if type(value) is not dict:
            invalid()
        result = {}
        for key, field in schema.items():
            if key not in value or (value[key] is None and field is not nullable_date):
                raise EventError("MISSING_FIELD")
            result[key] = check(value[key], field)
        return result
    elif isinstance(schema, list):
        if type(value) is not list:
            invalid()
        return [check(item, schema[0]) for item in value]
    else:
        return schema(value)
    return value


CUSTOMER = dict(id=str, segment=enum("STUDENT SALARIED BUSINESS ELDERLY EXPAT_FAMILY GENERAL"),
                age_band=enum("18-25 26-35 36-45 46-59 60+"), home_geo=str,
                account_age_days=nonnegative, last_active_days=nonnegative, avg_monthly_out=nonnegative)
PAYEE = dict(account_id=str, bank=str, name=str)
RULESET = dict(version=str, default=dict(decision=enum("APPROVE HOLD DECLINE"), reason=str),
               rules=[dict(id=str, priority=int, enabled=bool, text=str)])
CONFIG = dict(night_start=timestamp, night_end=timestamp, hold_capacity_per_hour=nonnegative,
              gap_timeout_ms=nonnegative, accounts=[dict(account_id=str, customer_id=str, balance=nonnegative)],
              rules=RULESET)
MONEY = dict(customer=CUSTOMER, account_id=str, amount=int)
ENVELOPE = dict(session_id=str, seq=int, type=str, ts=timestamp, received_at=timestamp)
SCHEMAS = {
    "SESSION_START": dict(config=CONFIG),
    "SESSION_END": {},
    "RULES_UPDATE": dict(rules=RULESET),
    "ANALYST_VERDICT": dict(ref_seq=int, verdict=enum("FRAUD LEGIT")),
    "LOGIN": dict(customer=CUSTOMER, device_id=str, geo=str, success=bool),
    "SIM_SWAP": dict(customer=CUSTOMER),
    "DEVICE_CHANGE": dict(customer=CUSTOMER, old_device_id=str, new_device_id=str),
    "PASSWORD_RESET": dict(customer=CUSTOMER, device_id=str, method=str),
    "BENEFICIARY_ADD": dict(customer=CUSTOMER, beneficiary=PAYEE),
    "SALARY_CREDIT": dict(MONEY, source=str),
    "REMITTANCE_IN": dict(MONEY, source_country=str),
    "TRANSFER": dict(MONEY, rail=enum("NPSB BEFTN RTGS INTERNAL"), device_id=str, geo=str,
                     counterparty=dict(PAYEE, first_seen=nullable_date)),
    "MFS_CASHOUT": dict(MONEY, agent_id=str, geo=str),
    "CARD_TXN": dict(MONEY, card_id=str, merchant=dict(id=str, category=str, country=str), entry_mode=enum("POS ONLINE")),
    "BILL_PAY": dict(MONEY, biller_category=str),
}


def validate(value):
    event = check(value, ENVELOPE)
    kind = event["type"]
    if kind not in SCHEMAS:
        raise EventError("UNKNOWN_TYPE")
    event.update(check(value, SCHEMAS[kind]))
    if event["seq"] < 1 or event["received_at"] < event["ts"] or event.get("amount", 1) <= 0:
        invalid()
    if kind == "SESSION_START" and event["seq"] != 1:
        invalid()
    if kind in {"MFS_CASHOUT", "TRANSFER"} and "memo" in value:
        event["memo"] = None if value["memo"] is None else check(value["memo"], str)
    return event
