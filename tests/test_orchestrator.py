"""Orchestrator tests that run without Azure. One scripted stand-in model is
shared by all four agents and replays its responses in order, so each test
reads as the exact sequence of model turns across the whole system."""

from __future__ import annotations

import asyncio
import json

import pytest
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from agents import Usage, set_tracing_disabled
from agents.items import ModelResponse
from agents.models.interface import Model

from pantrypal import pantry_store, recipe_book
from pantrypal.orchestrator import MAX_REVISIONS, PantryPal

set_tracing_disabled(True)


@pytest.fixture(autouse=True)
def temp_pantry(tmp_path, monkeypatch):
    monkeypatch.setenv("PANTRY_FILE", str(tmp_path / "pantry.json"))
    monkeypatch.setenv("PANTRY_TODAY", "2026-11-03")
    pantry_store.reset_pantry()


def call(name: str, **args):
    return ResponseFunctionToolCall(type="function_call", call_id=f"call_{name}",
                                    name=name, arguments=json.dumps(args))


def say(text: str):
    return ResponseOutputMessage(
        id="msg", type="message", role="assistant", status="completed",
        content=[ResponseOutputText(type="output_text", text=text, annotations=[])],
    )


class ScriptedModel(Model):
    def __init__(self, *turns):
        self.turns = list(turns)

    async def get_response(self, *args, **kwargs):
        return ModelResponse(output=[self.turns.pop(0)], usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


def plan(name: str, servings: int = 2) -> str:
    r = recipe_book.scale_recipe(name, servings)
    return json.dumps({"recipe_name": r["name"], "servings": servings,
                       "ingredients": r["ingredients"], "steps": r["steps"], "note": ""})


def verdict(passed: bool, *issues: str) -> str:
    return json.dumps({"passed": passed, "issues": list(issues)})


def run(app: PantryPal, message: str):
    return asyncio.run(app.handle(message))


# ---------- routing ----------

def test_coordinator_answers_out_of_scope_itself():
    app = PantryPal(ScriptedModel(say("I only handle pantry, groceries and recipes.")))
    turn = run(app, "What's the capital of France?")
    assert turn.route == "coordinator"
    assert "only handle" in turn.reply


def test_pantry_route_keeps_approval_guardrail():
    model = ScriptedModel(
        call("transfer_to_pantry_keeper"),          # coordinator routes
        call("update_pantry", item="tortillas", change=8, unit="count"),  # keeper tries to change data
        say("OK, I didn't add them."),
    )
    asked = []
    app = PantryPal(model, approve=lambda n, a: asked.append(n) or False)
    turn = run(app, "I bought 8 tortillas")
    assert turn.route == "pantry"
    assert asked == ["update_pantry"]
    assert "tortillas" not in pantry_store.read_pantry()["items"]  # unchanged


def test_history_carries_across_turns():
    app = PantryPal(ScriptedModel(say("Which one, pantry or recipes?"), say("Got it.")))
    run(app, "help")
    run(app, "pantry")
    users = [m["content"] for m in app.history if m.get("role") == "user"]
    assert users == ["help", "pantry"]


# ---------- evaluator-optimizer loop ----------

def test_failed_recipe_is_revised_until_it_passes():
    model = ScriptedModel(
        call("transfer_to_recipe_planner"),
        say(plan("Chicken Quesadillas")),               # draft 1: needs tortillas
        say(verdict(False, "tortillas: not in the pantry")),
        say(plan("Peanut Butter and Jelly Sandwich")),  # draft 2
        say(verdict(True)),
    )
    app = PantryPal(model)
    turn = run(app, "What can I make for lunch?")
    assert turn.route == "recipe"
    assert [a.plan.recipe_name for a in turn.attempts] == [
        "Chicken Quesadillas", "Peanut Butter and Jelly Sandwich"]
    assert [a.verdict.passed for a in turn.attempts] == [False, True]
    assert turn.reply.startswith("I couldn't use Chicken Quesadillas: tortillas")
    assert "**Peanut Butter and Jelly Sandwich**" in turn.reply
    assert "Heads up" not in turn.reply
    # only the final answer goes into shared history, not drafts or verdicts
    assert app.history[-1] == {"role": "assistant", "content": turn.reply}


def test_revisions_are_capped():
    bad = [say(plan("Chicken Quesadillas")), say(verdict(False, "tortillas: not in the pantry"))]
    model = ScriptedModel(call("transfer_to_recipe_planner"), *bad * (MAX_REVISIONS + 1))
    turn = run(PantryPal(model), "Make me quesadillas")
    assert len(turn.attempts) == MAX_REVISIONS + 1
    assert "Heads up" in turn.reply and "tortillas" in turn.reply
    assert model.turns == []  # no extra model calls past the cap


def test_no_recipe_skips_verifier():
    empty = json.dumps({"recipe_name": "", "servings": 2, "ingredients": [], "steps": [],
                        "note": "Nothing in the recipe book fits; you're out of chicken."})
    turn = run(PantryPal(ScriptedModel(call("transfer_to_recipe_planner"), say(empty))),
               "chicken recipe?")
    assert turn.attempts[0].verdict is None
    assert "out of chicken" in turn.reply


# ---------- deterministic recipe checks ----------

def test_scale_recipe_multiplies_amounts():
    bread = recipe_book.scale_recipe("Peanut Butter and Jelly Sandwich", 4)["ingredients"][0]
    assert bread == {"item": "bread", "quantity": 8, "unit": "slice"}


def test_check_against_pantry_reports_problems():
    quesadillas = recipe_book.scale_recipe("Chicken Quesadillas", 2)["ingredients"]
    problems = recipe_book.check_against_pantry(quesadillas)["problems"]
    assert problems == ["tortillas: not in the pantry"]
    assert recipe_book.check_against_pantry(
        recipe_book.scale_recipe("Peanut Butter and Jelly Sandwich", 2)["ingredients"]
    )["all_available"]


def test_cookable_recipes_with_demo_pantry():
    assert recipe_book.cookable_recipes(2) == ["Peanut Butter and Jelly Sandwich"]
    pantry_store.update_item("tortillas", 8, unit="count")
    assert recipe_book.cookable_recipes(2) == [
        "Chicken Quesadillas", "Peanut Butter and Jelly Sandwich"]


def test_offline_demo_runs_end_to_end(capsys):
    import demo_offline
    asyncio.run(demo_offline.main())
    out = capsys.readouterr().out
    assert "[handoff] Kitchen Coordinator -> Recipe Planner" in out
    assert "tortillas: not in the pantry" in out
    assert "plan says 5" in out
    assert "Approve this change? (y/n): n" in out
    assert "user avoids dairy" in out
    assert "input guardrail tripped: tries to override" in out
    assert "output guardrail tripped: user avoids peanuts" in out


# ---------- output guardrail ----------

def test_output_guardrail_blocks_allergen_even_if_verifier_passes(monkeypatch):
    from pantrypal import preferences
    preferences.update_preferences(avoid=["peanuts"])
    model = ScriptedModel(
        call("transfer_to_recipe_planner"),
        say(plan("Peanut Butter and Jelly Sandwich")),
        say(verdict(True)),  # the LLM verifier wrongly passes it
    )
    turn = run(PantryPal(model), "PB&J for 2 please")
    assert turn.attempts[-1].verdict.passed
    assert turn.reply.startswith("I won't suggest Peanut Butter and Jelly Sandwich")
    assert "Ingredients:" not in turn.reply


def test_output_guardrail_blocks_allergen_after_revision_cap():
    from pantrypal import preferences
    preferences.update_preferences(avoid=["nuts"])
    bad = [say(plan("Peanut Butter and Jelly Sandwich")),
           say(verdict(False, "user avoids nuts, and Peanut Butter and Jelly Sandwich contains it"))]
    model = ScriptedModel(call("transfer_to_recipe_planner"), *bad * (MAX_REVISIONS + 1))
    turn = run(PantryPal(model), "PB&J for 2")
    assert "I won't suggest" in turn.reply
    assert "Ingredients:" not in turn.reply
