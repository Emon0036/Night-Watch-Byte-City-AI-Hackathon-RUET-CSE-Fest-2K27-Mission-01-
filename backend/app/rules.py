import json
import operator
import re
import unicodedata
from functools import lru_cache
from .keywords import keyword


class CompileError(ValueError):
    pass


REASONS = ("account takeover", "mule activity", "social engineering scam", "card testing", "dormant reactivation")
ENUMS = {
    "mfs cash-out":"MFS_CASHOUT", "card payment":"CARD_TXN", "bill payment":"BILL_PAY",
    "salary credit":"SALARY_CREDIT", "incoming remittance":"REMITTANCE_IN",
    "password reset":"PASSWORD_RESET", "sim swap":"SIM_SWAP", "device change":"DEVICE_CHANGE",
    "beneficiary add":"BENEFICIARY_ADD", "analyst verdict":"ANALYST_VERDICT",
    "session start":"SESSION_START", "session end":"SESSION_END", "rules update":"RULES_UPDATE",
    "transfer":"TRANSFER", "login":"LOGIN", "expat family":"EXPAT_FAMILY",
    **{s:s.upper() for s in "rtgs npsb beftn internal online pos student salaried general business elderly fraud legit".split()}
}
NUMBER = r"-?\d+"
ATOM = r"§\d+§|-?\d+|true|false|null"
BOUNDARY = [
    ("gte",r"(?:at least)\s+("+NUMBER+r")"),
    ("lte",r"(?:no more than|at most)\s+("+NUMBER+r")"),
    ("gt",r"(?<!no )more than\s+("+NUMBER+r")"),
    ("lt",r"less than\s+("+NUMBER+r")"),
    ("gte",r"("+NUMBER+r")(?:\s+(?:minutes?|taka|times|days?|percent))?(?:\s+ago)?\s+or more"),
    ("lte",r"("+NUMBER+r")(?:\s+(?:minutes?|taka|times|days?|percent))?(?:\s+ago)?\s+or less"),
]
# Plain-word enum values only ever compare with the fact whose domain holds them.
DOMAINS = {
    "event.type": {"MFS_CASHOUT","CARD_TXN","BILL_PAY","SALARY_CREDIT","REMITTANCE_IN","PASSWORD_RESET","SIM_SWAP",
                   "DEVICE_CHANGE","BENEFICIARY_ADD","ANALYST_VERDICT","SESSION_START","SESSION_END","RULES_UPDATE",
                   "TRANSFER","LOGIN"},
    "event.rail": {"RTGS","NPSB","BEFTN","INTERNAL"},
    "event.customer.segment": {"STUDENT","SALARIED","GENERAL","BUSINESS","ELDERLY","EXPAT_FAMILY"},
    "event.entry_mode": {"ONLINE","POS"},
    "event.verdict": {"FRAUD","LEGIT"},
}
# Feature filters with fixed thresholds that are part of the feature, not the comparison.
FILTERS = {"f.small_card_10m":("lte",100), "f.dev_big_60m":("gte",10000)}


def boundary(name, s):
    found = sorted((m.start(1), op, int(m[1])) for op, pattern in BOUNDARY for m in re.finditer(pattern, s))
    if name in FILTERS:
        for item in found:
            if item[1:] == FILTERS[name] and len(found) > 1:
                found.remove(item)
                break
    return found[-1][1:] if found else None


def literal(token, strings):
    token = token.strip().removeprefix("the string ").removeprefix("the number ").strip()
    if re.fullmatch(r"§\d+§", token):
        return strings[int(token[1:-1])]
    if token in ("true", "false", "null"):
        return json.loads(token)
    if re.fullmatch(NUMBER, token):
        return int(token)
    if token in ENUMS:
        return ENUMS[token]
    raise CompileError("unrecognized literal")


