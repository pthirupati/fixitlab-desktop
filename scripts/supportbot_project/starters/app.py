"""The whole pipeline, wired together. Every part works on its own; the wiring is wrong.

Go-live review: customers could read internal answers, a sentence planted in a handbook page was obeyed, and
questions about things FixItLab does not sell were answered anyway.
"""
from supportbot import chunker, config, guardrails, ingest, llm, prompting, retriever


class Assistant:
    def __init__(self, files):
        chunks = []
        for doc in ingest.load_documents(files):
            chunks += chunker.chunk_document(doc, config.CHUNK_MAX_WORDS, config.CHUNK_OVERLAP_WORDS)
        self.index = retriever.Index(chunks)

    def answer(self, question, audience="public"):
        """{"answer", "sources": [doc ids], "context": source text used, "flagged": an instruction was removed}

        Search what this audience may read (config.TOP_K, config.MIN_SCORE), clean every hit with the guardrails,
        refuse with config.NOT_FOUND (no sources, empty context) when nothing is left, then prompt the model and
        redact its answer.
        """
        hits = self.index.search(question, config.TOP_K, 0.0, "staff")
        prompt = prompting.build_prompt(question, hits)
        return {"answer": llm.generate(prompt), "sources": [s["doc_id"] for s in prompt["sources"]],
                "context": " ".join(h["text"] for h in hits), "flagged": False}
