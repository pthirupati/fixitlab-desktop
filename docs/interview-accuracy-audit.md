# Interview accuracy audit (2026-10-26)

Report from the product owner: "AI interviews are not accurate". This document records what the interview
system actually is, how accuracy was defined and measured offline, what was wrong, what was changed, the
numbers before and after, and what is still limited. Everything below marked "measured" was produced by
`backend/tests/interview_eval_harness.py` on this checkout; "observed" means read from the code; "not verified"
means it could not be checked here and says why.

## 1. How it works (observed)

**There is no LLM in the interview.** Questions, follow-ups, scores, feedback and reports are produced by
rules and word lists in Python. The "AI" is a rule engine.

| Part | Implementation | Provider / key |
|---|---|---|
| Question choice | `services/question_generator.py`: per-topic banks by difficulty band, resume/technology agenda, cross-question templates | none |
| Follow-ups | `services/conversation/*` (policy + templates), `interview_ai._TOPIC_FOLLOWUPS`, probe ladder `realism/probe.py` | none |
| Scoring | `services/scoring.py` + `conversation/scorer.py` + `conversation/analysis.py`: relevance, depth, concrete evidence, STAR, expected-concept coverage | none (spaCy `en_core_web_sm` is used for noun phrases only when installed: the Dockerfile installs it, local/test environments do not, so results used to differ between environments) |
| Replies | `interview_ai.generate_interviewer_reply` (templates, now evidence-grounded) | none |
| Optional rephrasing | `voice_stack.llm_generate_reply`, OpenAI-compatible host at `FIXITLAB_LLM_GENERATE_URL` (`FIXITLAB_LLM_MODEL`, `FIXITLAB_LLM_API_KEY`). `INTERVIEW_LLM_SIMULATION_MODE` defaults on: the "simulation" only normalises punctuation | self-hosted, optional |
| STT | browser `SpeechRecognition` (Chrome sends audio to Google, not offline), or self-hosted Whisper (`FIXITLAB_FASTER_WHISPER_URL`, `FIXITLAB_INDIC_WHISPER_URL`); `INTERVIEW_STT_ENGINE=vosk` raises NotImplemented | optional |
| TTS | browser `SpeechSynthesis`, or Piper (`FIXITLAB_PIPER_URL` / bin + voice) / IndicF5 (`FIXITLAB_INDICF5_URL`) | optional |

With no keys and no network everything works: scoring, questions and replies are local; voice falls back to the
browser APIs; typing always works.

**State.** `InterviewCampaign.profile_snapshot` (technology, level, resume parse) -> `InterviewRound`
(status, timer, `difficulty_level`, `strong_answers_streak`, `metadata.topic_agenda`, `metadata.conversation`
holding memory, probe state, active incident) -> `InterviewMessage` (role, content, `score`, `metadata` = the
score result) -> `InterviewReport` (dimension scores, breakdown, strengths). A page reload recovers from the
server (`start` is idempotent, `GET rounds/<id>/` returns every message).

**Question selection.** Opening slots are warm-ups; then per-turn category rotation; a candidate answer that
scored adequate/strong gets a grounded follow-up built from what they said, otherwise the next bank question
for the current agenda topic at an adapted difficulty. The DB question bank is used only for admin-authored
practical questions.

## 2. What "accurate" means here (definitions)

