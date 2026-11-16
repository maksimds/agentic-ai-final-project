import pytest


@pytest.fixture(autouse=True)
def temp_preferences(tmp_path, monkeypatch):
    """Keep every test away from the real data/preferences.json."""
    monkeypatch.setenv("PREFERENCES_FILE", str(tmp_path / "preferences.json"))
