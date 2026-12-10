"""Bangla / Banglish quoted values, NFC + case-insensitive contains_any, refusal to guess unreadable text,
and duplicate (repeated) requests. Synthetic data only."""
import asyncio
import unicodedata

import httpx
import pytest

from backend.app.main import app
from backend.app.rules import CompileError, compile_text, matches
from .samples import samples, rule

MEMO_RULE = ('If the memo contains any of these, ignoring case: "টাকা পাঠাও", "Bkash Kore Dao", "লটারি", '
             'hold it as a social engineering scam and keep checking the rest.')


def test_bangla_and_banglish_values_are_kept_exactly():
    when, then, stop = compile_text(MEMO_RULE)
    assert when == {"fact": "event.memo", "op": "contains_any", "value": ["টাকা পাঠাও", "Bkash Kore Dao", "লটারি"]}
    assert then == {"decision": "HOLD", "reason": "SOCIAL_ENGINEERING_SCAM", "freeze": False} and stop is False


@pytest.mark.parametrize("memo,hit", [
    ("bkash kore dao ekhoni", True),                                  # Banglish, different case
    ("BKASH KORE DAO", True),
    (unicodedata.normalize("NFD", "আপনি লটারি জিতেছেন"), True),         # Bangla, decomposed Unicode
    ("দ্রুত টাকা পাঠাও", True),                                         # Bangla substring
    ("monthly rent", False),
])
def test_contains_any_is_nfc_and_case_insensitive(memo, hit):
    when, _, _ = compile_text(MEMO_RULE)
    assert matches(when, {"event.memo": memo}) is hit


@pytest.mark.parametrize("text", [
    "যদি পরিমাণ 50000 টাকার বেশি হয়, তাহলে বাতিল করুন।",              # whole rule in Bangla
    "Jodi amount 50000 takar beshi hoy tahole decline koro.",          # whole rule in Banglish
    "If the moon is blue, approve it.",                                # English with no outcome/continuation
])
def test_unreadable_rule_text_is_refused_not_guessed(text):
    with pytest.raises(CompileError):
        compile_text(text)


def test_unreadable_ruleset_answers_422_and_duplicate_gets_same_422():
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            start, _, tx = samples()
            start["config"]["rules"]["rules"] = [rule("Jodi amount 50000 takar beshi hoy tahole decline koro.")]
            first = await c.post("/decide", json=start)
            again = await c.post("/decide", json=start)
            assert (first.status_code, first.json()) == (again.status_code, again.json()) == (422, {"error": "COMPILATION_FAILED"})
            assert (await c.post("/decide", json=tx(2))).json()["decision"] == "APPROVE"   # default ruleset applies
    asyncio.run(go())


def test_repeated_request_gets_identical_answer_and_changes_nothing():
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            start, _, tx = samples()
            await c.post("/decide", json=start)
            answers = [(await c.post("/decide", json=tx(2))).json() for _ in range(5)]
            assert all(a == answers[0] for a in answers) and answers[0]["balance_after"] == 90   # debited once
            assert (await c.post("/decide", json=tx(3))).json()["balance_after"] == 80
            changed = await c.post("/decide", json=tx(2, amount=20))
            assert (changed.status_code, changed.json()) == (409, {"error": "PAYLOAD_MISMATCH"})
    asyncio.run(go())
