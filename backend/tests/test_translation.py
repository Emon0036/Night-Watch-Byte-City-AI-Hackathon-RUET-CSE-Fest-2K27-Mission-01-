import asyncio
import json
import httpx
import pytest

from backend.app import compiler
from backend.app.rules import compile_text, CompileError
from .samples import rule


@pytest.mark.parametrize("clause,required",[
    ('the memo contains any of these, ignoring case: " A and B ", "বাংলা", or "Decline it"',{"fact":"event.memo","op":"contains_any","value":[" A and B ","বাংলা","Decline it"]}),
    ('the merchant country is none of these: "BD"',{"fact":"event.merchant.country","op":"not_in","value":["BD"]}),
    ('the amount is one of these: 1, true, or "1"',{"fact":"event.amount","op":"in","value":[1,True,"1"]}),
    ('the amount is one of an empty list of values, which is never true',{"fact":"event.amount","op":"in","value":[]}),
    ('the amount is not equal to the string "7000"',{"fact":"event.amount","op":"neq","value":"7000"}),
    ('whether the payee is new equals the number 1',{"fact":"counterparty.is_new","op":"eq","value":1}),
    ('the memo is missing or null',{"fact":"event.memo","op":"is_missing","value":None}),
    ('customers aged 60 or more',{"fact":"event.customer.age_band","op":"eq","value":"60+"}),
    ('all of an empty list of conditions are met, which is always true',{"all":[]}),
    ('it is not the case that either the amount is less than -5 or the amount is more than 4294967296',
     {"not":{"any":[{"fact":"event.amount","op":"lt","value":-5},{"fact":"event.amount","op":"gt","value":4294967296}]}}),
])
def test_condition_forms(clause,required):
    actual,_,_=compile_text("If "+clause+", then approve it with no fraud reason and keep checking the rest.")
    assert actual==required


def test_model_fallback_sends_only_text_and_caches_success(monkeypatch):
    monkeypatch.setenv("NIGHT_WATCH_MODEL_URL","https://model.invalid")
    monkeypatch.setenv("NIGHT_WATCH_MODEL","test")
    calls=[]
    ast={"when":{"fact":"event.amount","op":"gt","value":2},"then":{"decision":"APPROVE","reason":"NONE","freeze":False},"stop":False}
    def handle(req):
        calls.append(json.loads(req.content))
        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(ast)}}]})
    original=httpx.AsyncClient
    monkeypatch.setattr(compiler.httpx,"AsyncClient",lambda **kw:original(transport=httpx.MockTransport(handle),**kw))
    compiler.cache.clear()
    async def run():
        for _ in range(2):
            rules,dependencies=await compiler.compile_ruleset([rule("A test translation")],asyncio.get_running_loop().time()+2)
            assert dependencies=={"event.amount"} and rules[0]["id"]=="R"
    asyncio.run(run())
    assert len(calls)==1 and calls[0]["messages"][1]["content"]=="A test translation"


@pytest.mark.parametrize("node",[{"fact":"f","op":"execute","value":0},{"any":1},{"not":{}},{"all":[{"extra":1}]}])
def test_invalid_provider_ast(node):
    with pytest.raises(CompileError):
        compiler.validated({"when":node,"then":{"decision":"DECLINE","freeze":False,"reason":"NONE"},"stop":False})
