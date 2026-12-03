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


QUESADILLAS = "Chicken Quesadillas"
PBJ = "Peanut Butter and Jelly Sandwich"


def _buy_tortillas():
    pantry_store.update_item("tortillas", 8, unit="count")


def _ings(name, servings=2):
    return recipe_book.scale_recipe(name, servings)["ingredients"]


def test_correct_recipe_passes_every_check():
    assert recipe_book.check_recipe(PBJ, 2, _ings(PBJ))["all_ok"]


def test_missing_ingredient_is_caught():
    # the demo pantry has everything for quesadillas except tortillas
    out = recipe_book.check_recipe(QUESADILLAS, 2, _ings(QUESADILLAS))
    assert out["pantry_problems"] == ["tortillas: not in the pantry"]
    assert not out["all_ok"]


def test_unreasonable_portion_is_caught():
    # proposal test case: all 5 lb of chicken for 2 people is in stock but wrong
    _buy_tortillas()
    ings = [{**i, "quantity": 5} if i["item"] == "chicken breast" else i
            for i in _ings(QUESADILLAS)]
    out = recipe_book.check_recipe(QUESADILLAS, 2, ings)
    assert out["pantry_problems"] == []  # 5 lb is on hand, so a pantry check alone passes it
    assert out["portion_problems"] == [
        "chicken breast: Chicken Quesadillas for 2 uses 0.5 lb, plan says 5"]


def test_invented_and_dropped_ingredients_are_caught():
    ings = [i for i in _ings(QUESADILLAS) if i["item"] != "onion"]
    ings.append({"item": "jelly", "quantity": 1, "unit": "oz"})
    problems = recipe_book.check_portions(QUESADILLAS, 2, ings)
    assert "jelly: not part of Chicken Quesadillas in the recipe book" in problems
    assert "onion: in the recipe book's Chicken Quesadillas but left out of the plan" in problems


def test_staples_are_skipped():
    ings = _ings(PBJ) + [{"item": "cooking oil", "quantity": 1, "unit": "tbsp"}]
    assert recipe_book.check_recipe(PBJ, 2, ings)["all_ok"]


def test_scaled_portions_pass():
    assert recipe_book.check_portions(PBJ, 1, _ings(PBJ, 1)) == []


def test_preferences_persist_across_sessions_and_block_recipes():
    _buy_tortillas()
    assert preferences.load_preferences() == {"avoid": [], "notes": []}
    preferences.update_preferences(avoid=["Dairy"], note="Avoids dairy.")
    # a "new session" just reads the file again
    assert preferences.load_preferences() == {"avoid": ["dairy"], "notes": ["Avoids dairy."]}
    out = recipe_book.check_recipe(QUESADILLAS, 2, _ings(QUESADILLAS))
    assert out["preference_problems"] == ["user avoids dairy, and Chicken Quesadillas contains it"]
    preferences.update_preferences(stop_avoiding=["dairy"])
    assert recipe_book.check_recipe(QUESADILLAS, 2, _ings(QUESADILLAS))["all_ok"]


@pytest.mark.parametrize("word", ["nuts", "peanuts", "Peanut"])
def test_peanut_allergy_rejects_pbj(word):
    preferences.update_preferences(avoid=[word])
    problems = recipe_book.check_preferences("Peanut Butter and Jelly Sandwich", [])
    assert len(problems) == 1
    assert recipe_book.check_preferences("Chicken Quesadillas", []) == []
