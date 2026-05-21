"""
Goal-anchored visualizer: ONE chart per conversation.

Reads sidecars produced by the predicate runner:
  - transcript.txt
  - predicates.json          (per-predicate metadata; used for evidence list + classification)
  - goal_trajectories.json   ({"Human/pro": [...], "Human/anti": [...], ...})
  - evidence.json            (per-speaker evidence sentences for and against the goal)
  - maneuver.json            (final decision + dominance values)

Produces a single HTML: visualizer_goal.html

Chart: up to 4 lines.
  - Human-pro    blue solid
  - Human-anti   blue dashed
  - Humanoid-pro yellow solid
  - Humanoid-anti yellow dashed

Below the chart: outcome banner + per-speaker evidence sentences
(supporting goal / opposing goal). Transcript fixed on the right.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).parent))


HUMAN_LABEL = "Human"
HUMANOID_LABEL = "Humanoid"

PRO_COLOR = "#33D17A"        # green — supports goal
ANTI_COLOR = "#FF6B6B"       # red  — opposes goal


# --- side-panel styles + transcript renderer (was ccr/visualizer.py) ---

_PANEL_STYLES = """
<style>
#main { margin-right: 400px; }
.transcript-panel {
  position: fixed; right: 16px; top: 78px; bottom: 24px; width: 372px;
  border: 1px solid rgba(255,255,255,0.08); border-radius: 10px;
  background: rgba(255,255,255,0.02);
  padding: 16px 18px; overflow-y: auto;
  font-size: 17px; line-height: 1.5; color: #ddd;
  z-index: 10;
}
.transcript-panel h2 { font-size: 16px; font-weight: 700; margin: 0 0 14px;
  color: #fff; text-transform: uppercase; letter-spacing: .4px; }
.transcript-panel .ts-turn { margin-bottom: 14px; }
.transcript-panel .ts-meta { color: #aaa; font-size: 15px; margin-bottom: 4px; }
.transcript-panel .ts-meta .ts-tnum { color: #FFD100; font-weight: 700; margin-right: 6px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 15px; }
.transcript-panel .ts-meta .ts-spk-humanoid { color: #00C8FF; font-weight: 600; }
.transcript-panel .ts-meta .ts-spk-human { color: #FFD100; font-weight: 600; }
.transcript-panel .ts-text { color: #eee; }
</style>
"""

_LINE_RE = re.compile(r"^\s*\[(\d+)\]\s+(\w+):\s*(.*)$")


def _build_transcript_panel(transcript_text: str) -> str:
    """Render the fixed right-side transcript panel. Empty string if no text."""
    if not transcript_text:
        return ""
    turns = []
    for line in transcript_text.splitlines():
        m = _LINE_RE.match(line)
        if m:
            turns.append((int(m.group(1)), m.group(2), m.group(3).strip()))
    if not turns:
        return ""
    rows = []
    for turn, speaker, text in turns:
        spk_class = ("ts-spk-humanoid" if speaker.lower() == "humanoid"
                     else "ts-spk-human")
        rows.append(
            f'<div class="ts-turn">'
            f'<div class="ts-meta">'
            f'<span class="ts-tnum">Step {turn}</span>'
            f'<span class="{spk_class}">{html.escape(speaker)}</span>'
            f'</div>'
            f'<div class="ts-text">{html.escape(text)}</div>'
            f'</div>'
        )
    return (
        '<aside class="transcript-panel">'
        '<h2>Conversation</h2>'
        + "".join(rows) +
        '</aside>'
    )


_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>__TITLE__</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
  <style>
    *, *::before, *::after { margin: 0; padding: 0; box-sizing: border-box; }
    body { background: #141414; color: #f0f0f0;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif;
      font-size: 17px; min-height: 100vh;
      /* Projector scaling — bumps the whole page (text, chart, panels)
         uniformly. zoom reflows, so there is no horizontal scrollbar. */
      zoom: 1.35; }
    header { display: flex; align-items: center; gap: 12px;
      padding: 16px 28px; border-bottom: 1px solid rgba(255,255,255,.08);
      background: #1e1e1e; }
    header h1 { font-size: 23px; font-weight: 700; letter-spacing: -.4px; }
    header h1 em { color: #FFD100; font-style: normal; }
    .goal-tag { margin-left: auto; font-size: 17px; color: #aaa; }
    .goal-tag b { color: #fff; font-weight: 600; }

    #main { margin: 22px 28px; margin-right: 400px; }

    .goal-banner { margin-bottom: 14px; padding: 15px 22px;
      border: 1px solid rgba(255,209,0,0.30); border-radius: 10px;
      background: rgba(255,209,0,0.06); font-size: 20px; color: #eee; }
    .goal-banner .gb-label { font-weight: 800; text-transform: uppercase;
      letter-spacing: .5px; font-size: 16px; color: #FFD100; margin-right: 8px; }

    .chart-wrap { position: relative; height: 480px;
      background: #1c1c1c; border: 1px solid rgba(255,255,255,0.08);
      border-radius: 10px; padding: 16px; }

    .outcome-panel {
      margin-top: 20px; padding: 18px 24px;
      border-radius: 10px; font-size: 20px; line-height: 1.5;
      display: flex; flex-direction: column; gap: 10px;
    }
    .outcome-panel.divert  { background: rgba(255,80,80,0.10); border: 1px solid rgba(255,80,80,0.30); color: #ffcccc; }
    .outcome-panel.forward { background: rgba(80,255,160,0.10); border: 1px solid rgba(80,255,160,0.30); color: #ccffe0; }
    .outcome-panel.unknown { background: rgba(180,180,180,0.06); border: 1px solid rgba(180,180,180,0.18); color: #ccc; }
    .outcome-panel .op-top { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
    .outcome-panel .op-tag { font-weight: 800; letter-spacing: .5px;
      text-transform: uppercase; font-size: 17px; }
    .outcome-panel .op-detail { font-size: 16px; opacity: 0.85; }
    .outcome-panel .op-winner { font-style: italic; opacity: 0.9; }

    .evidence-panel {
      margin-top: 16px; padding: 16px 22px;
      border: 1px solid rgba(255,255,255,0.08); border-radius: 10px;
      background: rgba(255,255,255,0.02);
      font-size: 18px; line-height: 1.5;
    }
    .evidence-panel h2 { font-size: 17px; font-weight: 700; margin: 0 0 12px;
      color: #fff; text-transform: uppercase; letter-spacing: .4px; }
    .ev-block { margin-bottom: 14px; }
    .ev-block:last-child { margin-bottom: 0; }
    .ev-head { font-weight: 700; font-size: 17px; margin-bottom: 6px; }
    .ev-head .ev-spk-human { color: #FFD100; }
    .ev-head .ev-spk-humanoid { color: #00C8FF; }
    .ev-head .ev-side { margin-left: 8px; padding: 2px 10px;
      border-radius: 10px; font-size: 14px; letter-spacing: .3px;
      text-transform: uppercase; }
    .ev-head .ev-side.pro     { background: rgba(80,255,160,0.18); color: #ccffe0; }
    .ev-head .ev-side.anti    { background: rgba(255,80,80,0.18);  color: #ffcccc; }
    .ev-head .ev-side.neutral { background: rgba(180,180,180,0.16); color: #ddd; }
    .ev-list { list-style: disc inside; color: #ddd; }
    .ev-list li { margin-bottom: 4px; }
    .ev-list .ev-step { display: inline-block; font-family: ui-monospace,
      SFMono-Regular, Menlo, Consolas, monospace; font-size: 14px;
      padding: 2px 8px; border-radius: 8px; margin-right: 6px;
      background: rgba(255,255,255,0.08); color: #ddd;
      letter-spacing: .2px; }
    .ev-list .ev-nli { display: inline-block; font-family: ui-monospace,
      SFMono-Regular, Menlo, Consolas, monospace; font-size: 14px;
      padding: 2px 8px; border-radius: 8px; margin-left: 6px;
      background: rgba(255,209,0,0.08); color: #FFD100;
      letter-spacing: .2px; }
    .ev-empty { color: #888; font-style: italic; font-size: 16px; }

    .pred-panel { margin-top: 16px; padding: 16px 22px;
      border: 1px solid rgba(255,255,255,0.08); border-radius: 10px;
      background: rgba(255,255,255,0.02); }
    .pred-panel h2 { font-size: 17px; font-weight: 700; margin: 0 0 12px;
      color: #fff; text-transform: uppercase; letter-spacing: .4px; }
    table.pred-table { border-collapse: collapse; width: 100%;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
    table.pred-table th, table.pred-table td {
      border: 1px solid rgba(255,255,255,0.12); padding: 10px 13px;
      text-align: left; vertical-align: top; width: 50%; }
    table.pred-table th { font-size: 17px; }
    table.pred-table th.pro  { background: rgba(80,255,160,0.12); color: #ccffe0; }
    table.pred-table th.anti { background: rgba(255,80,80,0.12);  color: #ffcccc; }
    table.pred-table td { font-size: 16px; color: #FFD100; }
    table.pred-table td .pt-step { display: inline-block; font-size: 13px;
      padding: 2px 8px; border-radius: 8px; margin-right: 6px;
      background: rgba(255,255,255,0.08); color: #ccc; }
    table.pred-table td .pt-claim { display: block; margin-top: 3px;
      font-family: -apple-system, system-ui, sans-serif; font-size: 14px;
      font-style: italic; color: #888; }

    .legend { display: flex; gap: 16px; margin-top: 10px; font-size: 15px;
      color: #ccc; flex-wrap: wrap; }
    .legend-item { display: flex; align-items: center; gap: 6px; }
    .legend-pip { width: 22px; height: 0; border-top: 3px; }
  </style>
</head>
<body>
  <header>
    <h1>CCR <em>goal-anchored</em></h1>
    <div class="goal-tag">Goal: <b>__GOAL__</b></div>
  </header>

  <main id="main">
    <div class="goal-banner"><span class="gb-label">Goal</span>__GOAL__</div>
    <div class="chart-wrap"><canvas id="goalChart"></canvas></div>
    __OUTCOME__
    __EVIDENCE__
    __PRED_TABLE__
  </main>
  __TRANSCRIPT__
  <script>
  __DATA__
  const ctx = document.getElementById('goalChart').getContext('2d');
  const datasets = [];
  for (const [key, info] of Object.entries(LINES)) {
    datasets.push({
      label: info.label,
      data: info.points,
      borderColor: info.color,
      backgroundColor: info.color + '22',
      borderDash: info.dashed ? [8, 4] : [],
      borderWidth: 3,
      tension: 0.25,
      pointRadius: 3,
      pointHoverRadius: 5,
      fill: false,
    });
  }
  new Chart(ctx, {
    type: 'line',
    data: { datasets },
    options: {
      maintainAspectRatio: false,
      responsive: true,
      animation: false,
      plugins: {
        legend: { labels: { color: '#ddd', font: { size: 16 } } },
        title: { display: false },
        tooltip: {
          titleFont: { size: 15 }, bodyFont: { size: 14 },
          callbacks: {
            title: (items) => items.length ? `Step ${items[0].parsed.x}` : '',
            label: (ctx) => `${ctx.dataset.label}: ${ctx.parsed.y}`
          }
        }
      },
      scales: {
        x: {
          type: 'linear',
          min: 0, max: MAX_STEP,
          title: { display: true, text: 'Step', color: '#aaa', font: { size: 16 } },
          ticks: { color: '#aaa', stepSize: 1, font: { size: 14 } },
          grid:  { color: 'rgba(255,255,255,0.05)' }
        },
        y: {
          min: 0, max: 100,
          title: { display: true, text: 'Dominance', color: '#aaa', font: { size: 16 } },
          ticks: { color: '#aaa', font: { size: 14 } },
          grid:  { color: 'rgba(255,255,255,0.05)' }
        }
      }
    }
  });
  </script>
</body>
</html>"""


def _line_key(speaker: str, polarity: str) -> str:
    return f"{speaker}/{polarity}"


def _build_lines_js(trajectories: Dict[str, List[dict]]) -> str:
    """trajectories: {"Human/pro": [{"step": 0, "value": 0}, ...], ...}"""
    lines = {}
    max_step = 0
    for key, snaps in trajectories.items():
        spk, polarity = key.split("/")
        color = PRO_COLOR if polarity == "pro" else ANTI_COLOR
        # Speaker is encoded by line style: Humanoid solid, Human dashed.
        dashed = (spk == HUMAN_LABEL)
        label = f"{spk} · {'supports goal' if polarity == 'pro' else 'opposes goal'}"
        pts = []
        for s in snaps:
            pts.append({"x": int(s["step"]), "y": int(round(float(s["value"])))})
            if int(s["step"]) > max_step:
                max_step = int(s["step"])
        lines[key] = {
            "label": label,
            "color": color,
            "dashed": dashed,
            "points": pts,
        }
    return (
        f"const LINES = {json.dumps(lines)};\n"
        f"const MAX_STEP = {max(max_step, 1)};\n"
    )


def _outcome_html(maneuver: dict) -> str:
    if not maneuver:
        return ""
    decision = (maneuver.get("decision") or "unknown").lower()
    if decision == "divert":
        label = "There is an object in front of you"
        cls = "divert"
    elif decision == "forward":
        label = "There is no object in front of you"
        cls = "forward"
    else:
        label = "Undecided"
        cls = "unknown"
    detail = maneuver.get("detail") or ""
    return (
        f'<div class="outcome-panel {cls}">'
        f'<div class="op-top">'
        f'<span class="op-tag">Outcome:</span>'
        f'<span>{html.escape(label)}</span>'
        f'<span class="op-detail">· {html.escape(detail)}</span>'
        f'</div>'
        f'</div>'
    )


def _evidence_html(evidence: dict) -> str:
    """evidence: {"Human": {"pro": [{step, text}, ...], "anti": [...]},
                  "Humanoid": {"pro": [...], "anti": [...]}}.

    Accepts the legacy flat list-of-strings shape too, for backward
    compatibility with older sidecar files."""
    if not evidence:
        return ""

    def _normalize(items):
        """Each item is a dict {step, text, [ent], [con]}. Older sidecars
        used raw strings; preserve compatibility."""
        norm = []
        for it in items or []:
            if isinstance(it, dict):
                norm.append((it.get("step"), it.get("text", ""),
                             it.get("ent"), it.get("con")))
            else:
                norm.append((None, str(it), None, None))
        return norm

    side_labels = {
        "pro": "supports goal",
        "anti": "opposes goal",
        "neutral": "neutral / not classified",
    }

    blocks = []
    for spk in (HUMAN_LABEL, HUMANOID_LABEL):
        per_spk = evidence.get(spk, {})
        for polarity in ("pro", "anti", "neutral"):
            items = _normalize(per_spk.get(polarity, []))
            # Skip empty NEUTRAL sections — they tend to balloon the panel
            # with placeholder text. Keep empty pro/anti so the layout
            # always shows both polarity sides per speaker.
            if polarity == "neutral" and not items:
                continue
            spk_class = "ev-spk-humanoid" if spk == HUMANOID_LABEL else "ev-spk-human"
            side_class = polarity
            head = (
                f'<div class="ev-head">'
                f'<span class="{spk_class}">{html.escape(spk)}</span>'
                f'<span class="ev-side {side_class}">{side_labels[polarity]}</span>'
                f'</div>'
            )
            if items:
                lis_parts = []
                for step, text, ent, con in items:
                    step_html = (f'<span class="ev-step">step {step}</span> '
                                 if step is not None else "")
                    score_html = ""
                    if ent is not None and con is not None:
                        score_html = (
                            f' <span class="ev-nli">'
                            f'ent={ent:.2f} · con={con:.2f}</span>'
                        )
                    lis_parts.append(
                        f"<li>{step_html}{html.escape(text)}{score_html}</li>"
                    )
                body = f'<ul class="ev-list">{"".join(lis_parts)}</ul>'
            else:
                body = '<div class="ev-empty">No utterances on this side.</div>'
            blocks.append(f'<div class="ev-block">{head}{body}</div>')
    if not blocks:
        return ""
    return (
        '<div class="evidence-panel">'
        '<h2>Evidence by speaker and side</h2>'
        + "".join(blocks) +
        '</div>'
    )


def _predicate_table_html(pt: dict) -> str:
    """Two-column table: goal predicate vs its negation, with the
    supporting evidence under each, in predicate-logic form."""
    if not pt:
        return ""
    gp = pt.get("goal_predicate") or "—"
    gn = pt.get("goal_negation") or "—"
    pro = pt.get("pro", []) or []
    anti = pt.get("anti", []) or []

    def _cell(item):
        if not item:
            return ""
        step = item.get("step")
        pred = item.get("predicate") or ""
        claim = item.get("claim") or ""
        step_html = (f'<span class="pt-step">step {step}</span>'
                     if step is not None else "")
        return (f'{step_html}{html.escape(pred)}'
                f'<span class="pt-claim">"{html.escape(claim)}"</span>')

    rows = ""
    for i in range(max(len(pro), len(anti))):
        c1 = _cell(pro[i] if i < len(pro) else None)
        c2 = _cell(anti[i] if i < len(anti) else None)
        rows += f"<tr><td>{c1}</td><td>{c2}</td></tr>"

    return (
        '<div class="pred-panel">'
        '<h2>Goal in predicate form — supporting evidence</h2>'
        '<table class="pred-table">'
        f'<tr><th class="pro">{html.escape(gp)}</th>'
        f'<th class="anti">{html.escape(gn)}</th></tr>'
        f'{rows}'
        '</table>'
        '</div>'
    )


def bake(out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    transcript_path = out_dir / "transcript.txt"
    transcript_text = transcript_path.read_text() if transcript_path.exists() else ""

    goal_traj_path = out_dir / "goal_trajectories.json"
    goal_traj = json.loads(goal_traj_path.read_text()) if goal_traj_path.exists() else {}

    maneuver_path = out_dir / "maneuver.json"
    maneuver = json.loads(maneuver_path.read_text()) if maneuver_path.exists() else {}

    evidence_path = out_dir / "evidence_by_side.json"
    evidence = json.loads(evidence_path.read_text()) if evidence_path.exists() else {}

    predicates_path = out_dir / "predicates.json"
    predicates = (json.loads(predicates_path.read_text())
                  if predicates_path.exists() else {})

    goal_path = out_dir / "goal.txt"
    goal_text = goal_path.read_text().strip() if goal_path.exists() else ""

    html_str = _TEMPLATE
    html_str = html_str.replace("__TITLE__", html.escape("CCR — goal-anchored"))
    html_str = html_str.replace("__GOAL__", html.escape(goal_text or "—"))
    html_str = html_str.replace("__DATA__", _build_lines_js(goal_traj))
    html_str = html_str.replace("__OUTCOME__", _outcome_html(maneuver))
    html_str = html_str.replace("__EVIDENCE__", _evidence_html(evidence))
    html_str = html_str.replace("__PRED_TABLE__", _predicate_table_html(predicates))
    # Inject transcript panel + its styles.
    transcript_html = _build_transcript_panel(transcript_text)
    html_str = html_str.replace("</head>", _PANEL_STYLES + "</head>", 1)
    if transcript_html:
        html_str = html_str.replace("__TRANSCRIPT__", transcript_html, 1)
    else:
        html_str = html_str.replace("__TRANSCRIPT__", "", 1)

    target = out_dir / "visualizer_goal.html"
    target.write_text(html_str, encoding="utf-8")
    return target


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()
    p = bake(Path(args.out_dir))
    print(f"Baked: {p}")
    if not args.no_open:
        import subprocess
        try:
            subprocess.Popen(
                ["xdg-open", str(p)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            print(f"[open] could not open: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
