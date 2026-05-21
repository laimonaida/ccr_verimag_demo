"""
Goal-anchored CCR runner — Supabase entry point.

Fetches a session, runs the pipeline (extract+classify -> curves), writes
sidecars, and bakes the goal-anchored visualizer.

Pipeline: one LLM call per turn extracts the speaker's direct stance on
DEMO_GOAL and labels it pro / anti. The per-turn +15 bump rollup turns
those into per-(speaker, polarity) curves.

Output dir: outputs/<session_id>/
    transcript.txt           the conversation
    goal.txt                 DEMO_GOAL
    stances.json             raw extracted stances (debug)
    goal_trajectories.json   per-(speaker, polarity) curves
    maneuver.json            outcome decision
    evidence_by_side.json    per-(speaker, side) claim list
    predicates.json          goal + evidence in predicate-logic form
    visualizer_goal.html     the rendered chart
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

from ccr.session_fetcher import fetch_session_messages, prompt_session_choice
from bake_and_open_goal import bake as bake_goal
from run_local import run, DEMO_GOAL


OUTPUT_ROOT = REPO_ROOT / "outputs"


def main() -> int:
    mode, session_id = prompt_session_choice()
    if not session_id:
        print("No session selected. Exiting.")
        return 1

    print(f"\nFetching messages for {session_id}...")
    transcript = fetch_session_messages(session_id)
    if not transcript:
        print(f"No messages found for session {session_id}. Exiting.")
        return 1
    print(f"  {len(transcript)} utterances\n")

    out_dir = OUTPUT_ROOT / session_id
    out_dir.mkdir(parents=True, exist_ok=True)

    transcript_path = out_dir / "transcript.txt"
    with transcript_path.open("w") as f:
        for i, (speaker, text) in enumerate(transcript):
            f.write(f"[{i}] {speaker}: {text}\n")
    print(f"Wrote transcript: {transcript_path}\n")

    print("Running pipeline...")
    run(transcript, out_dir, goal=DEMO_GOAL)

    goal_html = bake_goal(out_dir)
    print(f"Baked: {goal_html}")

    print(f"\nCCR_OUTPUT_DIR={out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
