# Interview engine v2 — design (2026-10-26)

**Why.** Owner feedback on v1: not realistic, does not listen, does not understand or summarise answers, replies read like
templates, voice flow is not a conversation. A 10-persona transcript review (see the review agent's report in
`docs/interview-accuracy-audit.md` follow-ups) confirmed: clarifying questions unanswered, stacked questions, unearned praise,
garbled quotes, stock phrases, no round structure beyond a question list.

**Principle.** An interviewer is a pipeline, not a reply template:
`understand -> remember -> decide -> phrase`, inside a round blueprint (stages, timing, question trees).
Every utterance must be derivable from `Move` + `Memory` (no invented facts about the candidate) and must never reveal a
rubric. Scoring/anti-gaming/injection defences from v1 are kept and reused (`answer_text.sanitize_answer`, scorer gates).

**LLM position.** Rules are the default and must be good on their own. An optional, FREE-ONLY provider layer (`v2/llm/`, OFF unless
`INTERVIEW_LLM_PROVIDER=ollama|openai_compat` is set) talks to a self-hosted open-weights model (Ollama / llama.cpp / vLLM on localhost or
the owner's own server) through one generic OpenAI-compatible `/chat/completions` adapter. No paid provider is shipped, defaulted or
recommended; a free hosted tier is possible only by pointing `INTERVIEW_LLM_BASE_URL` at it, which sends candidate text to a third party
(see `docs/ops/INTERVIEW_FREE_LLM.md` for the cited terms). The model's role is WORDING ONLY and only where the guard can verify it:

1. *Reaction rewrite.* For `ask`, `probe`, `acknowledge_and_advance` and `transition` moves the model writes only the short reaction in front
   of the rule-chosen question (<= 26 words, may refer to the candidate's own words); the rule question is appended verbatim, so it can
   never be dropped, doubled or altered. Clarify, repeat, redirect/injection, hold, encourage, close, candidate-question answers and the
   opening intro are scripted and never sent to a model.
2. *Verified summary* (`v2/llm_understanding.py`, opt-in `INTERVIEW_LLM_SUMMARY=1`, not called by the session by default): one sentence kept
   only if every number, name and content word is found in the candidate's answer; otherwise the rule summary stays.
3. *Probe wording*: a probe goes through (1); there is no separate free-form probe generation (the planned probe text is the question).

The guard (`llm/guard.py`) rejects: questions or requests in the reaction, repeats of the planned question, praise unless the rule ack is
"positive", verdict/score words, rubric terms, prompt vocabulary, injected-instruction echoes, URLs/markup, first-person speech as the
candidate, copying 7+ words of the answer, stacked filler openers, phrases already used in the session, and any number, capitalised name
or content word not found in the draft / question / verified hook / summary / candidate answer. The model never decides scoring, never
changes the move type, never sees the rubric. Budget: hard timeout (default 8 s), non-blocking concurrency cap (default 2; a busy model
means instant rule fallback), per-session circuit breaker (3 consecutive failures) plus a global breaker (5 failures, 60 s cool-down).
Latency decision: the interviewer waits for the model (<= timeout) instead of speaking the rule line first, because speaking first and
then replacing it would double-talk; on a CPU-only host leave the layer OFF. Measured results and an honest verdict are in the ops doc.

**Modules (all under `backend/apps/interviews/services/v2/`, contract in `types.py`):**

| module | owner | public API |
|---|---|---|
| `plan.py`, `blueprints/*.py` | A1 | `start_plan(kind, profile, persona, seed) -> dict`, `current_question(plan)`, `next_question(plan, memory, understanding=None) -> Question \| None`, `stage(plan)`, `advance(plan, move)`, `time_budget(plan) -> dict` |
| `understanding.py`, `stt_repair.py`, `memory.py` | A2 | `analyse(text, question, memory, stt_confidence=1.0, history_tail=()) -> Understanding`; `memory.update(memory, understanding, question, turn) -> Memory`; `memory.callback_hook(memory, topic=None) -> str` |
| `policy.py`, `phrasing.py`, `phrasebank.py`, `llm/` | A3 | `policy.decide(plan, question, understanding, memory, elapsed_fraction) -> Move`; `phrasing.realise(move, memory, persona, understanding, seed) -> Utterance` |
| `session.py`, `adapter.py` | A4 | `start(round) / submit(round, text, meta) / end(round)` returning exactly the v1 response keys |
| frontend room + voice | A5 | `pages/interviews/InterviewRoom.jsx`, `hooks/useInterviewVoice.js` and new components |
| `eval/` | A4 | simulated candidates + realism metrics + regression thresholds |

**Round kinds** (adapter maps to stored `round_type`): recruiter_screen (HR: motivation, notice period, compensation expectations,
logistics, culture), hiring_manager (ownership, team fit, prioritisation, past projects), technical_deep_dive (role/stack specific:
debugging, trade-offs, depth ladder with probes), system_design (open prompt -> requirements -> estimates -> API/data -> scale ->
failure modes -> trade-offs), behavioural (STAR, conflict, failure, influence), bar_raiser (leadership/ambiguity/values).

**Realism rules (testable):** at most one question per turn; acknowledgement references what the candidate actually said (memory hook)
or is neutral; praise only when correctness/depth earned it; clarifying/repeat/meta questions are answered in-character (scope
clarification from `Question.clarifications`, repeat = rephrase shorter, never the identical text twice); small talk gets one friendly
line then back to the plan; no stock phrase twice in a session; spoken length <= ~45 words/turn, chunked <= 25 words for TTS;
natural pauses; interviewer never asks something already answered earlier (memory); closes the round properly (candidate questions slot,
next steps, thanks); level-appropriate difficulty (probe ladder moves up on strong, down on weak).

**Integration (A4, 2026-10-27).**

* `session.py` is the orchestration layer: `V2Session.start()` / `step(text, meta)` run `analyse -> memory.update -> policy.decide ->
  (commit the next question) -> plan.advance -> phrasing.realise`.  State (plan dict + Memory + Persona + a small state dict) is plain JSON.
  The base question stays `plan['current']` (it carries the private rubric); probes, rephrases, clarifications, repeats and redirects are moves
  on it.  Probe/clarify/repeat/meta/restated ids are appended to `memory.asked_ids` (the policy counts them).  `plan.update_clock` is fed the
  elapsed fraction every turn.  Termination is guaranteed: at most 3 restatements per question, 4 clarifications, 3 meta answers, 8 candidate
  turns per thread, 3 candidate-question answers, then the close.
* Contract gaps found by running the modules together, and where they were fixed (each with a test in `tests/test_interview_v2_session.py`):
  rubric `signals` as `{name: [keywords]}` (blueprints) and as strings/dicts with synonyms (understanding) are both read; extra claim kinds
  `ambiguity` / `meta_topic` / `negation` and flags `too_short` / `anti_signal` are documented in `types.py` and are harmless to memory/policy;
  recruiter-screen topics the candidate volunteered ("my notice period is sixty days") are added to `memory.topics_covered`
  (`memory.incidental_topics`) so the plan does not ask them again; the policy used `plan.next_question`, which MUTATES, to peek the next question
  - it now uses `plan.peek_next_question` (a copy) and the session commits; blueprint probe vocabulary (`shallow` / `strong` / `very_strong` /
  `star_missing:<part>` / `always`) is mapped from the policy's intents, so the blueprint's own probes are used before generic ones, and generic
  "tell me more" probes are never used on logistics questions; `cq_count` / `cq_answered` unified; the plan's topic-aware candidate-question
  answers replace the policy's generic ones in the candidate-questions slot.
* Defects the evaluation harness exposed and that were fixed: an answer carrying an injected sentence (or a deflecting candidate) could hold the
  round forever; strong answers were read as weak on questions whose keyword rubrics are brittle (soft evidence for behavioural / HR / design
  questions: STAR structure and specificity, capped below the praise bar); small talk spread over several sentences was read as an answer;
  process questions ("is there a coding part?") were read as answers; verb-phrase hooks were quoted ungrammatically ("you mentioned built ...") and
  "stay on X" lines were put in front of a new question; encouragement lines such as "you're on the right track" were said to weak answers; the
  same blueprint probe wording and the same canned clarification were used several times in one session; a repeat request on a short question
  dropped its scenario; numbers such as `5,000` cut hooks in two.
* `eval/` (pure Python, no network): 13 simulated personas (answers matched to the question asked, from banks written per topic; adaptive and
  scripted), runs for all six round kinds, realism metrics (`eval/metrics.py`), the v1 runner for the side-by-side table, markdown samples in
  `docs/interview-v2-samples/`, thresholds in `tests/test_interview_v2_eval.py`.  Run it: `cd backend && DJANGO_SETTINGS_MODULE=config.test_settings
  .venv/bin/python -m apps.interviews.services.v2.eval.cli --v1 --samples ../docs/interview-v2-samples`.
* `adapter.py` + four small hooks in `engine.py` (`start_round`, `ask_next_question`, `submit_answer`, `end_round`) and two in `views.py`:
  `INTERVIEW_ENGINE=v2` (setting / env, **default `v1`**) routes a round through `V2Session`, keeping the v1 response contract exactly and adding the
  optional keys `chunks`, `pause_ms_before`, `backchannel`, `answer_summary`, `stage`, `round_kind`, `time_budget`.  A round started on v2 stays on v2.
  Stored `round_type` is unchanged (no migration): `technical` -> technical_deep_dive, `manager` -> hiring_manager, `hr` -> recruiter_screen,
  `leadership` -> bar_raiser, `deep_dive` -> system_design (senior profile or a design topic agenda) or technical_deep_dive; the kind can be
  forced per round in `round.metadata['v2_kind']`, which is how `behavioural` and `system_design` are reached on any stored round type
  (`round_kinds` on campaign creation sets it, v2 only).  Every answer is scored by the unchanged v1 scorer so reports and scorecards keep working;
  v2's understanding only drives the conversation.  The rubric lives in `round.metadata['v2']` (server side) and is never copied into message
  metadata or the report.

**Status.** v1 stays live behind `INTERVIEW_ENGINE` (default v1).  v2 passes the `eval/` thresholds and the HTTP-level tests; it has had no
human trial.  Do not flip the default before one: see "what a human trial should look for" in `docs/interview-v2-samples/README.md`.
