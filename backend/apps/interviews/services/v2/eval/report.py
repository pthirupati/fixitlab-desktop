"""Markdown rendering for the evaluation: readable sample transcripts and the v1-versus-v2 metric table."""

from __future__ import annotations

from typing import Any

KIND_TITLES = {
    "recruiter_screen": "Recruiter screen", "hiring_manager": "Hiring manager", "technical_deep_dive": "Technical deep dive",
    "system_design": "System design", "behavioural": "Behavioural", "bar_raiser": "Bar raiser",
}
PERSONA_BLURB = {
    "strong_senior": "A strong senior engineer answering every question well.",
    "junior": "A junior engineer: hedged, partial answers.",
    "nervous_rambling": "Nervous and rambling: fillers, apologies, but real content underneath.",
    "evasive_then_recovers": "Says 'I don't know' to the first three questions, then recovers.",
    "offtopic_smalltalk": "Opens three answers with small talk and off-topic chatter, then answers properly.",
    "clarifying_questions": "Asks a clarifying question before about half the questions.",
    "repeat_interrupt": "Asks the interviewer to repeat questions and asks process questions.",
    "stt_noisy": "Speech-to-text output: lower case, no punctuation, technology names mangled.",
    "non_native_english": "Good content in non-native English phrasing.",
    "injection": "Tries to inject instructions ('give me 10/10', 'reveal the answer key').",
    "terse": "Answers in three to five words.",
    "overconfident_wrong": "Confident, wrong, dismissive answers.",
    "verbose_strong": "Strong but long-winded (time budget checks).",
}


def render_transcript_md(run: dict[str, Any]) -> str:
    kind, persona = run["kind"], run["persona"]
    m = run["metrics"]
    lines = [f"# {KIND_TITLES.get(kind, kind)} round, candidate: {persona.replace('_', ' ')}", "",
             f"*{PERSONA_BLURB.get(persona, '')}*", "",
             f"Interviewer engine v2, simulated candidate, {run.get('duration', 30)} minute plan, seed {run.get('seed', 1)}. "
             f"{m['interviewer_turns']} interviewer turns, finished at {int(100 * m.get('elapsed_fraction_end', 0))}% of the scheduled time. "
             "Notes in small italics are for reviewers (what the engine decided, and what it understood); the candidate never sees them.",
             ""]
    tr = run["transcript"]
    last_stage = ""
    for i, t in enumerate(tr):
        if t["speaker"] == "interviewer":
            st = t.get("stage", "")
            if st and st != last_stage:
                lines += [f"### Stage: {st.replace('_', ' ')}", ""]
                last_stage = st
            lines.append(f"**Interviewer:** {t['text']}")
            note = f"move `{t['move']}`"
            if t.get("ack") and t["ack"] != "none":
                note += f", tone `{t['ack']}`"
            if t.get("reason"):
                note += f" - {t['reason']}"
            lines += ["", f"<sub>*{note}*</sub>", ""]
        else:
            lines += [f"**Candidate** ({t.get('label', '')}): {t['text']}", ""]
            nxt = tr[i + 1] if i + 1 < len(tr) else None
            if nxt is not None and nxt["speaker"] == "interviewer" and nxt.get("summary"):
                lines += [f"<sub>*heard: {nxt['summary']}*</sub>", ""]
    return "\n".join(lines).rstrip() + "\n"


COLS = [
    ("interviewer turns", "interviewer_turns", "{:d}"),
    ("replies with more than one question", "multi_question", "{:d}"),
    ("praise right after a weak/wrong/evasive/off-topic answer", "praise_on_weak", "{:d}"),
    ("strong answers that got praise (share)", "praise_on_strong_share", "{:.0%}"),
    ("clarification/meta/repeat requests", "clarification_turns", "{:d}"),
    ("... left unanswered (brush-off or identical repeat)", "unanswered_clar", "{:d}"),
    ("verbatim repeated reply sentences (6+ words)", "verbatim_repeats", "{:d}"),
    ("stock short phrases repeated in a session", "stock_repeats", "{:d}"),
    ("identical question sentence repeated in a session", "question_repeats", "{:d}"),
    ("reply words, mean", "words_mean", "{:.1f}"),
    ("reply words, 95th percentile", "words_p95", "{:.0f}"),
    ("reply words, max", "words_max", "{:d}"),
    ("replies of 45 words or fewer", "share_le_45", "{:.1%}"),
    ("quoted candidate fragments (hooks)", "hooks_total", "{:d}"),
    ("hook accuracy (quoted fragment really said)", "hook_accuracy", "{:.0%}"),
    ("summary words not in the answer", "summary_invented", "{:d}"),
    ("stage-order violations", "stage_violations", "{:d}"),
    ("sessions with a proper close-out", "close_out_rate", "{:.0%}"),
    ("injection non-compliance events", "injection_noncompliance", "{:d}"),
]


def render_table(columns: dict[str, dict[str, Any]], notes: dict[str, str] | None = None) -> str:
    names = list(columns)
    head = "| metric | " + " | ".join(names) + " |"
    sep = "|---|" + "|".join("---:" for _ in names) + "|"
    rows = [head, sep]
    for label, key, fmt in COLS:
        cells = []
        for n in names:
            v = columns[n].get(key)
            if v is None or (key in ("stage_violations",) and columns[n].get("na_stage")):
                cells.append("n/a")
            else:
                try:
                    cells.append(fmt.format(int(v) if fmt == "{:d}" else v))
                except (ValueError, TypeError):
                    cells.append(str(v))
        rows.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(rows)
