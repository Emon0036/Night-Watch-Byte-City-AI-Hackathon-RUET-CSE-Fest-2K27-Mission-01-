import pytest

from backend.app.rules import matches,compile_rules,evaluate,compile_text
from .samples import rule


@pytest.mark.parametrize("op,fact,value,want",[
    ("eq",True,1,False),("neq",1,True,False),("eq"," A","a",False),("neq","a","A",True),
    ("gt",2**40,2**39,True),("gte",-5,-5,True),("lt",-6,-5,True),("lte",False,1,False),
    ("in",1,[True,1],True),("not_in",1,[True],True),("not_in",None,[],False),("neq",None,"",False),
    ("not_in","",[],True),("in","",[],False),("contains_any","É",["é"],True),
    ("contains_any","বাংলা",[""],True),("contains_any","",[],False),("contains_any","",["",1],False),
    ("is_missing","",None,False),("is_missing",None,123,True)])
def test_operator(op,fact,value,want):
    assert matches({"fact":"a","op":op,"value":value},{"a":fact}) is want


def test_evaluation_order_stop_dependencies():
    text="If the amount is at least 1, hold it as mule activity and keep checking the rest."
    rules,names=compile_rules([rule(text,"z"),rule(text.replace("hold it","decline it").replace("keep checking the rest","don't check any further rules"),"a"),
        rule(text.replace("the amount","the balance"),"later",2),rule(text.replace("the amount","the local hour"),"off",4,False)])
    assert names=={"event.amount","account.balance"}
    assert evaluate(rules,{"decision":"APPROVE","reason":"NONE"},{"event.amount":10})==("DECLINE",["MULE_ACTIVITY"],["a"],False)
    assert matches({"all":[]},{}) and not matches({"any":[]},{})
    assert matches({"not":{"fact":"unknown","op":"neq","value":1}},{})
