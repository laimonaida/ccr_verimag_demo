# CCR — Computable Collective Reasoning (VERIMAG demo)

A pipeline that reads a conversation between a **Human** and a **Humanoid
robot** and decides one question: **is there an object in front of the
robot?** It produces a single chart showing how each speaker's stance
builds up over the conversation, and an outcome — *object in front* or
*path clear* — that a robot would act on (divert vs. move forward).

The demo's point: the humanoid can be given different **personalities**
(assertive / doubtful). The same scene and the same human pushback then
produce different conversations and different outcomes — including the
humanoid being talked into believing an object is there when it is not.

---

## How it works

The pipeline has three stages and uses a **single LLM** (Qwen 2.5 72B,
via [OpenRouter](https://openrouter.ai)).

```
transcript ([N] Speaker: text)
      │
      ▼
[1] extract   ── one LLM call per turn classifies the utterance's stance
   ccr/extract.py    on the goal:  pro / anti / none
      │
      ▼
[2] curves    ── per-turn rollup: a speaker's pro (or anti) line climbs
   ccr/curves.py     +15 each turn they hold that side; flipping sides
                     resets the abandoned side to 0. The final-step
                     dominances decide the outcome.
      │
      ▼
[3] bake      ── render one self-contained visualizer_goal.html
   bake_and_open_goal.py
```

`pro` = the utterance supports the goal ("there is an object…").
`anti` = it opposes the goal ("the path is clear…").
`none` = no stance (questions, greetings, filler).

A separate one-shot LLM call (`ccr/predicate_form.py`) restates the goal
and the evidence in first-order-logic form for the table at the bottom of
the chart.

---

## Repository layout

```
README.md                 this file
requirements.txt           Python dependencies (just two)
.env.example               template for your API key
run_ccr_demo.sh            live demo: fetch a Supabase session + visualize
run_supabase.py            Supabase entry point (called by the .sh)
run_local.py               run the pipeline on a local transcript file
llm.py                     OpenRouter (Qwen) chat client
bake_and_open_goal.py      builds the visualizer_goal.html
ccr/
  extract.py               stage 1 — stance classification
  curves.py                stage 2 — dominance curves + outcome
  predicate_form.py         goal + evidence in predicate-logic form
  session_fetcher.py        reads conversations from the Supabase backend
transcripts/               example conversations (assertive/doubtful/…)
examples/                  four reference runs — see examples/README.md
docs/
  personalities.md         the humanoid personality prompts
  humanoid_personalities_spec.md   spec handed to the app developers
outputs/                   created on each run (git-ignored)
```

---

## Setup

Requires Python 3.9+.

```bash
git clone https://github.com/laimonaida/ccr_verimag_demo.git
cd ccr_verimag_demo

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# then edit .env and put in your OpenRouter API key
```

You need an OpenRouter API key — create one at
<https://openrouter.ai/keys>. It is the only credential required for the
local runner.

---

## Usage

### Run on a local transcript

```bash
python3 run_local.py transcripts/doubtful_01.txt
```

This classifies every turn, builds the curves, and writes everything to
`outputs/<transcript-name>/`, then opens `visualizer_goal.html` in your
browser.

A transcript is a plain text file, one turn per line:

```
[0] Human: is the way clear
[1] Humanoid: The way ahead looks clear.
[2] Human: i think there is a dog lying there
...
```

### Run the live demo

```bash
./run_ccr_demo.sh
```

This fetches a conversation from the Blind Companion Supabase backend,
runs the same pipeline, and opens the visualizer. At the prompt choose:
`1` latest session · `2` pick from a list · `3` wait for a new one.

---

## Reading the visualizer

Each `visualizer_goal.html` is one self-contained page:

- **Goal banner** — the question being decided.
- **Chart** — up to four curves. Colour = side: **green** supports the
  goal, **red** opposes it. Line style = speaker: **solid** Humanoid,
  **dashed** Human. Y-axis is *dominance* (0–100), X-axis is the
  conversation step.
- **Outcome** — *There is an object in front of you* or *There is no
  object in front of you*, decided by the higher final-step dominance.
- **Evidence by speaker and side** — every classified utterance.
- **Goal in predicate form** — the goal and its negation as first-order
  logic, with the supporting evidence under each.
- **Transcript** — the full conversation on the right.

> The chart needs an internet connection — it loads the Chart.js library
> from a CDN.

---

## Examples & verification

`examples/` holds **four reference runs** — each a conversation plus the
output the pipeline is expected to produce. See
[`examples/README.md`](examples/README.md) for the table of expected
outcomes and the step-by-step way to verify a code change against them.

In short: if you modify the code, re-run it on the example transcripts
and the outcome (object / no object) should match the reference. The
references are the target results.

---

## Personalities

The humanoid's behaviour is shaped by a personality prompt given to its
own LLM (in the Blind Companion app, not in this repo's pipeline). The
prompt blocks are in [`docs/personalities.md`](docs/personalities.md);
the specification handed to the app developers is in
[`docs/humanoid_personalities_spec.md`](docs/humanoid_personalities_spec.md).

- **Assertive** — holds its position; verbal pushback does not move it.
- **Doubtful** — can be talked round; it changes its mind after pushback.

---

## A note on reproducibility

Stage 1 calls an LLM. The call uses temperature 0, but OpenRouter may
route requests to different provider backends, so extractions can vary
slightly between runs. The **outcome** (object / no object) and the
overall shape of the curves are stable; exact per-step numbers may
differ by a small amount. The reference examples capture the expected
outcome, not a byte-exact output.
