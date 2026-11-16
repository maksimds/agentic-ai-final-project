"""Reproducible PantryPal run that needs no Azure key.

    python demo_offline.py

A scripted stand-in replaces the Azure model: it decides what each agent says
and which tool it calls, so the run is the same every time. Everything else is
the real system: the SDK handoffs, the orchestrator's verify/revise loop, the
approval pause, the tools, the pantry and preference files, and the verifier's
code checks. Verifier verdicts are built from the real check_recipe output.

The run uses a temporary pantry and preference file, so your data is untouched.
For the same flow against Azure, run:  python run_pantrypal.py --reset --trace
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from agents import Usage, set_tracing_disabled
from agents.items import ModelResponse
from agents.models.interface import Model

set_tracing_disabled(True)

_tmp = Path(tempfile.mkdtemp(prefix="pantrypal-demo-"))
os.environ["PANTRY_FILE"] = str(_tmp / "pantry.json")
os.environ["PREFERENCES_FILE"] = str(_tmp / "preferences.json")
os.environ["PANTRY_TODAY"] = "2026-11-03"

from pantrypal import pantry_store, preferences, recipe_book  # noqa: E402
from pantrypal.orchestrator import PantryPal  # noqa: E402
from pantrypal.trace import TraceHooks  # noqa: E402

_ids = iter(range(1, 10_000))


def call(name: str, **args):
    return ResponseFunctionToolCall(type="function_call", call_id=f"call_{next(_ids)}",
                                    name=name, arguments=json.dumps(args))


def say(text: str):
    return ResponseOutputMessage(
        id="msg", type="message", role="assistant", status="completed",
        content=[ResponseOutputText(type="output_text", text=text, annotations=[])])


class ScriptedModel(Model):
    """Replays model turns in order. A turn may be a callable, evaluated when it
    is reached, so it can depend on what the real tools did before it."""

    def __init__(self, *turns):
        self.turns = list(turns)

    async def get_response(self, *args, **kwargs):
        turn = self.turns.pop(0)
        return ModelResponse(output=[turn() if callable(turn) else turn],
                             usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


def plan(name: str, servings: int = 2, **override_qty):
    r = recipe_book.scale_recipe(name, servings)
    ings = [{**i, "quantity": override_qty.get(i["item"].replace(" ", "_"), i["quantity"])}
            for i in r["ingredients"]]
    return {"recipe_name": r["name"], "servings": servings, "ingredients": ings,
            "steps": r["steps"], "note": ""}


def planner_turns(p: dict):
    """Planner: check preferences and recipes, scale, return the plan."""
    return [call("get_preferences"), call("get_recipes", servings=p["servings"]),
            call("scale_portions", recipe_name=p["recipe_name"], servings=p["servings"]),
            say(json.dumps(p))]


def verifier_turns(p: dict):
    """Verifier: call the real check_recipe tool, then report what it found."""
    def verdict():
        found = recipe_book.check_recipe(p["recipe_name"], p["servings"], p["ingredients"])
        issues = found["pantry_problems"] + found["portion_problems"] + found["preference_problems"]
        return say(json.dumps({"passed": not issues, "issues": issues}))
    return [call("check_recipe", recipe_name=p["recipe_name"], servings=p["servings"],
                 ingredients=p["ingredients"]), verdict]


def scripted_answers(*answers: bool):
    queue = list(answers)

    def approve(tool: str, args: dict) -> bool:
        ok = queue.pop(0)
        print(f"  [approval needed] {tool}({json.dumps(args)})")
        print(f"  Approve this change? (y/n): {'y' if ok else 'n'}")
        return ok
    return approve


async def turn(app: PantryPal, message: str) -> None:
    print(f"\nYou: {message}")
    result = await app.handle(message)
    print(f"  [route] {result.route}")
    print("PantryPal: " + result.reply.replace("\n", "\n           "))


def banner(text: str) -> None:
    print("\n" + "=" * 78 + f"\n{text}\n" + "=" * 78)


async def main() -> None:
    pantry_store.reset_pantry()
    preferences.reset_preferences()

    spaghetti = plan("Chicken Spaghetti")                 # demo pantry has sauce but no noodles
    chicken_rice = plan("Garlic Butter Chicken and Rice")
    greedy = plan("Garlic Butter Chicken and Rice", chicken_breast=5)  # all 5 lb for 2 people
    cheddar_rice = plan("Creamy Cheddar Rice")

    model = ScriptedModel(
        # Turn 1: recipe route, verifier catches a missing ingredient, planner revises
        call("transfer_to_recipe_planner"), *planner_turns(spaghetti),
        *verifier_turns(spaghetti),
        *planner_turns(chicken_rice),
        *verifier_turns(chicken_rice),
        # Turn 2: pantry route, approval guardrail, user says no
        call("transfer_to_pantry_keeper"),
        call("update_pantry", item="milk", change=2),
        say("No problem, I left the milk at 0.25 gallon."),
        # Turn 3: follow-up that only makes sense with conversation memory; user says yes
        call("transfer_to_pantry_keeper"),
        call("update_pantry", item="milk", change=2),
        say("Done. Milk went from 0.25 to 2.25 gallons."),
        # Turn 4: portion guardrail, planner over-uses the chicken, verifier rejects
        call("transfer_to_recipe_planner"), *planner_turns(greedy),
        *verifier_turns(greedy),
        *planner_turns(chicken_rice),
        *verifier_turns(chicken_rice),
        # Turn 5: user states a lasting preference; planner saves it
        call("transfer_to_recipe_planner"),
        call("save_preference", avoid=["dairy"], note="Avoids dairy."),
        call("get_recipes", servings=2),
        say(json.dumps({"recipe_name": "", "servings": 2, "ingredients": [], "steps": [],
                        "note": "Saved: you avoid dairy. Every dairy-free recipe in the book "
                        "needs something you're out of (spaghetti noodles, or egg noodles, "
                        "carrots, celery and broth)."})),
    )

    banner("SESSION 1   (scripted model, real agents, tools, files and checks)")
    app = PantryPal(model, approve=scripted_answers(False, True), hooks=TraceHooks())
    await turn(app, "What can I make for dinner tonight? Chicken spaghetti for 2 sounds good.")
    await turn(app, "I bought 2 gallons of milk")
    await turn(app, "Sorry, I did buy it. Go ahead and add that milk.")
    await turn(app, "Give me something hearty with chicken for 2")
    await turn(app, "By the way, I don't eat dairy. Please remember that.")
    print(f"\n  [memory] session history holds {len(app.history)} items; "
          f"user turns: {sum(1 for m in app.history if m.get('role') == 'user')}")
    print(f"  [memory] saved to {preferences.preferences_path().name}: "
          f"{preferences.load_preferences()}")

    banner("SESSION 2   (new PantryPal object: empty chat history, same files on disk)")
    model2 = ScriptedModel(
        call("transfer_to_recipe_planner"), *planner_turns(cheddar_rice),
        *verifier_turns(cheddar_rice),
        say(json.dumps({"recipe_name": "", "servings": 2, "ingredients": [], "steps": [],
                        "note": "You avoid dairy, and every dairy-free recipe needs something "
                                "you're out of. Want a grocery list for Chicken Spaghetti?"})),
    )
    app2 = PantryPal(model2, approve=scripted_answers(), hooks=TraceHooks())
    print(f"  [memory] chat history at start: {len(app2.history)} items")
    print(f"  [memory] preferences loaded from disk: {preferences.load_preferences()}")
    print(f"  [memory] milk on hand (persisted from session 1): "
          f"{pantry_store.read_pantry()['items']['milk']['quantity']} gallon")
    await turn(app2, "Something with rice?")


if __name__ == "__main__":
    asyncio.run(main())
