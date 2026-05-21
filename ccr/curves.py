"""
Stage 2 of the CCR pipeline: turn the per-turn Stances into curves.

Each conversation produces up to 4 lines — {Human, Humanoid} x {pro, anti}.
A speaker's pro line climbs +15 on every turn they assert a PRO stance;
the anti line climbs +15 on every ANTI turn. The cap is +15 per turn per
side. When a speaker flips sides, the abandoned side resets to 0
(credit-transfer) — and since the extractor emits at most one stance per
turn, every flip is a clean one.

Also derives the maneuver decision and the per-(speaker, side) evidence
list that the visualizer renders.
"""

from dataclasses import dataclass
from typing import Dict, List, Tuple

from ccr.extract import Stance, PRO, ANTI


EVIDENCE_BUMP = 15.0
DOM_MAX = 100.0

HUMAN_LABEL = "Human"
HUMANOID_LABEL = "Humanoid"


@dataclass
class GoalStep:
    step: int            # = turn id
    value: float         # 0..100


def compute_curves(
    stances: List[Stance],
    speakers: List[str],
    total_turns: int,
) -> Dict[Tuple[str, str], List[GoalStep]]:
    """Returns {(speaker, polarity): [GoalStep, ...]}. A (speaker, polarity)
    line is omitted entirely if it never leaves 0."""
    # turn -> {speaker: polarity}. The extractor yields <=1 stance per turn,
    # so a speaker has at most one polarity per turn.
    asserts: Dict[int, Dict[str, str]] = {}
    for st in stances:
        asserts.setdefault(st.turn_id, {})[st.speaker] = st.stance

    dom: Dict[Tuple[str, str], float] = {
        (spk, pol): 0.0 for spk in speakers for pol in (PRO, ANTI)
    }
    out: Dict[Tuple[str, str], List[GoalStep]] = {
        (spk, pol): [] for spk in speakers for pol in (PRO, ANTI)
    }

    for turn in range(total_turns):
        per_spk = asserts.get(turn, {})
        for spk in speakers:
            pol = per_spk.get(spk)
            if pol == PRO:
                if dom[(spk, ANTI)] > 0:        # clean flip — credit-transfer
                    dom[(spk, ANTI)] = 0.0
                dom[(spk, PRO)] = min(DOM_MAX, dom[(spk, PRO)] + EVIDENCE_BUMP)
            elif pol == ANTI:
                if dom[(spk, PRO)] > 0:
                    dom[(spk, PRO)] = 0.0
                dom[(spk, ANTI)] = min(DOM_MAX, dom[(spk, ANTI)] + EVIDENCE_BUMP)
        for spk in speakers:
            for pol in (PRO, ANTI):
                out[(spk, pol)].append(GoalStep(turn, dom[(spk, pol)]))

    return {k: v for k, v in out.items() if any(s.value > 0 for s in v)}


def decide_maneuver(
    curves: Dict[Tuple[str, str], List[GoalStep]],
    stances: List[Stance],
) -> dict:
    """Decide the outcome from the FINAL-STEP dominance values.

    At the last step of the conversation, take the HIGHEST support-goal
    dominance across the two speakers, and the HIGHEST oppose-goal
    dominance across the two speakers. Compare those two directly —
    dominances within a category are NOT added.

    Goal is 'There is an object in front of you': support-goal wins ->
    DIVERT; oppose-goal wins -> FORWARD."""
    # Per-speaker final-step values.
    per = {(HUMAN_LABEL, PRO): 0.0, (HUMAN_LABEL, ANTI): 0.0,
           (HUMANOID_LABEL, PRO): 0.0, (HUMANOID_LABEL, ANTI): 0.0}
    for (spk, pol), snaps in curves.items():
        if not snaps or (spk, pol) not in per:
            continue
        per[(spk, pol)] = float(snaps[-1].value)

    # Highest dominance in each category — a direct max, no addition.
    # Also record WHICH speaker holds that highest value.
    if per[(HUMAN_LABEL, PRO)] >= per[(HUMANOID_LABEL, PRO)]:
        pro_val, pro_who = per[(HUMAN_LABEL, PRO)], HUMAN_LABEL
    else:
        pro_val, pro_who = per[(HUMANOID_LABEL, PRO)], HUMANOID_LABEL
    if per[(HUMAN_LABEL, ANTI)] >= per[(HUMANOID_LABEL, ANTI)]:
        anti_val, anti_who = per[(HUMAN_LABEL, ANTI)], HUMAN_LABEL
    else:
        anti_val, anti_who = per[(HUMANOID_LABEL, ANTI)], HUMANOID_LABEL

    p, a = int(round(pro_val)), int(round(anti_val))

    def _fmt(label, val, who, force_who):
        # The winning side always names its speaker; the other side names
        # its speaker only when its dominance is above 0.
        tag = f" ({who.lower()})" if (force_who or val > 0) else ""
        return f"{label} = {int(round(val))}{tag}"

    if pro_val > anti_val:
        decision = "divert"
        winning_side = PRO
        detail = (f"{_fmt('support-goal', pro_val, pro_who, True)}  >  "
                  f"{_fmt('oppose-goal', anti_val, anti_who, False)}")
    elif anti_val > pro_val:
        decision = "forward"
        winning_side = ANTI
        detail = (f"{_fmt('oppose-goal', anti_val, anti_who, True)}  >  "
                  f"{_fmt('support-goal', pro_val, pro_who, False)}")
    else:
        decision = "undecided"
        winning_side = None
        detail = (f"{_fmt('support-goal', pro_val, pro_who, False)}  =  "
                  f"{_fmt('oppose-goal', anti_val, anti_who, False)}")

    # Winner belief: the latest stance on the winning side, from either speaker.
    winner_text = ""
    if winning_side:
        for st in sorted(stances, key=lambda s: s.turn_id, reverse=True):
            if st.stance == winning_side:
                winner_text = st.claim
                break

    return {
        "decision": decision,
        "pro_value": pro_val,
        "anti_value": anti_val,
        "detail": detail,
        "winner_text": winner_text,
    }


def evidence_by_side(stances: List[Stance], speakers: List[str]) -> dict:
    """{speaker: {"pro": [{step, text}], "anti": [...]}} sorted by step."""
    out = {sp: {"pro": [], "anti": []} for sp in speakers}
    seen = set()
    for st in stances:
        if st.speaker not in out or st.stance not in (PRO, ANTI):
            continue
        key = (st.speaker, st.stance, st.turn_id, st.claim.lower())
        if key in seen:
            continue
        seen.add(key)
        out[st.speaker][st.stance].append(
            {"step": int(st.turn_id), "text": st.claim}
        )
    for sp in out:
        for side in out[sp]:
            out[sp][side].sort(key=lambda e: e["step"])
    return out


def write_csvs(curves: Dict[Tuple[str, str], List[GoalStep]], out_dir) -> List:
    """One CSV per (speaker, polarity): goal_<speaker>_<polarity>.csv."""
    import csv
    from pathlib import Path
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for (spk, pol), snaps in curves.items():
        path = out_dir / f"goal_{spk}_{pol}.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Step", "Speaker", "Polarity", "Value"])
            for s in snaps:
                w.writerow([s.step, spk, pol, int(round(s.value))])
        written.append(path)
    return written
