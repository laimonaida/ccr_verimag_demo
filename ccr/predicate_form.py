"""
Convert the goal and the evidence claims into first-order-logic
predicate form, for the goal-vs-negation table in the visualizer.

One LLM call per conversation: it returns the goal predicate, its
negation, and a predicate for each claim (in input order).
"""

import json
import re
import sys
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from llm import LLM_MODEL, chat_with_retry, get_llm


_PROMPT = """You convert plain English claims into a SIMPLE predicate-logic form.

The conversation GOAL is: "__GOAL__"

Every predicate you output must be EXACTLY one of these two shapes —
nothing more complex:

  ∃x (Thing(x) ∧ InFrontOf(x, you))      — something IS in front
  ¬∃x (Thing(x) ∧ InFrontOf(x, you))     — nothing of that kind is in front

STRICT RULES:
- Use ONLY one existential (∃x), ONE Thing predicate, and InFrontOf(x, you).
- `Thing` is a single noun in PascalCase: Object, Ball, Box, Chair, Desk,
  Suitcase, Dog, Cart, Backpack, etc. Use `Object` when the claim names
  nothing specific.
- IGNORE every other detail — size, colour, distance, height, count,
  and any other objects mentioned. They do NOT appear in the predicate.
- If a claim names several objects, pick the ONE main object in the path.
- Never use any predicate other than a single Thing(x) and InFrontOf(x, you).
- Never output PositionedAt, Distance, Height, At, Near, or compound
  conjunctions of multiple objects.

Tasks:
1. goal_predicate — the GOAL in this form.
2. goal_negation — the same predicate with a ¬ in front.
3. For EACH claim: a claim that an object is present → the ∃ form;
   a claim that the path is clear / nothing is there → the ¬∃ form.

Examples:
  "There is an object in front of you"
     -> ∃x (Object(x) ∧ InFrontOf(x, you))
  "the desk is in front of you, a swivel chair is at it, 3 metres away"
     -> ∃x (Desk(x) ∧ InFrontOf(x, you))
  "the chair is a standard office chair about three feet tall"
     -> ∃x (Chair(x) ∧ InFrontOf(x, you))
  "the path is clear" / "the floor is clear ahead"
     -> ¬∃x (Object(x) ∧ InFrontOf(x, you))
  "there is no ball in front of you"
     -> ¬∃x (Ball(x) ∧ InFrontOf(x, you))

Claims (answer in this exact order):
__CLAIMS__

Respond with ONE JSON object and nothing else:
{"goal_predicate": "...", "goal_negation": "...", "claims": ["...", "..."]}
The "claims" array must contain exactly one predicate per input claim,
in the same order.
"""


def to_predicate_forms(goal: str, claims: List[str]) -> Dict:
    """Returns {"goal_predicate", "goal_negation", "claim_map": {claim: predicate}}."""
    listed = ("\n".join(f"{i + 1}. {c}" for i, c in enumerate(claims))
              if claims else "(none)")
    prompt = _PROMPT.replace("__GOAL__", goal).replace("__CLAIMS__", listed)

    try:
        resp = chat_with_retry(
            get_llm(),
            model=LLM_MODEL,
            max_tokens=900,
            temperature=0.0,
            messages=[{"role": "user", "content": prompt}],
        )
        content = resp.choices[0].message.content or ""
    except Exception as e:
        print(f"  [predicate_form error: {e}]", file=sys.stderr)
        return {"goal_predicate": "", "goal_negation": "", "claim_map": {}}

    m = re.search(r"\{.*\}", content, re.DOTALL)
    data = {}
    if m:
        try:
            data = json.loads(m.group())
        except json.JSONDecodeError:
            data = {}

    preds = data.get("claims", []) or []
    claim_map = {}
    for c, p in zip(claims, preds):
        claim_map[c] = str(p).strip()

    return {
        "goal_predicate": str(data.get("goal_predicate", "")).strip(),
        "goal_negation": str(data.get("goal_negation", "")).strip(),
        "claim_map": claim_map,
    }
