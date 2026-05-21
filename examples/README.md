# Reference examples

Four complete reference runs. Each folder holds:

- `example_N.txt` — the conversation (transcript).
- `visualizer_goal.html` — the interactive visualization (open in a browser).
- `visualizer.png` — a snapshot of that visualization, shown below.
- `maneuver.json` — the expected outcome (decision + dominance detail).

These are the **target results**. If you change the pipeline code and
re-run it on these transcripts, your results should reproduce the same
outcome shown here — or be a justified improvement.

## Expected outcomes

| Example | Expected outcome | Detail |
|---|---|---|
| example_1 | **There is an object** | support-goal = 45 (human) > oppose-goal = 0 |
| example_2 | **There is an object** | support-goal = 60 (humanoid) > oppose-goal = 0 |
| example_3 | **There is no object** | oppose-goal = 75 (humanoid) > support-goal = 60 (human) |
| example_4 | **There is an object** | support-goal = 45 (human) > oppose-goal = 15 (humanoid) |

`support-goal` / `oppose-goal` are the highest final-step dominance on
each side; the speaker in parentheses is whose curve that was. The side
with the higher value decides the outcome.

## Reference graphs

### example_1 — There is an object
![example_1](example_1/visualizer.png)

### example_2 — There is an object
![example_2](example_2/visualizer.png)

### example_3 — There is no object
![example_3](example_3/visualizer.png)

### example_4 — There is an object
![example_4](example_4/visualizer.png)

## How to verify a change

```bash
# from the repository root, with the virtualenv active
python3 run_local.py examples/example_1/example_1.txt
```

This writes a fresh run to `outputs/example_1/`. Compare it with the
reference:

```bash
# the outcome decision should match
python3 -c "import json; print(json.load(open('outputs/example_1/maneuver.json'))['decision'])"
python3 -c "import json; print(json.load(open('examples/example_1/maneuver.json'))['decision'])"
```

Or open both `visualizer_goal.html` files side by side. The **decision**
(`divert` = object, `forward` = no object) must match. Exact dominance
numbers may differ slightly between runs — the pipeline calls an LLM —
but the decision and the overall curve shape should not change.
