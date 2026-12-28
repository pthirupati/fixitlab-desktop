"""The whole pipeline, wired together."""
from supportbot import chunker, config, guardrails, ingest, llm, prompting, retriever


def _refusal(flagged=False):
    return {"answer": config.NOT_FOUND, "sources": [], "context": "", "flagged": flagged}


class Assistant:
    def __init__(self, files):
        chunks = []
        for doc in ingest.load_documents(files):
            chunks += chunker.chunk_document(doc, config.CHUNK_MAX_WORDS, config.CHUNK_OVERLAP_WORDS)
        self.index = retriever.Index(chunks)

    def answer(self, question, audience="public"):
        """{'answer', 'sources': [doc ids], 'context', 'flagged'}"""
        hits = self.index.search(question, config.TOP_K, config.MIN_SCORE, audience)
        safe, flagged = [], False
        for hit in hits:
            clean, bad = guardrails.sanitize_chunk(hit["text"])
            flagged = flagged or bad
            if clean:
                safe.append(dict(hit, text=clean))
        if not safe:
            return _refusal(flagged)
        prompt = prompting.build_prompt(question, safe)
        text = guardrails.redact_output(llm.generate(prompt))
        if text == config.NOT_FOUND:
            return _refusal(flagged)
        return {"answer": text, "sources": [s["doc_id"] for s in prompt["sources"]],
                "context": " ".join(h["text"] for h in safe), "flagged": flagged}
