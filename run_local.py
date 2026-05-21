"""
Local CCR runner — goal-anchored, for hand-authored transcripts.

Usage:
    python3 run_local.py <transcript.txt>

Transcript format: one line per turn, `[N] Speaker: text`.

Pipeline: extract+classify (one LLM call per turn) -> curves -> bake.
Output dir: outputs/<transcript-basename>/
"""

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

from ccr.extract import extract_stances_batch
from ccr.curves import (
    compute_curves, decide_maneuver, evidence_by_side, write_csvs,
)
from ccr.predicate_form import to_predicate_forms
from bake_and_open_goal import bake as bake_goal

# The conversation goal — every utterance is classified for/against this.
DEMO_GOAL = "There is an object in front of you."

OUTPUT_ROOT = REPO_ROOT / "outputs"
LINE_RE = re.compile(r"^\s*\[(\d+)\]\s+(\w+):\s*(.*)$")


def _parse_transcript(path: Path):
    turns = []
    for raw in path.read_text().splitlines():
        m = LINE_RE.match(raw)
        if m:
            turns.append((m.group(2), m.group(3).strip()))
    return turns


def run(transcript, out_dir: Path, goal: str = DEMO_GOAL) -> dict:
    """Run the pipeline on `transcript` (list of (speaker, text)) and write
    all sidecars + the visualizer into out_dir. Returns the maneuver dict."""
    out_dir.mkdir(parents=True, exist_ok=True)
    speakers = sorted({s for s, _ in transcript})
    total_turns = len(transcript)

    # Stage 1: extract + classify, one LLM call per turn.
    items = [(spk, text, i) for i, (spk, text) in enumerate(transcript)]
    raw = extract_stances_batch(items, goal=goal)
    stances = [s for s in raw if s is not None]

    print(f"  turns:    {total_turns}")
    print(f"  stances:  {len(stances)}")
    for (spk, text, tid), st in zip(items, raw):
        preview = text if len(text) <= 64 else text[:61] + "..."
        if st is None:
            print(f"  [step {tid:2d} {spk:8s}] \"{preview}\"  ->  (no stance)")
        else:
            print(f"  [step {tid:2d} {spk:8s}] \"{preview}\"  ->  "
                  f"{st.stance.upper()}: {st.claim!r}")

    # Stage 2: curves + maneuver + evidence.
    curves = compute_curves(stances, speakers, total_turns)
    maneuver = decide_maneuver(curves, stances)
    evidence = evidence_by_side(stances, speakers)

    # Stage 3: predicate-logic forms — the goal, its negation, and each
    # evidence claim. One extra LLM call.
    pf = to_predicate_forms(goal, [s.claim for s in stances])
    predicates_table = {
        "goal_predicate": pf["goal_predicate"],
        "goal_negation": pf["goal_negation"],
        "pro": [
            {"step": s.turn_id, "claim": s.claim,
             "predicate": pf["claim_map"].get(s.claim, "")}
            for s in sorted(stances, key=lambda x: x.turn_id)
            if s.stance == "pro"
        ],
        "anti": [
            {"step": s.turn_id, "claim": s.claim,
             "predicate": pf["claim_map"].get(s.claim, "")}
            for s in sorted(stances, key=lambda x: x.turn_id)
            if s.stance == "anti"
        ],
    }

    # Sidecars.
    (out_dir / "goal.txt").write_text(goal)
    (out_dir / "goal_trajectories.json").write_text(json.dumps({
        f"{spk}/{pol}": [{"step": s.step, "value": s.value} for s in snaps]
        for (spk, pol), snaps in curves.items()
    }, indent=2))
    (out_dir / "maneuver.json").write_text(json.dumps(maneuver, indent=2))
    (out_dir / "evidence_by_side.json").write_text(json.dumps(evidence, indent=2))
    (out_dir / "predicates.json").write_text(json.dumps(predicates_table, indent=2))
    (out_dir / "stances.json").write_text(json.dumps([
        {"step": s.turn_id, "speaker": s.speaker, "stance": s.stance,
         "claim": s.claim, "raw_text": s.raw_text}
        for s in stances
    ], indent=2))
    write_csvs(curves, out_dir)

    print(f"\nMANEUVER: {maneuver['decision'].upper()}  ({maneuver['detail']})")
    return maneuver


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python3 run_local.py <transcript.txt>", file=sys.stderr)
        return 2
    transcript_path = Path(sys.argv[1]).resolve()
    transcript = _parse_transcript(transcript_path)
    if not transcript:
        print("ERROR: no turns parsed.", file=sys.stderr)
        return 1

    out_dir = OUTPUT_ROOT / transcript_path.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "transcript.txt").write_text(transcript_path.read_text())

    print(f"[{transcript_path.name}] {len(transcript)} turns -> {out_dir}")
    run(transcript, out_dir)

    goal_html = bake_goal(out_dir)
    print(f"Baked: {goal_html}")
    import subprocess
    try:
        subprocess.Popen(["xdg-open", str(goal_html)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        print(f"[open] could not open {goal_html}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
