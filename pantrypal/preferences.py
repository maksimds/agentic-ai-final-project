"""Dietary preferences for the Recipe Planner. Plain Python, no LLM involved.

Stored in a JSON file so they persist between sessions until the user changes
them (proposal, section 5). Override the location with PREFERENCES_FILE.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PREFERENCES_FILE = REPO_ROOT / "data" / "preferences.json"
EMPTY = {"avoid": [], "notes": []}


def preferences_path() -> Path:
    return Path(os.getenv("PREFERENCES_FILE", DEFAULT_PREFERENCES_FILE))


def load_preferences() -> dict:
    path = preferences_path()
    if not path.exists():
        return {"avoid": [], "notes": []}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {"avoid": list(data.get("avoid", [])), "notes": list(data.get("notes", []))}


def save_preferences(prefs: dict) -> None:
    path = preferences_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(prefs, f, indent=2, sort_keys=True)


def update_preferences(avoid: list[str] | None = None, stop_avoiding: list[str] | None = None,
                       note: str | None = None) -> dict:
    """Add or remove things to avoid, or add a free-text note. Returns the new preferences."""
    prefs = load_preferences()
    for item in avoid or []:
        key = item.strip().lower()
        if key and key not in prefs["avoid"]:
            prefs["avoid"].append(key)
    drop = {s.strip().lower() for s in stop_avoiding or []}
    prefs["avoid"] = [a for a in prefs["avoid"] if a not in drop]
    if note and note.strip():
        prefs["notes"].append(note.strip())
    save_preferences(prefs)
    return prefs


def reset_preferences() -> None:
    save_preferences({"avoid": [], "notes": []})