def leaf(s, strings):
    name = keyword(s)
    def node(op, value):
        return {"fact":name, "op":op, "value":value}
    if "is missing or null" in s:
        return node("is_missing", None)
    lists = re.search(r"(contains any of these,? ignoring case|is (?:one|none) of)\b(?: these)?[: ,]*(.*)", s)
    if lists:
        op = {"is one of":"in","is none of":"not_in"}.get(lists[1],"contains_any")
        values = [] if "empty list" in lists[2] else [
            literal(v, strings) for v in re.split(r"\s*,\s*(?:(?:and|or) )?|\s+(?:and|or)\s+", lists[2])]
        return node(op,values)
    comparison = re.search(r"(?:is not equal to|is something other than|is equal to|equals?|is exactly|is|was|sells)\s+(?:(?:the|a) (?:number|string|boolean) )?("+ATOM+r")$", s)
    if comparison:
        return node("neq" if comparison[0].startswith(("is not","is something")) else "eq", literal(comparison[1],strings))
    if name == "event.customer.age_band":
        age = re.search(r"\b(60 or more|18[-–]25|26[-–]35|36[-–]45|46[-–]59|60\+)", s)
        if age:
            return node("eq",age[1].replace(" or more","+").replace("–","-"))
    found = boundary(name, s)
    if found:
        return node(*found)
    if name in {"counterparty.is_new","counterparty.confirmed_fraud","txn.geo_is_home","event.success"}:
        return node("eq", True)
    for phrase, value in ENUMS.items():
        if value in DOMAINS.get(name, ()) and re.search(r"\b"+phrase+r"s?\b",s):
            return node("neq" if re.search(r"not equal|other than",s) else "eq",value)
    raise CompileError("unrecognized comparison")


def condition(s, strings):
    s = s.strip(" ,.")
    if "empty list of conditions" in s and s.startswith(("all","any")):
        return {"all" if s.startswith("all") else "any":[]}
    # A leading "not" covers the whole clause only when it introduces a spoken
    # list or an empty group; otherwise it covers the next leaf or both/either
    # group, which condition_list handles as a prefix.
    for prefix in ("it is not the case that ", "it's not the case that "):
        rest = s[len(prefix):]
        if s.startswith(prefix) and (re.match(r"(?:any one of these|any of these|all of these)\s*:|\w+ (?:things|conditions)\b", rest)
                                     or "empty list of conditions" in rest):
            return {"not":condition(rest,strings)}
    for prefix, group in (("any one of these:","any"),("any of these:","any"),("all of these:","all")):
        if s.startswith(prefix):
            return condition_list(s[len(prefix):],strings,group)
    s = re.sub(r"^(?:three|two|four|five|all of these|all these) (?:things(?: come together)?|conditions)(?: are met)?\s*:\s*", "", s)
    return condition_list(s,strings,None)


def condition_list(s, strings, list_group):
    # Lists of literal operands use the same conjunctions as logical groups.
    # Protect only separators between literal tokens.
    operand = r"(?:(?:the (?:number|boolean|string) )?(?:"+ATOM+"|"+"|".join(map(re.escape,ENUMS))+r"))"
    sep = r"(?:,\s*(?:(?:or|and) )?|\s+(?:or|and)\s+)"
    protected = re.sub(r"((?:is (?:one|none) of(?: these)?|contains any of these,? ignoring case)[: ]+)("+operand+"(?:"+sep+operand+r")*)",
                       lambda m:m[1]+re.sub(sep, "~ ",m[2]),s)
    protected = re.sub(r", which is (?:never|always) (?:true|false)", "", protected)
    protected = re.sub(r"\bor (more|less|null)\b",r"OR_\1",protected)
    protected = protected.replace("these, ignoring case","these~ ignoring case")
    protected = protected.replace("on top of both of those ", "")
    # Leading explicit binary groups bind one child on either side of their
    # own conjunction. A nested prefix consumes its conjunction first.
    tokens = re.split(r"(,\s*(?:and |or )?|\s+and\s+|\s+or\s+)",protected)
    raw_items = tokens[::2]
    raw_separators = tokens[1::2]
    items, separators, joins = [], [], []
    for i, t in enumerate(raw_items):
        if t.strip():
            if items and i:
                separators.append(raw_separators[i-1].strip(", ") or "and")
                joins.append(raw_separators[i-1])
            items.append(t.strip())
    def read(index):
        part = items[index]
        prefixes = []
        while True:
            m = re.match(r"(both |either |all of these:|any one of these:|it is not the case that |it's not the case that )\s*(.*)",part)
            if not m:
                break
            prefixes.append("not" if "not the case" in m[1] else "any" if m[1].startswith(("either","any")) else "all")
            part = m[2]
        # A comma or "or" inside one condition ("transfers or MFS cash-outs",
        # ", including this one,") splits it; rejoin until it reads as one leaf.
        while True:
            restored = re.sub(r"OR_(more|less|null)",r"or \1",part).replace("~",",").replace("&","and").replace("|","or")
            try:
                expr = leaf(restored,strings)
                break
            except CompileError:
                if index + 1 >= len(items):
                    raise
                part = part + joins[index] + items[index+1]
                index += 1
        index += 1
        for group in reversed(prefixes):
            if group == "not":
                expr = {"not":expr}
                continue
            if index >= len(items):
                raise CompileError("group missing operand")
            right, index = read(index)
            expr = {group:[expr,right]}
        return expr,index
    if not items:
        raise CompileError("empty condition")
    result, index = read(0)
    if list_group:
        children = [result]
        while index < len(items):
            child,index = read(index)
            children.append(child)
        return {list_group:children}
    while index < len(items):
        group = "any" if separators[index-1] == "or" else "all"
        child,index = read(index)
        result = {group:[result,child]}
    return result


