# FixItLab support assistant

The assistant answers FixItLab customers and staff from the company knowledge base.

    data/kb/*.md -> ingest -> chunker -> retriever (+ access) -> guardrails -> prompting -> llm
                                                                     |
                                   agent + tools (tickets, refunds, change approval)
    evals (release gate) -> release (canary) -> serving (limits, cache) -> monitoring (alerts)

Where it runs in FixItLab: image registry.fixitlab.local/supportbot, namespace `supportbot` on the
production cluster, released only with an approved change request.

`supportbot/llm.py` is a small local stand-in for a language model: it answers by quoting the best
sentence from the sources it is given, and (like real models) it can be talked into following
instructions hidden in a document. Grading never needs a network or a model download.

In each lab one module is broken or unfinished and the others already work. `run.py` shows the
behaviour; Check Solution grades what your module does.
