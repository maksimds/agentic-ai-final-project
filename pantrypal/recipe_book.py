"""Recipe book and deterministic recipe checks. Plain Python, no LLM involved.

The recipes in data/recipes.json are listed in notes/notes.md, which
are the only recipes the Recipe Planner may use. The checks here back the
Recipe Planner's scale_portions tool and the Pantry Verifier's
check_recipe tool, so "is this in the pantry?" is answered by code,
not by the model's memory.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import pantry_store, preferences

PORTION_TOLERANCE = 0.10  # a planned amount may differ from the recipe book by at most 10%

RECIPES_FILE = Path(__file__).resolve().parent.parent / "data" / "recipes.json"


def _book() -> dict:
    return json.loads(RECIPES_FILE.read_text(encoding="utf-8"))


def staples() -> list[str]:
    """Ingredients assumed on hand and not tracked in the pantry (see data/recipes.json)."""
    return _book()["staples"]


def list_recipes() -> list[dict]:
    return _book()["recipes"]


def get_recipe(name: str) -> dict:
    key = name.strip().lower()
    for recipe in list_recipes():
        if recipe["name"].lower() == key:
            return recipe
    raise ValueError(f"No recipe named '{name}'. Known recipes: "
                     + ", ".join(r["name"] for r in list_recipes()))


def scale_recipe(name: str, servings: int) -> dict:
    """Multiply every amount by (servings wanted / servings shown), as the notes say."""
    if servings < 1:
        raise ValueError("Servings must be at least 1.")
    recipe = get_recipe(name)
    factor = servings / recipe["servings"]
    ingredients = [
        {**ing, "quantity": round(ing["quantity"] * factor, 3)} for ing in recipe["ingredients"]
    ]
    return {**recipe, "servings": servings, "ingredients": ingredients}


def check_against_pantry(ingredients: list[dict]) -> dict:
    """Compare a list of {item, quantity, unit} with the pantry.

    Returns every problem found: items missing from the pantry, items in the
    wrong unit, and items there is not enough of. Staples are skipped.
    """
    on_hand = pantry_store.read_pantry()["items"]
    skip = {s.lower() for s in staples()}
    problems = []
    for ing in ingredients:
        item = ing["item"].strip().lower()
        if item in skip:
            continue
        have = on_hand.get(item)
        if have is None:
            problems.append(f"{item}: not in the pantry")
        elif ing.get("unit") and ing["unit"] != have["unit"]:
            problems.append(f"{item}: recipe uses {ing['unit']}, pantry tracks {have['unit']}")
        elif ing["quantity"] > have["quantity"]:
            problems.append(
                f"{item}: needs {ing['quantity']} {have['unit']}, only {have['quantity']} on hand"
            )
    return {"all_available": not problems, "problems": problems}


def cookable_recipes(servings: int) -> list[str]:
    """Names of recipes that can be made right now at the given servings."""
    return [
        r["name"] for r in list_recipes()
        if check_against_pantry(scale_recipe(r["name"], servings)["ingredients"])["all_available"]
    ]


def check_portions(recipe_name: str, servings: int, ingredients: list[dict]) -> list[str]:
    """Compare the planned amounts with the recipe book scaled to `servings`.

    Catches the proposal's "unreasonable portions" failure, e.g. 5 lb of chicken
    for two people, and ingredients the recipe book does not list."""
    try:
        expected = {i["item"].lower(): i for i in scale_recipe(recipe_name, servings)["ingredients"]}
    except ValueError as err:
        return [str(err)]
    skip = {s.lower() for s in staples()}
    problems = []
    planned = set()
    for ing in ingredients:
        item = ing["item"].strip().lower()
        planned.add(item)
        if item in skip:
            continue
        want = expected.get(item)
        if want is None:
            problems.append(f"{item}: not part of {recipe_name} in the recipe book")
        elif abs(ing["quantity"] - want["quantity"]) > PORTION_TOLERANCE * want["quantity"]:
            problems.append(f"{item}: {recipe_name} for {servings} uses {want['quantity']:g} "
                            f"{want['unit']}, plan says {ing['quantity']:g}")
    for item in expected:
        if item not in planned:
            problems.append(f"{item}: in the recipe book's {recipe_name} but left out of the plan")
    return problems


# Other words a user (or the model) may save for a "contains" tag.
TAG_ALIASES = {"nut": "nuts", "peanut": "nuts", "peanuts": "nuts"}


def check_preferences(recipe_name: str, ingredients: list[dict]) -> list[str]:
    """Flag a recipe that contains something the user saved as 'avoid'."""
    avoid = preferences.load_preferences()["avoid"]
    if not avoid:
        return []
    try:
        tags = set(get_recipe(recipe_name).get("contains", []))
    except ValueError:
        tags = set()
    items = {i["item"].strip().lower() for i in ingredients}
    return [f"user avoids {a}, and {recipe_name} contains it" for a in avoid
            if TAG_ALIASES.get(a, a) in tags or a in items]


def check_recipe(recipe_name: str, servings: int, ingredients: list[dict]) -> dict:
    """Every deterministic check the Pantry Verifier runs, in one call."""
    result = {
        "pantry_problems": check_against_pantry(ingredients)["problems"],
        "portion_problems": check_portions(recipe_name, servings, ingredients),
        "preference_problems": check_preferences(recipe_name, ingredients),
    }
    result["all_ok"] = not any(result.values())
    return result
