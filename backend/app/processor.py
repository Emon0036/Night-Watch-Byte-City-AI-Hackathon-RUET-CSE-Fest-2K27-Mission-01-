from collections import Counter
from .features import BUILTINS, REGISTRY, OUT, resolve
from .rules import evaluate, CompileError
from .compiler import compile_ruleset
from .validation import EventError


def ack():
    return dict(decision="ACK", reason_codes=["NONE"], matched_rules=[], actions=[])


class Night:
    def __init__(self, config):
        self.balances = {a["account_id"]: a["balance"] for a in config["accounts"]}
        self.owners = {a["account_id"]: a["customer_id"] for a in config["accounts"]}
        self.gap_seconds = config["gap_timeout_ms"] / 1000
        self.capacity = config["hold_capacity_per_hour"]
        self.used = Counter()
        self.holds = {}
        self.history = []
        self.by_seq = {}
        self.frozen = set()
        self.fraud = set()
        self.rules = []
        self.default = config["rules"]["default"]
        self.dependencies = set()

    def check_accounts(self, event):
        if "amount" not in event:
            return
        account = event["account_id"]
        if account not in self.balances:
            raise EventError("UNKNOWN_ACCOUNT")
        if self.owners[account] != event["customer"]["id"]:
            raise EventError("INVALID_FIELD")
        if event.get("rail") == "INTERNAL":
            receiver = event["counterparty"]["account_id"]
            if receiver not in self.balances:
                raise EventError("UNKNOWN_ACCOUNT")
            if receiver == account:
                raise EventError("INVALID_FIELD")

    def verdict(self, event):
        ref = event["ref_seq"]
        original = self.by_seq.get(ref)
        if original is None:
            return
        fraud = event["verdict"] == "FRAUD"
        if fraud and original["type"] == "TRANSFER":
            self.fraud.add(original["counterparty"]["account_id"])
        if self.holds.pop(ref, None):
            if fraud:
                self.balances[original["account_id"]] += original["amount"]
            elif original.get("rail") == "INTERNAL":
                self.balances[original["counterparty"]["account_id"]] += original["amount"]

    def money(self, event):
        account, amount = event["account_id"], event["amount"]
        body = ack()
        reasons = ["NONE"]
        decision = "APPROVE"
        if event["type"] not in OUT:
            self.balances[account] += amount
        elif account in self.frozen:
            decision, reasons = "DECLINE", ["ACCOUNT_FROZEN"]
        elif self.balances[account] < amount:
            decision, reasons = "DECLINE", ["INSUFFICIENT_FUNDS"]
        else:
            values = {name: resolve(name, event, self) for name in self.dependencies}
            body["facts"] = {k: v for k, v in values.items() if k in BUILTINS or k in REGISTRY}
            decision, reasons, matches, freeze = evaluate(self.rules, self.default, values)
            body["matched_rules"] = matches
            hour = event["ts"][:13]
            if decision == "HOLD" and self.used[hour] >= self.capacity:
                decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            if decision == "HOLD":
                self.used[hour] += 1
                self.holds[event["seq"]] = True
            if decision != "DECLINE":
                self.balances[account] -= amount
            if decision == "APPROVE" and event.get("rail") == "INTERNAL":
                self.balances[event["counterparty"]["account_id"]] += amount
            if freeze and decision == "DECLINE":
                self.frozen.add(account)
                body["actions"].append(dict(type="FREEZE", account_id=account))
        body.update(decision=decision, reason_codes=reasons, balance_after=self.balances[account])
        source = ", ".join(body["matched_rules"]) or event["type"]
        body["explanation"] = f"{decision} for {source} ({', '.join(reasons)}). Available balance {self.balances[account]} Taka."
        return body

    async def process(self, event, deadline):
        status, body = 200, ack()
        kind = event["type"]
        if kind in ("SESSION_START", "RULES_UPDATE"):
            incoming = event.get("config", event)["rules"]
            try:
                self.rules, self.dependencies = await compile_ruleset(incoming["rules"], deadline)
                self.default = incoming["default"]
            except CompileError:
                status, body = 422, {"error": "COMPILATION_FAILED"}
        elif kind == "ANALYST_VERDICT":
            self.verdict(event)
        elif "amount" in event:
            body = self.money(event)
        self.history.append(event)
        self.by_seq[event["seq"]] = event
        return status, body

    def restore(self, event, body, compiled):
        """Recover the exact committed decision without recompiling old English."""
        if compiled:
            self.rules, self.default, names = compiled
            self.dependencies = set(names)
        if event["type"] == "ANALYST_VERDICT":
            self.verdict(event)
        if "amount" in event:
            account = event["account_id"]
            self.balances[account] = body["balance_after"]
            if body["actions"]:
                self.frozen.add(account)
            if body["decision"] == "HOLD":
                self.holds[event["seq"]] = True
                self.used[event["ts"][:13]] += 1
            elif body["decision"] == "APPROVE" and event.get("rail") == "INTERNAL":
                self.balances[event["counterparty"]["account_id"]] += event["amount"]
        self.history.append(event)
        self.by_seq[event["seq"]] = event
