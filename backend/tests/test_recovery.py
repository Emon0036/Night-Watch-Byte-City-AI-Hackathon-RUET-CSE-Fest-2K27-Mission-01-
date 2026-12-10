import asyncio

import pytest

from backend.app.session_manager import Sessions
from backend.app.validation import EventError
from .samples import samples, rule


def test_restart_committed_rules_gap_hold_verdict_and_original_http(tmp_path):
    async def run():
        path = tmp_path/"night.sqlite3"
        sessions = Sessions(path)
        start,event,tx = samples(gap=5)
        start["config"]["rules"]["rules"] = [rule("If the amount is at least 5, hold it as mule activity and keep checking the rest.")]
        await sessions.submit(start)
        original = await sessions.submit(tx(3))
        assert original[1]["decision"]=="HOLD"
        update = event(4,"RULES_UPDATE",rules={**start["config"]["rules"],"rules":[rule("broken")]})
        assert (await sessions.submit(update))[0]==422
        sessions.journal.close()
        sessions = Sessions(path)
        assert await sessions.submit(tx(3))==original
        assert (await sessions.submit(update))[0]==422
        with pytest.raises(EventError,match="STALE_SEQ"):
            await sessions.submit(tx(2))
        assert (await sessions.submit(tx(5)))[1]["reason_codes"]==["HOLD_CAPACITY_EXCEEDED"]
        await sessions.submit(event(6,"ANALYST_VERDICT",ref_seq=3,verdict="LEGIT"))
        sessions.journal.close()
        sessions = Sessions(path)
        await sessions.submit(event(7,"ANALYST_VERDICT",ref_seq=3,verdict="LEGIT"))
        night = sessions.sessions[start["session_id"]].night
        assert night.balances=={"A-a":80,"A-b":20}
        assert not night.holds
        assert len(night.history)==6
        sessions.journal.close()
    asyncio.run(run())
