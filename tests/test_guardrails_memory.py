"""Portion and preference guardrails, and preference memory across sessions.
All deterministic; no Azure needed."""

from __future__ import annotations

import pytest

from pantrypal import pantry_store, preferences, recipe_book


@pytest.fixture(autouse=True)
def temp_pantry(tmp_path, monkeypatch):
    monkeypatch.setenv("PANTRY_FILE", str(tmp_path / "pantry.json"))
    monkeypatch.setenv("PANTRY_TODAY", "2026-11-03")
    pantry_store.reset_pantry()


def _ings(name, servings=2):
    return recipe_book.scale_recipe(name, servings)["ingredients"]


def test_correct_recipe_passes_every_check():
    out = recipe_book.check_recipe("Garlic Butter Chicken and Rice", 2,
                                   _ings("Garlic Butter Chicken and Rice"))
    assert out["all_ok"]


def test_missing_ingredient_is_caught():
    # proposal test case: pantry has spaghetti sauce but no noodles
    out = recipe_book.check_recipe("Chicken Spaghetti", 2, _ings("Chicken Spaghetti"))
    assert out["pantry_problems"] == ["spaghetti noodles: not in the pantry"]
    assert not out["all_ok"]


def test_unreasonable_portion_is_caught():
    # proposal test case: all 5 lb of chicken for 2 people is in stock but wrong
    ings = [{**i, "quantity": 5} if i["item"] == "chicken breast" else i
            for i in _ings("Garlic Butter Chicken and Rice")]
    out = recipe_book.check_recipe("Garlic Butter Chicken and Rice", 2, ings)
    assert out["pantry_problems"] == []  # 5 lb is on hand, so a pantry check alone passes it
    assert out["portion_problems"] == [
        "chicken breast: Garlic Butter Chicken and Rice for 2 uses 1 lb, plan says 5"]


def test_invented_and_dropped_ingredients_are_caught():
    ings = [i for i in _ings("Creamy Cheddar Rice") if i["item"] != "onion"]
    ings.append({"item": "garlic", "quantity": 0.1, "unit": "head"})
    problems = recipe_book.check_portions("Creamy Cheddar Rice", 2, ings)
    assert "garlic: not part of Creamy Cheddar Rice in the recipe book" in problems
    assert "onion: in the recipe book's Creamy Cheddar Rice but left out of the plan" in problems


def test_scaled_portions_pass():
    assert recipe_book.check_portions("Cheesy Scrambled Eggs", 1, _ings("Cheesy Scrambled Eggs", 1)) == []


def test_preferences_persist_across_sessions_and_block_recipes():
    assert preferences.load_preferences() == {"avoid": [], "notes": []}
    preferences.update_preferences(avoid=["Dairy"], note="Avoids dairy.")
    # a "new session" just reads the file again
    assert preferences.load_preferences() == {"avoid": ["dairy"], "notes": ["Avoids dairy."]}
    out = recipe_book.check_recipe("Creamy Cheddar Rice", 2, _ings("Creamy Cheddar Rice"))
    assert out["preference_problems"] == ["user avoids dairy, and Creamy Cheddar Rice contains it"]
    preferences.update_preferences(stop_avoiding=["dairy"])
    assert recipe_book.check_recipe("Creamy Cheddar Rice", 2, _ings("Creamy Cheddar Rice"))["all_ok"]
