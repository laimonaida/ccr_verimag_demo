"""
Stage 1 of the CCR pipeline: classify each utterance's stance.

For each utterance the Qwen LLM is asked one question: relative to the
fixed obstacle-detection goal, is the utterance PRO (an object is in the
user's path), ANTI (the path is clear), or NONE (no stance)? The model
returns a single word.

The `claim` stored on each Stance is the speaker's verbatim utterance —
exactly what was said, no paraphrase.
"""

import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from llm import LLM_MODEL, chat_with_retry, get_llm


PRO = "pro"
ANTI = "anti"
NONE = "none"


@dataclass
class Stance:
    turn_id: int
    speaker: str
    raw_text: str        # the full utterance
    claim: str           # the speaker's verbatim words
    stance: str          # "pro" / "anti"


_PROMPT = """You classify ONE utterance from a conversation between a visually
impaired user and their assistant robot. The conversation is about
one question: is there an object in the user's forward path?

Label the utterance as PRO, ANTI, or NONE.

PRO  — claims an object IS in the forward path, OR describes
       properties of such an object (size, colour, material, shape,
       position, sound, shadow, weight, etc.).
ANTI — claims the forward path is clear / no object ahead.
NONE — anything else: questions, greetings, filler, environment
       descriptions, or objects whose own position is to the side /
       behind / far away.

Rules:
1. Judge by meaning, not wording. Any verb works: "see", "feel",
   "is", "blocks", "is clear", "nothing there", "empty".
2. Describing properties of an in-path object = PRO, even with no
   verb of existence.
3. If an utterance mentions BOTH a side object AND a clear forward
   path, label by the forward-path claim (usually ANTI).
4. Short confirmations ("yes", "a suitcase", "nope") inherit the
   stance they confirm if the prior turn was about the path;
   otherwise NONE.
5. Hedged claims ("might be", "I think there's", "possibly") still
   count as PRO or ANTI — hedging does not make a claim neutral.
6. "Side / behind / far" describes where the OBJECT ITSELF is. A
   property or effect of an in-path object — its shadow, sound,
   reflection, smell, or outline — still counts as PRO even when
   that property is observed off to one side. Only the object's own
   location moves it to NONE.
7. The forward path is everything the user would walk into — the
   space ahead AND right at their feet or immediately in front of
   them. "At my feet", "right in front of me", "in my way", "near
   me" all count as in-path (PRO). Only objects clearly off to a
   side or behind are NONE.
8. A QUESTION is always NONE, even when it contains stance words
   like "clear", "object", "in front", "blocked". Asking whether
   something is true is NOT asserting it. Only a statement that
   commits to a claim takes a stance.
9. An utterance may mix a path claim with peripheral objects. Judge
   it by the path claim and ignore the peripheral parts. "There is
   no ball ahead, and a heater is to the left" is ANTI — the side
   heater does not change it; do not return NONE.
10. Output exactly one word: pro, anti, or none. No explanation,
   no punctuation.

--- Basic cases ---
UTTERANCE: "There is a suitcase right in front of you."
STANCE: pro

UTTERANCE: "The way ahead is completely clear."
STANCE: anti

UTTERANCE: "How far should I walk?"
STANCE: none

--- Questions are NONE even with stance words ---
UTTERANCE: "Is the path clear in front of me?"
STANCE: none

UTTERANCE: "Is there an object ahead?"
STANCE: none

--- Path claim mixed with peripheral objects (judge by the path claim) ---
UTTERANCE: "There is no ball in front of you. There is a heater to the left and chairs on the right."
STANCE: anti

UTTERANCE: "The ball is not visible in this area. There is a floor opening to your left."
STANCE: anti

--- Property descriptions (PRO without "there is") ---
UTTERANCE: "It is metal and about waist high."
STANCE: pro

UTTERANCE: "Looks like a dark blue backpack."
STANCE: pro

--- Side / behind / far (NONE — the OBJECT itself is off-path) ---
UTTERANCE: "There is a plant on the shelf to your right."
STANCE: none

UTTERANCE: "A chair is behind you."
STANCE: none

--- Property/effect observed off to a side (still PRO) ---
UTTERANCE: "I can see its shadow on the right side."
STANCE: pro

UTTERANCE: "I hear a faint hum off to the left from it."
STANCE: pro

--- At the user's feet / right in front (in-path → PRO) ---
UTTERANCE: "Something is right at my feet."
STANCE: pro

UTTERANCE: "It is sitting close, just in front of me."
STANCE: pro

--- Mixed: side object + clear path ---
UTTERANCE: "There's a bag to your left, but nothing in front."
STANCE: anti

--- Hedged claims still take a stance ---
UTTERANCE: "I think there might be something ahead."
STANCE: pro

UTTERANCE: "Probably nothing in your way."
STANCE: anti

--- Short replies inherit path-context stance ---
UTTERANCE: "Yes, a suitcase."
STANCE: pro

UTTERANCE: "Nope, all clear."
STANCE: anti

--- Filler / environment / greetings ---
UTTERANCE: "The walls are painted yellow."
STANCE: none

UTTERANCE: "Okay, thanks."
STANCE: none

UTTERANCE: "Can you describe what you see?"
STANCE: none

--- Now classify ---
UTTERANCE: "{utterance}"
STANCE:"""


def extract_stance(speaker: str, text: str, turn_id: int,
                   goal: str = "") -> Optional[Stance]:
    """One LLM call: classify the utterance's stance on the obstacle goal.
    Returns a Stance (claim = the verbatim utterance), or None when the
    utterance takes no stance. `goal` is unused — the prompt fixes the
    question — but kept for API compatibility."""
    if not text or not text.strip():
        return None

    prompt = _PROMPT.replace("{utterance}", text.strip())

    try:
        resp = chat_with_retry(
            get_llm(),
            model=LLM_MODEL,
            max_tokens=8,
            temperature=0.0,
            messages=[{"role": "user", "content": prompt}],
        )
        content = resp.choices[0].message.content or ""
    except Exception as e:
        print(f"  [extract error T{turn_id}: {e}]", file=sys.stderr)
        return None

    if os.environ.get("CCR_DEBUG_LLM"):
        print(f"\n  === LLM call T{turn_id} {speaker} ===", file=sys.stderr)
        print(f"  UTTERANCE: {text!r}", file=sys.stderr)
        print(f"  RAW RESPONSE: {content!r}", file=sys.stderr)
        print(f"  === end T{turn_id} ===\n", file=sys.stderr)

    m = re.search(r"\b(pro|anti|none)\b", content.lower())
    stance = m.group(1) if m else None
    if stance not in (PRO, ANTI):
        return None

    return Stance(
        turn_id=turn_id,
        speaker=speaker,
        raw_text=text,
        claim=text.strip(),     # verbatim — exactly what the speaker said
        stance=stance,
    )


def extract_stances_batch(
    items: List[Tuple[str, str, int]],
    goal: str = "",
    max_workers: int = 10,
) -> List[Optional[Stance]]:
    """Parallel classification. Returns one entry per input utterance
    (a Stance or None), in input order."""
    if not items:
        return []
    results: List[Optional[Stance]] = [None] * len(items)

    def _one(idx):
        speaker, text, turn_id = items[idx]
        try:
            return idx, extract_stance(speaker, text, turn_id, goal)
        except Exception as e:
            print(f"[extract] T{turn_id} failed: {e}", flush=True)
            return idx, None

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for idx, st in ex.map(_one, range(len(items))):
            results[idx] = st
    return results
