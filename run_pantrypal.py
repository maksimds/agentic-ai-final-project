"""Chat with the full PantryPal system (Kitchen Coordinator + all agents).

    python run_pantrypal.py                         # interactive chat
    python run_pantrypal.py "what can I cook?"      # one question, then exit
    python run_pantrypal.py --reset                 # restore the demo pantry, clear preferences
    python run_pantrypal.py --steps                 # show agents, handoffs, tool calls and verdicts
"""

from __future__ import annotations

import asyncio
import sys

from pantrypal import pantry_store, preferences
from pantrypal.config import close_clients, get_model
from pantrypal.orchestrator import PantryPal, TurnResult
from pantrypal.steps import StepPrinter


def show(turn: TurnResult, steps: bool) -> None:
    if steps:
        print(f"\n  [route] {turn.route}")
        for n, attempt in enumerate(turn.attempts, 1):
            v = attempt.verdict
            status = "no recipe" if v is None else ("PASS" if v.passed else "FAIL")
            print(f"  [draft {n}] {attempt.plan.recipe_name or '-'}: {status}")
            for issue in (v.issues if v else []):
                print(f"      - {issue}")
    print(f"\nPantryPal: {turn.reply}")


async def main(args: list[str]) -> None:
    if "--reset" in args:
        pantry_store.reset_pantry()
        preferences.reset_preferences()
        print("Pantry and dietary preferences reset to demo data.")
    steps = "--steps" in args
    args = [a for a in args if a not in {"--reset", "--steps"}]

    app = PantryPal(get_model(), hooks=StepPrinter() if steps else None)
    try:
        await chat(app, args, steps)
    finally:
        await close_clients()


async def chat(app: PantryPal, args: list[str], steps: bool) -> None:
    if args:
        show(await app.handle(" ".join(args)), steps)
        return

    print("PantryPal ready. Type 'quit' to exit.")
    while True:
        try:
            message = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if message.lower() in {"quit", "exit"}:
            break
        if not message:
            continue
        try:
            show(await app.handle(message), steps)
        except Exception as err:  # show failures instead of inventing an answer
            print(f"\n[error] {type(err).__name__}: {err}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
