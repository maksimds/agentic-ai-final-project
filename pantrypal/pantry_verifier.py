"""Pantry Verifier agent: the evaluator in the
evaluator-optimizer loop. Checks a RecipePlan against the pantry and the
user's request and returns a pass/fail verdict with concrete issues.
"""

from __future__ import annotations

import json

from agents import Agent, function_tool
from agents.model_settings import ModelSettings
from pydantic import BaseModel, Field

from . import recipe_book
from .pantry_keeper import read_pantry
from .recipe_planner import Ingredient


class Verdict(BaseModel):
    passed: bool
    issues: list[str] = Field(default_factory=list,
                              description="Each problem, specific enough for the planner to fix.")


@function_tool
def check_recipe(recipe_name: str, servings: int, ingredients: list[Ingredient]) -> str:
    """Run every code check on a proposed recipe and return the problems found:
    - pantry_problems: missing items, wrong units, not enough on hand;
    - portion_problems: amounts that do not match the recipe book scaled to servings;
    - preference_problems: the recipe contains something the user avoids.
    Water, salt, pepper and cooking oil are assumed staples and are skipped.

    Args:
        recipe_name: The recipe's name, exactly as the planner gave it.
        servings: The recipe's servings, exactly as the planner gave it.
        ingredients: The recipe's ingredient list, exactly as the planner gave it.
    """
    return json.dumps(recipe_book.check_recipe(
        recipe_name, servings, [i.model_dump() for i in ingredients]))


INSTRUCTIONS = """
You are the Pantry Verifier for PantryPal: a careful evaluator. You receive the user's
request and a proposed recipe.

Always call check_recipe with the recipe's name, servings and ingredients. Then fail the recipe if:
- check_recipe reports any problem (pantry, portion or preference); copy each one into issues;
- the servings do not match what the user asked for (default 2 if they did not say);
- the recipe ignores something the user wants to avoid;
- the recipe has no name, no ingredients, or no steps.

If an earlier draft of the requested dish was rejected for missing ingredients or the
user's preferences, never fail a substitute just for being a different dish, and do not
require it to explain the swap (the app tells the user). Apply all the other rules.

Otherwise pass it. List each issue in a way the planner can act on.
You never change the pantry and never rewrite the recipe yourself.
""".strip()


def build_pantry_verifier(model) -> Agent:
    return Agent(
        name="Pantry Verifier",
        instructions=INSTRUCTIONS,
        tools=[read_pantry, check_recipe],
        output_type=Verdict,
        model=model,
        model_settings=ModelSettings(temperature=0),
    )
