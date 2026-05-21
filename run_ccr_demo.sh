#!/bin/bash
# CCR demo runner — fetch a Supabase session, run the pipeline, open the
# visualizer.
#
# The pipeline: one LLM call per turn classifies the utterance's stance
# (pro / anti / none) on the goal, a per-turn rollup builds the
# per-(speaker, polarity) curves, and one visualizer_goal.html is baked:
#   - up to 4 lines (Human/pro, Human/anti, Humanoid/pro, Humanoid/anti)
#     coloured green = supports goal / red = opposes goal,
#     solid = Humanoid / dashed = Human
#   - outcome line (object / no object) from the combined dominance
#   - per-(speaker, side) evidence below the chart
#   - the goal in predicate-logic form
#   - transcript on the right
# Output dir: outputs/<session_id>/

set -e

# Work from the repository root, wherever the repo is checked out.
cd "$(dirname "$(readlink -f "$0")")"

[ -d venv ] && source venv/bin/activate

echo "Running CCR demo pipeline..."
log=$(mktemp)
trap 'rm -f "$log"' EXIT

python3 run_supabase.py | tee "$log"

out_dir=$(grep '^CCR_OUTPUT_DIR=' "$log" | tail -1 | cut -d= -f2- | tr -d '\r\n')

if [ -z "$out_dir" ]; then
    echo
    echo "No output directory printed (pipeline aborted or no session selected)."
    exit 0
fi

goal_html="$out_dir/visualizer_goal.html"
if [ -f "$goal_html" ]; then
    echo
    echo "Opening visualizer..."
    xdg-open "$goal_html" >/dev/null 2>&1 &
    wait 2>/dev/null || true
else
    echo
    echo "WARNING: $goal_html not found — runner may have failed."
fi

echo
echo "Output dir: $out_dir"
