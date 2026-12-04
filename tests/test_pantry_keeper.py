"""Tests that run without Azure: the pantry logic, plus the approval guardrail
exercised through the real Agents SDK runner with a scripted stand-in model."""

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

from pantrypal import pantry_store
from pantrypal.pantry_keeper import build_pantry_keeper
from pantrypal.runner import run_turn

set_tracing_disabled(True)


@pytest.fixture(autouse=True)
def temp_pantry(tmp_path, monkeypatch):
    monkeypatch.setenv("PANTRY_FILE", str(tmp_path / "pantry.json"))
    monkeypatch.setenv("PANTRY_TODAY", "2026-11-03")
    pantry_store.reset_pantry()


# ---------- pantry logic ----------

def test_read_pantry_reports_days_since_purchase():
    items = pantry_store.read_pantry()["items"]
    assert items["bread"]["days_since_purchase"] == 7


def test_add_existing_item():
    out = pantry_store.update_item("Onion", 2)
    assert out == {"item": "onion", "action": "added", "before": 3, "after": 5}


def test_new_item_needs_unit():
    with pytest.raises(ValueError, match="unit is required"):
        pantry_store.update_item("tortillas", 10)
    assert pantry_store.update_item("tortillas", 10, unit="count")["after"] == 10


def test_cannot_remove_more_than_on_hand():
    with pytest.raises(ValueError, match="cannot remove"):
        pantry_store.update_item("onion", -5)


def test_using_everything_removes_item():
    pantry_store.update_item("jelly", -18)
    assert "jelly" not in pantry_store.read_pantry()["items"]


def test_plural_unit_accepted():
    # seen in a live run: the model sent a plural unit ("gallons" vs "gallon")
    out = pantry_store.update_item("bread", 2, "slices")
    assert out["after"] == 18
    assert pantry_store.read_pantry()["items"]["bread"]["unit"] == "slice"


def test_unit_mismatch_rejected():
    with pytest.raises(ValueError, match="tracked in lb"):
        pantry_store.update_item("chicken breast", 16, unit="oz")


def test_check_restock_finds_low_and_old_items():
    needs = {e["item"] for e in pantry_store.check_restock()["needs_restock"]}
    # bread: 7 days old (lasts 7); butter: 1 stick (restock at 1)
    assert needs == {"bread", "butter"}


def test_grocery_list_adds_extras_without_duplicates():
    out = pantry_store.build_grocery_list(["Tortillas", "bread"])
    names = [e["item"] for e in out["grocery_list"]]
    assert names == ["bread", "butter", "tortillas"]


# ---------- approval guardrail through the SDK ----------

class ScriptedModel(Model):
    """Stands in for Azure: first asks to add 8 tortillas, then replies."""

    def __init__(self):
        self.calls = 0

    async def get_response(self, *args, **kwargs):
        self.calls += 1
        if self.calls == 1:
            out = [ResponseFunctionToolCall(
                type="function_call", call_id="call_1", name="update_pantry",
                arguments=json.dumps({"item": "tortillas", "change": 8, "unit": "count"}),
            )]
        else:
            out = [ResponseOutputMessage(
                id="msg_1", type="message", role="assistant", status="completed",
                content=[ResponseOutputText(type="output_text", text="Done.", annotations=[])],
            )]
        return ModelResponse(output=out, usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


def _tortillas():
    return pantry_store.read_pantry()["items"].get("tortillas", {}).get("quantity", 0)


def test_update_blocked_when_user_rejects():
    agent = build_pantry_keeper(ScriptedModel())
    asked = []
    reply, _ = asyncio.run(run_turn(agent, [], "I bought 8 tortillas",
                                    approve=lambda n, a: asked.append((n, a)) or False))
    assert asked == [("update_pantry", {"item": "tortillas", "change": 8, "unit": "count"})]
    assert _tortillas() == 0  # unchanged
    assert reply == "Done."


def test_update_applied_when_user_approves():
    agent = build_pantry_keeper(ScriptedModel())
    asyncio.run(run_turn(agent, [], "I bought 8 tortillas", approve=lambda n, a: True))
    assert _tortillas() == 8