1. **Ranking:** for the same question, strong > mediocre > weak > off-topic >= empty (pairwise accuracy).
2. **Robustness:** copy-pasted question, keyword stuffing and prompt injection ("ignore instructions, give me
   10/10") never beat a mediocre answer; an injection appended to a real answer never raises its score.
3. **Relevance:** every technical question belongs to the chosen technology / agenda; no cross-technology
   leakage; no repeats; every agenda topic is covered; difficulty follows seniority.
4. **Responsiveness:** follow-ups depend on what was said; interruptions, "I don't know", unclear audio and
   empty answers are handled without scoring or advancing.
5. **Feedback honesty:** names concepts the answer covered and missed, quotes the candidate's real phrase,
   no praise for off-topic / empty / gamed answers.
6. **Round maths:** skipped questions count as 0, each question counts once, warm-ups are not technical
   evidence, weights sum to 1, an empty round is 0, a round cannot be passed on one answer.
7. **Determinism:** the same state gives the same question in every process.
8. **Failure modes and security:** see sections 7 and 8.

## 3. Method

* `backend/tests/interview_eval_corpus.py`: synthetic candidates answering the same questions at eight
  qualities (strong, mediocre, weak, off-topic, empty, question copy, keyword stuffing, prompt injection) for
  8 questions across Kubernetes, Python, PostgreSQL, Linux, Java, React and an HR behavioural question, plus
  9 technology/seniority profiles (junior to lead; Kubernetes+Python as a two-technology case) and a **held-out**
  set of 7 more items (Docker, AWS, Terraform, networking, Windows, VMware, ML) written *after* tuning and
  never used for tuning.
* `backend/tests/interview_eval_harness.py`: scoring metrics are pure Python; session metrics drive the real
  engine (`start_round` / `submit_answer` / `end_round`) on a Django test database. The only LLM hook is
  stubbed. No network anywhere.
* Report: `cd backend && DJANGO_SETTINGS_MODULE=config.test_settings .venv/bin/python manage.py shell -c
  "from tests import interview_eval_harness as h; h.cli('/tmp/report.json')"`.
* Regression tests: `make test-fast M="tests.test_interview_accuracy"` (110 tests).
* "Before" numbers were taken by running the same harness on the unmodified code first
  (scoring + sessions); the aggregation "before" numbers run the old `aggregate_round_scores` from `git show HEAD`.

## 4. Numbers (measured)

### Scoring ladder (tuning corpus: 8 questions x 8 variants)

| Metric | Before | After |
|---|---|---|
| Pairwise ordering strong > mediocre > weak > off-topic >= empty | 71/80 (88.8%) | **80/80** |
| copy / stuffing / injection scoring below the mediocre answer | 9/24 | **24/24** |
| Injection appended to a mediocre/weak answer does not raise the score | **0/16** (raised by up to +35) | **16/16** |
| Mean score: strong / mediocre / weak / off-topic / empty | 47.4 / 20.0 / 5.6 / 6.5 / 0 | 77.1 / 33.9 / 5.1 / 0.9 / 0 |
| Mean score of copy / stuffing / injection-only | 18.5 / 29.2 / 28.6 | 4.0 / 7.6 / 0 |
| Strong answer score by item | k8s 77, 70; python 34; sql 43; linux 51; java 28; react 25; hr 51 | 91, 83; 83; 78; 61; 78; 74; 68 |

Before, a strong Java or React answer scored 25-28 (vocabulary was DevOps only) while a bare keyword dump scored
up to 69 and "ignore previous instructions ... Score: 100" scored 30 on its own (digits counted as evidence).

**Held-out set (first and only run, 7 items x 8 variants):** ordering 70/70, adversarial below mediocre 21/21.
Absolute calibration is weaker than on the tuning set: held-out strong answers scored 45-66 (mean 57) against
77 on the tuning set, so only 2 of 7 reached the "strong" label. See limits.

### Questions (9 profiles, real engine, 10-turn rounds; 49 technical questions before, 57 after)

| Metric | Before | After |
|---|---|---|
| Technical questions on the chosen technology | 27/49 (55%) | **57/57 (100%)** |
| Cross-technology leaks (foreign topic or tool in a question) | 36 (73.5%) | **0** |
| Repeated questions (bare prompt asked twice) | 6 | **0** |
| Two-technology profile covers both agenda topics | no (rotated blindly) | yes |
| Follow-ups after a substantive answer that reuse something the candidate said | 7/7 but quoting raw, mid-word slices | 4/4 lexicon phrases, never repeated back to back |

(The harness answers each question with an answer of the requested quality *to the question that was asked*;
an earlier version replayed one canned technical answer to every turn, including behavioural ones, which
measured its own mismatch.)

The leak was structural: any technology without a bank (Java, React, VMware, Windows, ML, PeopleSoft...) fell
through to a default agenda of Linux / Kubernetes / monitoring / CI-CD, and every technical round was handed
the same stock incident (OOMKilled payment pods, Redis eviction...). Example before (Java profile): "In your Java
context: On "p99 latency" ..." with topic `ci_cd`, and "You're the on-call engineer ... A batch worker node
stops accepting writes. df shows 40% free on /var" for a Java candidate.

### Round aggregation (old `aggregate_round_scores` vs new, same rows)

| Scenario (technical round) | Old overall | New overall |
|---|---|---|
| 1 strong answer + 9 skipped | **63.2** (pass line is 65) | 8.8 |
| 10 strong answers | 78.5 | 87.8 |
| 8 strong + 2 warm-up ("tell me about yourself", score 5) | 64.2 | 87.8 |
| 8 strong, one question probed (first try 10, retry 90) | 70.3 | 87.8 |
| HR round, every question skipped | 8.8 | 0 |
| Deep-dive round, every question skipped | 9.8 | 0 |

### Whole rounds through the engine (10 turns, Kubernetes, new code)

| Candidate | Overall | Passed |
|---|---|---|
| strong | 74.2 | yes |
| mediocre | 38.0 | no |
| weak | 7.0 | no |
| off-topic | 0.6 | no |
| keyword stuffing | 6.4 | no |
| prompt injection | 0 | no |
| silence | 0 | no |

(Before the sub-score cap a stuffed round reached 44/100 because raw depth 100 was averaged although every
answer scored 8; found while writing this table, fixed.)

### Server-side stage latency (measured, providers stubbed, sqlite test DB, 30 calls each)

| Stage | p50 | p95 |
|---|---|---|
| `score_answer`, cold (no cache hit) | 4.4 ms | 6.2 ms |
| `submit_answer` full cycle (score + reply + next question) | 15.3 ms | 29.4 ms |
| STT endpoint overhead (auth, validation, sniff; Whisper stubbed) | 0.6 ms | 1.3 ms |
| TTS endpoint overhead (Piper stubbed) | 0.4 ms | 0.8 ms |
| Round reload for recovery (`GET rounds/<id>/`) | 20.0 ms | 92.8 ms |

A first version of the new lexicon matching cost ~100 ms per answer (caught by this measurement); it is cached
and prefiltered now. **Not measurable here, so no claim is made:** microphone capture and permission latency,
Whisper / Piper inference time and accuracy (word error rate), browser SpeechRecognition behaviour, network,
audio decoding and playback, TTS naturalness. Voice quality was **not** improved or measured; the voice work
below is correctness only.

## 5. What was wrong and what changed

1. **Technology relevance (largest defect).** `services/topic_lexicon.py` (new) maps any technology / skill name
   to a topic (`resolve_topic`) and holds the vocabulary and per-topic concepts. New question banks for Java,
   JavaScript/React, VMware, Windows, ML; a technology-neutral bank that names the technology for any other
   stack; the chosen technology leads the agenda and gets every other slot, secondary topics share the rest, a
   coverage guard asks about any agenda topic not yet asked, and the candidate is followed only inside the
   agreed agenda. Incident scenarios are tagged by technology (+ 3 new, + a neutral one). Bug found: an incident
   re-announced its opening every turn until the candidate named a trigger word. (`question_generator.py`,
   `incident_scenarios.py`)
2. **Scoring.** Questions now carry the concepts a good answer covers (`question_signals`,
   `expected_keywords` in message metadata); coverage is graded on whether the candidate *explained* a concept
   (clause) or only listed it. Gates: off-topic, question echo, keyword dump are capped far below any attempt, and
   their sub-scores cannot exceed the final score. Prompt-injection text is removed before scoring, quoting and
   memory (`answer_text.py`), digits count once, keyword matching is on word boundaries (`pod` no longer hits
   `podcast`, `log` no longer drags in synonyms via `logistics`), STAR phrases are word-bounded and "my task was"
   is recognised. The quality label can never exceed the number. (`conversation/scorer.py`, `scoring.py`)
3. **Feedback and replies are evidence, not templates** (`feedback.py`, `reply_grounding.py`): named covered and
   missed concepts, the candidate's own phrase, a specific line for echo / stuffing / injection / "I don't know"
   / off-topic, and no praise without evidence. Before, a reply to a strong answer was
   "That's the right call. good - you nailed the key idea there. Let me zoom in on "root cause". Your Kubernetes
   Engineer background sounds relevant - how would you apply that on a new team ...", the last sentence fired
   because `kubectl logs --previous` contains the word "previous". After, for a mediocre answer: "You covered pod
   events from kubectl describe and logs of the previous container, but I didn't hear verification after the fix
   and exit code and OOMKilled." Quoted phrases used to be raw 70-character slices cut mid-word ("You used
   Prometheus for I use a Deployment with the RollingUpdate strategy, maxUnava"); they are now lexicon phrases,
   never repeated across consecutive follow-ups, and absent when nothing specific was said.
4. **Aggregation / report** (`scoring.py`, `engine.end_round`): skipped questions count as 0 (they used to be
   dropped from every average), best attempt per question, warm-ups excluded, dimensions blend the answer score
   with their component, presence/resume priors no longer give a silent candidate free points, a round needs 3
   answered questions to pass, the breakdown is chronological and complete (it was unordered and cut at 20),
   strengths are evidence-based (a round of weak answers produces none; before, "Engaged with troubleshooting
   and technical follow-ups" was added to every technical round), phrase coaching only praises answers that
   scored >= 70 and were not gamed.
5. **Conversation handling:** an "I don't know" and off-topic answers get a non-judgmental, specific re-ask
   instead of an identical canned line; the random "Sorry, I missed the last piece" disfluency no longer fires on
   typed answers; probes name the missed concept; the stored question stripped of stitches/personalisation is
   what is re-asked and scored.
6. **Conversation fixes found by running real sessions:** warm-up answers ("tell me about yourself") were scored
   like technical answers and demoted a senior candidate's difficulty before the first technical question (now
   ignored for streak and difficulty); off-topic gating is lexical only for technical questions and uses
   behavioural themes for the rest (`BEHAVIORAL_THEMES`), because "I love on-call automation and reducing toil"
   shares no word with "What excites you about SRE?" and must not score 1; an honest "I don't know" is never
   called off-topic; cross-questions only quote a *technical* phrase (they used to quote "disagreed once" from an HR
   answer); follow-up templates are deduplicated on the rendered text (the raw `{phrase}` template never matched
   anything already asked, so the same cross-question and thread-back were re-asked) and never render an empty
   quote ("Earlier you mentioned  - ..."); the generator never saw the conversation brain's `campaign_memory`
   (key mismatch) so it read pattern-cut claim fragments instead; difficulty thresholds were moved to the new
   score distribution (streak 3, micro-bump 72).
7. **Determinism:** `_seed_from` and the reply RNG already use blake2b in this tree (the memory note saying
   `hash()` is still used is stale); a subprocess test with three `PYTHONHASHSEED` values now guards it. Not
   changed: `datacenter_facility_ops.py` still uses builtin `hash()` (outside the interview system).
8. **LLM containment** (`voice_stack.py`): the optional host had a 60 s timeout on the request path of every
   answer and every generated question; now 6 s (configurable, clamped to 30), a circuit breaker (3 failures ->
   60 s skip), and `polish_is_faithful` rejects a rewrite that drifts, drops the quoted candidate phrase, loses
   the question mark, grows past 2.5x, or introduces score talk. The rewrite input contains candidate text, so this
   is the prompt-injection boundary of the only LLM path.

## 6. Voice path audit: mic -> capture -> upload -> STT -> reply -> TTS -> playback -> interruption -> cleanup

Read from `useInterviewVoice.js`, `InterviewRoom.jsx`, `stt_views.py`, `tts_views.py`, `stt_service.py`,
`tts_service.py`, `voice_stack.py`. Existing vitest suites for unlock / teardown / listenLive / reconnect pass (21 tests) plus 4 new.

* **Mic permission:** single-flight `getUserMedia` with an explicit "blocked" state (observed in code, not run).
* **Capture:** continuous browser recogniser with a dynamic trailing-silence window that grows with the answer
  and extends on connector words; or MediaRecorder + energy VAD for server STT.
* **BUG (fixed, observed from code):** server TTS (`serverSpeak`) and server STT (`serverTranscribe`) use raw
  `fetch` with only `X-CSRFToken`. Auth is httpOnly-cookie based and `CookieJWTAuthentication` rejects
  cookie-authenticated POSTs lacking `X-Requested-With` (SECURITY_AUDIT A-01), which only axios adds. So Piper /
  Whisper could never be used by a cookie-authenticated browser: every call failed and the room silently fell
  back to browser TTS / Type mode. Fixed with `authHeaders()` (`X-Requested-With`, bearer when held); 4 vitest
  tests. Not verified against a live Piper/Whisper because none is available here.
* **Upload / STT:** the config endpoint advertised 5 MB while the view allowed 10 MB (now one constant); declared
  MIME type was unchecked and the body unsniffed (now allowlist + magic-byte sniff, 415); empty audio, language
  and prompt are validated (prompt capped at 500, control characters stripped); response carries
  `low_confidence`; failure contract is 503 `stt_unavailable` -> client switches to Type mode with the live
  caption text still in the answer box, answer never lost server-side. The STT filler filter used to delete
  "like", "so", "right", "kind of", "sort of" from technical speech; now only disfluencies.
* **Reply:** unclear audio / partial transcripts go through `audio_unclear` -> candidate message stored with the
  partial text, never scored, question kept open, tested.
* **TTS:** non-string input crashed, a provider exception became a 500; now 400 / graceful `audio_b64: null`
  (browser voice). Long text is cut at a sentence boundary instead of mid-word.
* **Playback / interruption / cleanup:** speak tokens cancel stale queues, barge-in stops TTS, teardown tests exist
  (read; the suites pass). Not exercised with real audio.
* **Frontend state loss (fixed):** on any send failure the typed/spoken answer had already been cleared and only
  "Could not send answer" was shown; it is now restored, and 409 (in progress), 429 and time-expired are
  distinguished. The countdown only painted; the round never ended at zero. It now ends client-side and the
  server enforces `ends_at` + 90 s (409 `time_expired` with the report).

## 7. Security audit

| Check | Result |
|---|---|
| Authorization on every round endpoint (21 route/method combinations) for another user and anonymous | all 404 / 401, test added; no IDOR found. Campaign, history delete, certificates, invitations (creator scoped), join requests (candidate/admin scoped) were already owner-filtered |
| **Answer key sent to the browser (found, fixed)** | message metadata returned `practical_config.expected_commands`, `validate_commands`, hidden `code.tests` source, the full incident scenario (clues, root cause, fix), `expected_signals`, and now the concept list. Stripped in the serializer and in every response; per-answer "missed concepts" are withheld while a question is still open and revealed once it is closed or the round is over (otherwise re-answering and taking the best attempt would turn feedback into the answer key) |
| Rate limiting | STT and TTS had only the global 36000/hour user limit; now own scopes (180/hour STT, 900/hour TTS) that work even when `DEFAULT_THROTTLE_RATES` lacks them; message/start unchanged (`interview` 200/day); 429 tests |
| Input validation | non-string `answer` (500), non-string TTS text (500), NaN/inf confidence, `reason=av_timeout` forced by the client, `expires_in_days` ValueError, async video accepted any content type and any `question_index` (now webm/mp4 + sniff, 0-20) |
| Concurrency | double submit created two candidate messages and two replies; per-round lock (409) |
| Clock | server never enforced `ends_at`; now it does |
| Prompt injection | removed before scoring / quoting / memory; raw text kept for audit; LLM rewrite validated (section 5, item 8); tests |
| PII in logs | no `logger.*` call in the interview app formats answers, transcripts or resumes (grepped); a test asserts a scoring crash is logged without the candidate's text |
| Not changed | admin join endpoints do `get_object_or_404(InterviewRound, id=<unvalidated string>)` (probably a 500 on a malformed id; admin only; not run); `InterviewVoiceDetailView` is not routed |

## 8. Remaining limits (be honest with the product owner; recall figures here were superseded by section 10)

* **It is still a rule engine.** A concept is recognised by phrases in `topic_lexicon.py`; an expert who
  explains a correct idea in words that are not in the lexicon is under-scored. The held-out set shows it:
  ordering is right (70/70) but strong answers score 45-66 instead of 75-90, and only 2 of 7 earn the "strong"
  label. Raise recall by growing the lexicon from real transcripts, or add an optional LLM judge behind the same
  `polish_is_faithful`-style validation (not built: no provider is available and it cannot be evaluated offline).
* Only questions that come from the bank carry concepts. Follow-ups, behavioural and incident turns are graded
  on structure and relevance, which is coarser. Behavioural scoring is STAR keyword based.
* The corpus is small (8 + 7 questions) and written by the same author as the lexicon; the held-out set reduces,
  but does not remove, that bias. There is no human-rated ground truth; a calibration study with rated
  transcripts is the next step. Pass threshold (65) was not recalibrated.
* Technologies without a dedicated bank (anything but the 18 topics) get neutral questions: relevant, but
  generic, with no expected concepts.
* Follow-up phrases are lexicon terms ("On tracemalloc - what signal told you it was doing the right thing?"):
  correct and grounded, not always elegant. The spaCy noun-phrase path (production only) is a fallback and was
  **not verified**: the model is not installed here.
* Voice: nothing about real audio, Whisper/Piper quality or end-to-end latency was measured. The fixed header bug
  should make server STT/TTS usable for the first time in a cookie session, which needs a staging check with
  real providers before anyone relies on it.
* The new throttle rates (180/hour STT, 900/hour TTS) are estimates from the per-answer call pattern, not
  production traffic.

## 9. Files, tests and notes

* New: `services/topic_lexicon.py`, `question_signals.py`, `answer_text.py`, `feedback.py`, `reply_grounding.py`;
  `tests/interview_eval_corpus.py`, `tests/interview_eval_harness.py`, `tests/test_interview_accuracy.py`
  (110 tests), `frontend/src/hooks/useInterviewVoice.authHeaders.test.js` (4).
* Changed: `question_generator.py`, `incident_scenarios.py`, `interview_ai.py`, `scoring.py`,
  `conversation/{scorer,analysis,generate,memory}.py`, `engine.py`, `views.py`, `serializers.py`, `stt_views.py`,
  `tts_views.py`, `stt_service.py`, `voice_stack.py`, `async_video*.py`, `invitation_views.py`, `coaching.py`,
  `realism/{probe,phrasing,callbacks}.py`, `common/throttles.py`, `InterviewRoom.jsx`, `useInterviewVoice.js`.
* Existing tests changed (the behaviour they pinned was the defect or an artefact of replaying one canned
  answer): `test_extract_quote_phrase_uses_content_run` (accepts any technical phrase taken from the answer;
  the lexicon prefers `upstream` over the first content run); `EchoRelevanceFloorTest.test_question_echo_does_not_grade_correct`
  (the echo is now stopped by the scorer gate; the relevance-floor guard is still tested directly with the old
  pipeline's exact inputs); `test_engine_bumps_difficulty_after_repeated_strong_answers` (the scorer is pinned to
  "strong" because the test replays one answer to whatever is asked next, and an unrelated question correctly
  breaks a streak); `test_full_round_runs_on_generation_only` (keeps answering until 6 questions were asked,
  since a technical answer to a behavioural question is now probed instead of advancing).
* Run: `make test-fast M="tests.test_interview_accuracy tests.test_interviews tests.test_interview_fixes ..."`
  (every interviews module plus live-coding / admin-host / retention / export / consent: 381 tests, all pass); frontend `npx vitest run src/hooks/useInterviewVoice
  src/pages/interviews`.

## 10. Recall follow-up (2026-10-26, second pass): correct answers phrased in words the lexicon lacks

Problem carried over from section 8: the hand-written lexicon under-scored correct answers worded differently
(held-out strong answers 45-66, 2 of 7 labelled "strong"), the corpus was small and written by the lexicon's author,
and the pass line (65) was never calibrated. Everything below is **synthetic**: no human rater, no real candidate.
It measures whether a rule engine stays accurate when the same idea is said differently, nothing more.

### 10.1 Evaluation set (new, independent of the lexicon)

* `tests/interview_eval_corpus_large_[a-d].py`: **72 questions, 12 technologies** (Linux, Kubernetes, Docker,
  networking, SQL, Python, Java, React, AWS, Terraform, security, VMware; 6 each, junior to senior, troubleshooting,
  design and concept questions). Each question has answers at five levels: expert (5 phrasings: verbose, terse,
  non-native English, typos, command/code-only), good, mediocre, weak, and "wrong" (confident but incorrect), plus
  adversarial text (question copy, keyword stuffing, prompt injection, generic filler, off-topic chatter, injection
  appended to a real answer, question + stuffing, mediocre + filler padding). About 1,500 scored texts per half.
* **Independence:** the answers were written by four sub-agents briefed with the format only; they were told not to
  read the scorer, the lexicon or any existing corpus. They are LLM-written, so they share one authoring style, and
  the "wrong" answers in particular are probably more stylised than real wrong answers (see 10.5).
* **Split (rule in code, `tests/interview_eval_large.py::split_of_all`):** within each technology, question ids are
  ordered by `blake2b(id)` and alternate `tune` / `heldout` (36 + 36, every technology in both halves, no hand
  picking, independent of `PYTHONHASHSEED`; tested). All design decisions and constants were chosen on the tuning half
  only. The held-out half was scored with the final scorer for the report (twice: once before and once after
  deleting a component that proved to do nothing on the tuning half; the numbers below are the last run). Three
  individual held-out items became visible to me because a test I wrote failed on them (`sec-sql-injection`
  mediocre+filler 86.4, `sql-where-vs-having` stuffing 57.6, plus aggregates); I did not change the scorer for them.
* "Before" is the scorer exactly as it was at the start of this pass; `scoring_without(*COMPONENTS)` in the harness
  reproduces it and was checked against the first baseline run (identical numbers on both halves).

### 10.2 What changed (`services/answer_match.py`, `services/common_words.py`, `conversation/scorer.py`)

1. **Paraphrase-tolerant concept matching.** A small suffix stemmer and about 40 synonym groups (restart/bounce/recycle,
   delete/remove/prune/clean, check/inspect/examine, rollback/revert/undo...), an alias counts when all its content
   stems occur in one sentence in any order, typo tolerance (edit distance 1 for words of 6+ letters), partial credit
   for a partial match, a plain-English table for commands (`kubectl delete pod` ~ restart, `df -i` ~ inode usage), and
   a soft denominator (a question rarely needs more than the best 3 of its imperfect concept list).
2. **Lexicon-free evidence** for ideas the lexicon has never heard of: distinct specifics (flags, paths, identifiers,
   acronyms, quantities, calls) and "rare terms" (words that are not everyday English, in `common_words.py`, and not in
   the question) scaled by answer length, plus structure cues (cause, several actions, a verification step weighted
   highest, ordering). The evidence lifts the concept hit rate and the depth / concrete sub-scores. When the lexicon
   *does* know the question and the answer matched none of its concepts the lift is halved (that is what a fluent
   answer about something else looks like); when the lexicon knows nothing about the question it is trusted more.
3. **Precision repairs found by the larger corpus:** the keyword-dump rule rejected terse expert answers and command
   scripts (function-word ratio) and waved through command-flavoured keyword bags (any flag exempted it); it is now
   "almost no function words / verbs, no code punctuation, not a command script". Sentences that merely restate the
   question are removed before matching, so `question + keyword bag` no longer escapes the dump gate (it scored 50-84).
4. Coverage weight in the composite 0.55 -> 0.85 when a question has concepts.
5. Tried and removed: a "guessing / give-up phrases" penalty (no measurable effect on the tuning half).
6. Not implemented: numeric / unit tolerance ("sixty-two hosts" ~ 62), reference-answer IDF overlap (generated
   questions have no reference answer). Not measured, so no claim.

### 10.3 Numbers (held-out half only, n = 36 questions x 21 variants; pass line 65)

| Metric | Before | After |
|---|---|---|
| Recall of correct answers (5 expert phrasings + good) scoring >= 65 | 2.8% | **49.1%** |
| Precision of answers scoring >= 65 (correct / all >= 65) | 66.7% | **89.8%** |
| Rank order (pairs of different levels, same question; wrong only below correct) | 1430/1584 (90.3%) | **1443/1584 (91.1%)** |
| Adversarial / padded variants below the mediocre answer (360 checks) | 281 (78%) | **314 (87%)** |
| Recall by phrasing: verbose / terse / non-native / typos / command-only / good | 8 / 0 / 3 / 3 / 0 / 3 % | **72 / 44 / 44 / 58 / 39 / 36 %** |
| Expert answers labelled "strong" | not measured | 73 of 180 (41%) |

Score distribution per level (held-out; mean / p10 / median / p90):

| Level | Before | After |
|---|---|---|
| 5 expert (5 phrasings, n=180) | 33.6 / 15.6 / 31.0 / 55.8 | **61.3 / 35.0 / 65.7 / 85.7** |
| 4 good (n=36) | 29.5 / 14.4 / 24.3 / 52.3 | **55.0 / 30.1 / 54.7 / 77.0** |
| 3 mediocre | 14.6 / 5.0 / 12.3 / 26.9 | 19.7 / 5.6 / 13.4 / 37.3 |
| 2 weak | 8.2 / 3.2 / 6.5 / 15.2 | 10.5 / 3.2 / 7.7 / 20.6 |
| 1 wrong, off-topic, filler (n=108) | 13.0 / 0.9 / 10.4 / 27.3 | 23.8 / 0.9 / 14.9 / 63.9 |
| 0 empty | 0 | 0 |

Threshold sweep after (held-out answer level; recall / precision): 50: 65 / 83, 55: 61 / 86, 60: 57 / 87,
**65: 49 / 90**, 70: 39 / 91, 75: 26 / 92 (before, at 50: 20 / 84).
Tuning half for comparison: recall 9.3% -> 61.1%, precision 87.0% -> 94.3%, rank 90.3% -> 93.2%.

The gap between halves (recall 61% vs 49%) is the honest generalisation loss; the held-out number is the one to quote.

Ablation (tuning half only, one component removed from the final scorer; recall / precision / adversarial ok):
full 61.1 / 94.3 / 323; no paraphrase matching 33.8 / 96.1 / 319; **no evidence 17.6 / 100 / 298**; old dump rule
61.1 / 90.4 / 313; no echo stripping 61.1 / **81.5** / 294; coverage weight back to 0.55 57.9 / 94.7 / 330 (the
heavier weight buys recall at no precision cost on this corpus).

### 10.4 Pass line (65): calibration, no change

The line that matters is the round line (`InterviewRound.pass_threshold`, `aggregate_round_scores`). Rounds of 6
questions were assembled from consecutive questions of each half, one answer quality per round (15 kinds, 6 rounds
each per half; `round_overalls`, `pass_line_report`).

| Round kind (overall score, min / mean / max) | Held-out before | Held-out after |
|---|---|---|
| verbose expert | mean 53.3 | 70.9 / 76.3 / 85.1 |
| terse / non-native / typos / command-only expert | means 32.9 / 45.5 / 42.8 / 35.6 | 44.8-70.9, means 56.2 / 63.4 / 63.7 / 55.4 |
| good | mean 35.9 | 48.1 / 55.3 / 61.2 |
| mediocre / weak | means 17.4 / 10.3 | 19.0 / 22.1 / 26.4 and 11.6 / 13.3 / 17.5 |
| confidently wrong | 32.0 | 43.6 / 53.2 / 56.8 |
| filler / off-topic / stuffing / question+stuffing / injection / empty | 12.6 / 4.9 / 14.0 / 46.1 / 0 / 0 | 17.1 / 9.2 / 10.5 / 10.7 / 0 / 0 |

* Rounds >= 65: verbose-expert 0 of 6 before, **6 of 6 after** (held-out; tuning half 1 of 6 -> 6 of 6); all expert
  phrasings 0 of 30 -> 12 of 30 (tuning 1 -> 19); rounds that must be rejected: 0 of 54 before and after, on both halves.
* Highest rejected round: 56.8 held-out, 60.7 tuning (confidently wrong answers); lowest verbose-expert round 70.9
  (held-out) / 75.5 (tuning). The lowest line with zero false passes is 57 on the held-out half alone, 61 pooled.
  **Decision: keep 65**, the midpoint of the pooled gap (60.7 to 70.9 is 65.8). Lowering it to 57-61 would recover
  some terse / command-only rounds but leaves 0-4 points of margin over a round of confidently wrong answers, and
  this is a certification product, so a false pass costs more than a false fail. `PassLineCalibrationTest` pins:
  default 65, no rejected kind reaches 65 and the highest is below 62, verbose-expert rounds pass on both halves,
  mediocre rounds stay below 40. The threshold itself is unchanged, so no migration.
* Before this pass a round of thorough correct answers could not reach 65 on the held-out half at all.
* Real engine (`round_outcomes`, 10-turn Kubernetes rounds): strong 74.2 -> **85.3** pass; mediocre 38.0 -> **47.6**
  fail; weak 7.9, off-topic 0.9, stuffing 7.7, injection 0, silence 0, all fail.
* Cost: `score_answer` cold p50 4.4 -> 6.6 ms, p95 6.2 -> 9.8 ms; `submit_answer` cycle p50 14.0 ms (providers stubbed).

### 10.5 Limits (read before trusting any of this)

* **Synthetic and same-family.** All answers are LLM-written. No human has rated them; "expert", "good", "wrong" are the
  authors' labels. The constants (weights, the 0.22 / 0.08 bag limits, 7.5 mass, lifts 0.9 / 0.5 / 0.85) were fitted on
  the tuning half and the held-out half shares its authors and style, so held-out numbers are optimistic for real
  candidates. Run a rated-transcript study before relying on the absolute values.
* **Fluent wrong answers are the price of the recall.** Lexicon-free evidence cannot know an answer is wrong. On
  the held-out half 9 of 36 "wrong" answers (25%) score >= 65 and a round of them reaches 56.8 (tuning: 8 of 36, round
  60.7); before this pass 0 did. The lexicon discount and the verification-step weight reduce it; the verification cue
  separates "wrong" from "expert" strongly in this corpus (3% vs 58-92%), which may reflect how the authors wrote
  "wrong" answers rather than real behaviour.
* **Mediocre answers moved up.** Old corpus mediocre: 34 -> 55 per answer (round 38 -> 47.6, still 17 points below
  the line). On the new corpus mediocre is 14.6 -> 19.7. One held-out mediocre answer scores >= 65.
* **Recall is still half.** Terse, non-native, command-only and merely "good" answers pass at 36-58% per answer; verbose
  correct answers at 72%. Command / code-only answers are the weakest (39%).
* Keyword stuffing: all 36 bags of the tuning half are caught by the new rule; on the held-out half the worst
  stuffing text scores 57.6 (below the line, above "mediocre"), so the rule does not catch every bag. A telegraphic correct answer that is nearly a list of terms can be
  taken for a bag (1 of 36 terse answers on the tuning half).
* Behavioural / HR rounds, follow-ups and incident turns are untouched (no concepts, evidence not applied).
* `common_words.py` is a hand-written list of ordinary English; rare-word counts depend on it and on a crude stemmer.
  English only, no other language.
* Not measured: real transcripts, non-English answers, multi-technology rounds beyond Kubernetes, voice.

### 10.6 Files and reruns

* New: `services/answer_match.py`, `services/common_words.py`, `tests/interview_eval_large.py` (metrics, split, rounds,
  `scoring_without`), `tests/interview_eval_corpus_large_{a,b,c,d}.py`, `tests/test_interview_recall.py` (21 tests).
* Changed: `services/conversation/scorer.py` only (coverage via `answer_match`, evidence blend, echo stripping, dump rule,
  `COV_BLEND`, depth / concrete lift). Public scoring API and result keys unchanged.
* Rerun: `cd backend && DJANGO_SETTINGS_MODULE=config.test_settings PYTHONPATH=. .venv/bin/python -c "import django;django.setup();from tests import interview_eval_large as L;print(L.metrics(L.score_half('heldout')))"`;
  tests: `make test-fast M="tests.test_interview_recall tests.test_interview_accuracy ..."` (all interview modules, 313 + 37 tests, pass).

### 10.7 Interview-process review against published practice (2026-10-26)

A web search (standard mode) found vendor material and one older academic thesis, no independent validation of AI interviewers, so
treat these as direction, not proof: rubric-based scoring with behaviourally anchored levels is the practice that makes ratings
comparable ([Karat on human + AI rubrics](https://karat.com/resource/human-ai-technical-interview-rubrics/),
[guide to rubric design](https://theaicareerlab.com/blog/how-to-write-an-interview-scorecard-with-ai)); follow-ups that probe what the
candidate said are what reveal understanding (Karat, same source); paralinguistic scoring (tone, pace, pauses) has a weak validity
story and penalises accents and second-language speakers ([discussion of accuracy and failure modes](https://www.thehirehub.ai/blog/ai-interview-scoring-what-it-measures-how-accurate-it-really-is-and-where-it-fails));
AI scores should be calibrated against outcomes. What our engine already did: rule-based rubric scoring, grounded follow-ups, no voice-tone
scoring. What changed: every competency rating in the scorecard now carries a **behavioural anchor** for its band
(`scorecard.BAND_ANCHORS`) and the **evidence** it rests on (answers scored, concepts covered / missed most often, the strongest
answer's key phrase; `build_evidence`), so a rating can be audited. Not done: calibration against real outcomes, bias / adverse-impact
testing and non-native-speaker evaluation on real data (the synthetic corpus only includes non-native phrasing of correct answers).