@lru_cache(maxsize=2048)
def compile_text(text):
    strings = []
    def quote(m):
        strings.append(json.loads(m[0]) if m[0].startswith('"') else m[0][1:-1])
        return f"§{len(strings)-1}§"
    try:
        s = re.sub(r'"(?:\\.|[^"\\])*"|“[^”]*”',quote,text).lower().replace("’","'")
    except ValueError as exc:
        raise CompileError("invalid quote") from exc
    s = " ".join(s.split())
    match = re.search(r"\b(approve|hold|decline) it\b",s)
    if not match:
        raise CompileError("missing outcome")
    stop = "don't check any further rules" in s
    if not stop and "keep checking the rest" not in s:
        raise CompileError("missing continuation")
    if match.start():
        clause = re.sub(r"^(whenever|if|when)\s+","",s[:match.start()]).rstrip(" ,")
        clause = re.sub(r",?\s*then$","",clause)
    else:
        parts = re.split(r"\b(?:whenever|when|if)\b",s,maxsplit=1)
        if len(parts) != 2:
            raise CompileError("missing condition")
        clause = re.split(r"\.\s+|,? and (?:don't check|keep checking)",parts[1])[0]
    # These parentheticals enumerate the outgoing-payment family.
    clause = re.sub(r"\((?:a )?transfers?, mfs cash-outs?, card payments? or bill payments?\)", "", clause)
    reason = next((r.upper().replace(" ","_") for r in REASONS if re.search(r"\bas (?:an? )?"+r+r"\b",s[match.end():])),None)
    if reason is None and "no fraud reason" not in s:
        raise CompileError("missing reason")
    return condition(clause,strings),dict(decision=match[1].upper(),reason=reason or "NONE",
                                          freeze=match[1]=="decline" and "freeze the account" in s),stop


def dependencies(node):
    if "fact" in node:
        yield node["fact"]
    elif "not" in node:
        yield from dependencies(node["not"])
    else:
        for child in next(iter(node.values())):
            yield from dependencies(child)


def compile_rules(metadata):
    rules, names = [], set()
    for rule in sorted(metadata,key=lambda r:(r["priority"],r["id"])):
        if rule["enabled"]:
            when,then,stop = compile_text(rule["text"])
            names.update(dependencies(when))
            rules.append(dict(id=rule["id"],when=when,then=then,stop=stop))
    return rules,names


def matches(node, values):
    if "all" in node:
        return all(matches(child,values) for child in node["all"])
    if "any" in node:
        return any(matches(child,values) for child in node["any"])
    if "not" in node:
        return not matches(node["not"],values)
    fact, op, value = values.get(node["fact"]), node["op"], node["value"]
    if op == "is_missing":
        return fact is None
    if fact is None:
        return False
    if op in ("eq","neq"):
        return type(fact) is type(value) and ((fact == value) == (op == "eq"))
    if op in ("in","not_in"):
        return isinstance(value,list) and (any(type(fact) is type(v) and fact == v for v in value) == (op == "in"))
    if op == "contains_any":
        def norm(v):
            return unicodedata.normalize("NFC",v).lower()
        return isinstance(fact,str) and isinstance(value,list) and all(isinstance(v,str) for v in value) and any(norm(v) in norm(fact) for v in value)
    comparisons = dict(gt=operator.gt,gte=operator.ge,lt=operator.lt,lte=operator.le)
    return type(fact) is int and type(value) is int and comparisons[op](fact,value)


def aggregate(matched, default):
    if not matched:
        return default["decision"],[default["reason"]],[],False
    severity = {"APPROVE":0,"HOLD":1,"DECLINE":2}
    decision = max((r["then"]["decision"] for r in matched),key=severity.get)
    reasons = list(dict.fromkeys(r["then"]["reason"] for r in matched if r["then"]["reason"] != "NONE"))
    return decision,reasons or ["NONE"],[r["id"] for r in matched],any(r["then"]["freeze"] for r in matched)


def evaluate(rules, default, values):
    matched = []
    for r in rules:
        if matches(r["when"],values):
            matched.append(r)
            if r["stop"]:
                break
    return aggregate(matched,default)
