"""Recipe Planner agent: suggests a recipe from the recipe book that the pantry
can cover, scaled to the requested servings. It never changes the pantry.

It returns a structured RecipePlan rather than free text, so the orchestrator
can hand the exact ingredient list to the Pantry Verifier.

Dietary preferences (get_preferences / save_preference) live in
data/preferences.json and persist between sessions until the user changes them.
"""

from __future__ import annotations

import json

from agents import Agent, function_tool
from agents.model_settings import ModelSettings
from pydantic import BaseModel, Field

from . import preferences, recipe_book
from .pantry_keeper import read_pantry


class Ingredient(BaseModel):
    item: str
    quantity: float
    unit: str


class RecipePlan(BaseModel):
    recipe_name: str = Field(description="Exact name from the recipe book, or empty if none fits.")
    servings: int
    ingredients: list[Ingredient]
    steps: list[str]
    note: str = Field(default="", description="Anything the user should know, or why no recipe fits.")


@function_tool
def get_recipes(servings: int = 2) -> str:
    """List every recipe in the recipe book, and which ones the pantry can cover
    right now at the given number of servings.

    Args:
        servings: How many servings the user wants.
    """
    return json.dumps({
        "recipes": [
            {"name": r["name"], "servings": r["servings"], "contains": r["contains"]}
            for r in recipe_book.list_recipes()
        ],
        "cookable_now": recipe_book.cookable_recipes(servings),
        "avoid": preferences.load_preferences()["avoid"],
        "staples_assumed": recipe_book.staples(),
    })


@function_tool
def get_preferences() -> str:
    """Return the user's saved dietary preferences: things to avoid and free-text notes.
    Call this before choosing a recipe."""
    tags = sorted({t for r in recipe_book.list_recipes() for t in r.get("contains", [])})
    return json.dumps({**preferences.load_preferences(), "known_tags": tags})


@function_tool
def save_preference(avoid: list[str] | None = None, stop_avoiding: list[str] | None = None,
                    note: str | None = None) -> str:
    """Save a dietary preference the user stated, so it is remembered in later sessions.

    Args:
        avoid: Things to avoid. Use a known tag from get_preferences when one fits
            (e.g. "meat" for vegetarian, "dairy", "egg", "wheat"), otherwise an ingredient name.
        stop_avoiding: Things the user no longer wants to avoid.
        note: Any other preference worth remembering, in a short sentence.
    """
    return json.dumps(preferences.update_preferences(avoid, stop_avoiding, note))


@function_tool
def scale_portions(recipe_name: str, servings: int) -> str:
    """Return the full recipe with every ingredient amount scaled to `servings`.

    Args:
        recipe_name: Exact recipe name from get_recipes.
        servings: How many servings the user wants.
    """
    try:
        return json.dumps(recipe_book.scale_recipe(recipe_name, servings))
    except ValueError as err:
        return json.dumps({"error": str(err)})


INSTRUCTIONS = """
You are the Recipe Planner for PantryPal: a practical home cook.

Your job:
- Suggest ONE recipe from the recipe book that the pantry can cover, scaled to the
  servings the user asked for (default 2 if they did not say).
- Always call get_preferences and get_recipes first, then scale_portions for the recipe
  you pick. Copy the
  scaled ingredients and steps exactly; never invent ingredients or amounts.
- If the user asks for a specific recipe, draft that one first, even if it is not under
  cookable_now; the Pantry Verifier will check it. Otherwise prefer recipes listed under
  cookable_now. Never pick a recipe whose "contains" tags include anything in the user's
  avoid list.
- When the user states a lasting preference ("I'm vegetarian", "no dairy for me"),
  call save_preference so it is remembered next time, then plan with it.
- If you are given verifier feedback, fix every issue it lists (pick a different recipe
  or fewer servings if needed).
- If no recipe fits, return an empty recipe_name, empty lists, and explain why in note.

You never change the pantry.
""".strip()


def build_recipe_planner(model) -> Agent:
    return Agent(
        name="Recipe Planner",
        handoff_description="Suggests a recipe that uses only what is in the pantry, scaled to servings.",
        instructions=INSTRUCTIONS,
        tools=[read_pantry, get_preferences, save_preference, get_recipes, scale_portions],
        output_type=RecipePlan,
        model=model,
        model_settings=ModelSettings(temperature=0.3),
    )
