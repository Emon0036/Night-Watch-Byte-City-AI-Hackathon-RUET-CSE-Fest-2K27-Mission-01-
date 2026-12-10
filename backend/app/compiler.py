"""Optional bounded translation of rule text. Events never enter a provider request."""
import asyncio
import json
import os
from collections import OrderedDict
from dataclasses import asdict
from functools import lru_cache

import httpx

from .features import REGISTRY, BUILTINS, FIELDS
from .rules import CompileError, REASONS, compile_rules, dependencies

OPERATORS = set("eq neq gt gte lt lte in not_in contains_any is_missing".split())
REASON_CODES = {r.upper().replace(" ","_") for r in REASONS} | {"NONE"}
cache = OrderedDict()


@lru_cache(maxsize=1)
def instructions():
    catalog = {name:asdict(spec) for name,spec in REGISTRY.items()}
    return (
        "Translate only the supplied bank rule into one JSON object with fields when, then and stop. "
        "when is {all:[conditions]}, {any:[conditions]}, {not:condition}, or {fact:string,op:string,value:JSON}. "
        "Use only eq neq gt gte lt lte in not_in contains_any is_missing. Types are literal. Preserve every "
        "group, quoted value, comparison boundary, list and signed integer. Return unknown:<meaning> for an "
        "undefined fact or unsupported time window. The four outgoing payments are transfers, MFS cash-outs, "
        "card payments and bill payments. then is {decision:APPROVE|HOLD|DECLINE,reason:code,freeze:boolean}. "
        "The rule explicitly says when to stop and when to freeze. Preserve the outcome even if counterintuitive. "
        "Do not add tests suggested by the reason. Use whole minutes since, inclusive windows in minutes, "
        "and explicit inclusion of the current event to distinguish features. 'new' means null first_seen, "
        "'big' is >=10000, 'small' is <=100, 'failed' and 'success' refer to LOGIN success. "
        "The current event fields, built-ins, allowed reasons and historical catalog are "
        + json.dumps([sorted(FIELDS),sorted(BUILTINS),sorted(REASON_CODES),catalog])
    )


def valid_node(node, depth=1):
    if depth > 6 or not isinstance(node,dict):
        return False
    if set(node) == {"not"}:
        return valid_node(node["not"],depth+1)
    if set(node) in ({"all"},{"any"}):
        children = next(iter(node.values()))
        return isinstance(children,list) and all(valid_node(child,depth+1) for child in children)
    if set(node) != {"fact","op","value"} or not isinstance(node["fact"],str) or not isinstance(node["op"],str):
        return False
    value = node["value"]
    scalars = (str,int,bool,type(None))
    return node["op"] in OPERATORS and (type(value) in scalars or isinstance(value,list) and all(type(v) in scalars for v in value))


def validated(data):
    if not isinstance(data,dict) or set(data) != {"when","then","stop"}:
        raise CompileError("invalid translation")
    then = data["then"]
    if not (valid_node(data["when"]) and isinstance(then,dict) and set(then) == {"decision","reason","freeze"}
            and then["decision"] in ("APPROVE","HOLD","DECLINE") and isinstance(then["reason"],str)
            and then["reason"] in REASON_CODES and type(then["freeze"]) is bool and type(data["stop"]) is bool
            and (not then["freeze"] or then["decision"] == "DECLINE")):
        raise CompileError("invalid translation")
    return data


async def translate(client, text, url, model, key):
    cache_key = (url,model,text)
    if cache_key in cache:
        cache.move_to_end(cache_key)
        return cache[cache_key]
    headers = {"Authorization":"Bearer "+key} if key else {}
    res = await client.post(url,headers=headers,json={"model":model,"messages":[
        {"role":"system","content":instructions()},{"role":"user","content":text}],
        "response_format":{"type":"json_object"}})
    res.raise_for_status()
    data = validated(json.loads(res.json()["choices"][0]["message"]["content"]))
    cache[cache_key] = data
    if len(cache)>2048:
        cache.popitem(last=False)
    return data


async def compile_ruleset(metadata, deadline):
    url,model = os.getenv("NIGHT_WATCH_MODEL_URL"),os.getenv("NIGHT_WATCH_MODEL")
    if not url or not model:
        return compile_rules(metadata)
    ordered = sorted((r for r in metadata if r["enabled"]),key=lambda r:(r["priority"],r["id"]))
    try:
        async with asyncio.timeout_at(deadline), httpx.AsyncClient(timeout=5.0) as client:
            async def one(rule):
                try:
                    compiled,names = compile_rules([rule])
                    if not any(n.startswith("unknown:") for n in names):
                        return compiled[0]
                except CompileError:
                    pass
                result = await translate(client,rule["text"],url,model,os.getenv("NIGHT_WATCH_MODEL_KEY"))
                return dict(result,id=rule["id"])
            tasks = [asyncio.create_task(one(r)) for r in ordered]
            try:
                compiled = await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
    except (TimeoutError,httpx.HTTPError,KeyError,TypeError,ValueError,IndexError,RecursionError) as exc:
        raise CompileError("translation unavailable") from exc
    return compiled,{name for r in compiled for name in dependencies(r["when"])}
