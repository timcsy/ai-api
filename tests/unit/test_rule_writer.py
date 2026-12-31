"""063 US5: what we ask a model for, and what we accept back."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from ai_api.services import rule_writer as w
from ai_api.services.join_rules import matches

GROUPS = {"學生": "g1", "老師": "g2"}


def answer(**body: Any) -> str:
    return json.dumps({"rules": [], "questions": [], **body}, ensure_ascii=False)


def rule(**over: Any) -> dict[str, Any]:
    return {"name": "學生", "conditions": {"name_pattern": r"s\d+"}, "groups": ["學生"], **over}


def test_a_drafted_rule_does_what_it_says() -> None:
    out = w.read_rules(answer(rules=[rule()]), GROUPS)
    assert out["questions"] == []
    (r,) = out["rules"]
    assert (r["name"], r["group_ids"]) == ("學生", ["g1"])

    def who(email: str) -> Any:
        return SimpleNamespace(email=email, provider=None)
    assert matches(r["conditions"], who("s123@x")) and not matches(r["conditions"], who("sam@x"))


def test_text_around_the_answer_is_fine() -> None:
    assert w.read_rules("好的：\n```json\n" + answer(rules=[rule()]) + "\n```", GROUPS)["rules"]


@pytest.mark.parametrize("bad", [
    "抱歉，我不能", "[1]", "{}", answer(rules="x"),
    answer(rules=[rule(conditions={})]),
    answer(rules=[rule(conditions={"is_admin": True})]),  # not a condition we know
    answer(rules=[rule(conditions={"name_pattern": "(a+)+"})]),  # slow to check
])
def test_anything_else_is_refused(bad: str) -> None:
    with pytest.raises(w.BadAnswer):
        w.read_rules(bad, GROUPS)


def test_a_group_that_does_not_exist_becomes_a_question() -> None:
    out = w.read_rules(answer(rules=[rule(groups=["家長"])]), GROUPS)
    assert out["rules"][0]["group_ids"] == []
    assert "家長" in out["questions"][0]


def test_an_unclear_description_gives_questions_only() -> None:
    out = w.read_rules(answer(questions=["學校信箱的網域是什麼？"]), GROUPS)
    assert out == {"rules": [], "questions": ["學校信箱的網域是什麼？"]}


def test_only_the_description_and_group_names_are_sent() -> None:
    sent = json.dumps(w.rule_messages("學生是 s 開頭", GROUPS), ensure_ascii=False)
    assert "學生是 s 開頭" in sent and "老師" in sent
    assert "g1" not in sent


PEOPLE = [SimpleNamespace(id=f"m{i}", email=e, display_name=None) for i, e in enumerate(
    ["amy@school.edu", "bob@school.edu", "cat@school.edu", "cat@other.edu"])]


def test_roster_lines_are_tied_to_accounts_before_sending() -> None:
    lines, unknown = w.match_roster("amy 三年一班\n\nBOB@school.edu, 三年二班\ncat 一班\nzoe 一班\n", PEOPLE)
    assert [(p.id, text) for p, text in lines] == [("m0", "amy 三年一班"), ("m1", "BOB@school.edu, 三年二班")]
    assert unknown == ["cat 一班", "zoe 一班"]  # two people are called cat; nobody is zoe


def test_the_model_can_only_point_at_lines_and_groups_that_exist() -> None:
    lines, _ = w.match_roster("amy a\nbob b", PEOPLE)
    body = json.dumps({"groups": [{"group": "學生", "lines": [1, 1, 9]}, {"group": "家長", "lines": [2]}], "questions": []})
    out = w.read_roster(body, lines, GROUPS)
    assert out["groups"] == [{"group_id": "g1", "name": "學生", "members": [{"id": "m0", "email": "amy@school.edu", "display_name": None}]}]
    assert out["unplaced"] == ["bob b"]
    assert "家長" in out["questions"][0]


@pytest.mark.parametrize("bad", ["no", '{"groups": [{"group": 1}]}', '{"groups": [{"group": "學生", "lines": ["amy"]}]}'])
def test_a_bad_roster_answer_is_refused(bad: str) -> None:
    with pytest.raises(w.BadAnswer):
        w.read_roster(bad, [], GROUPS)
