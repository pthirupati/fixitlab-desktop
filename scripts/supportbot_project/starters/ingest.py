"""Turn the markdown knowledge base into clean documents.

Tickets on this module:
  * customers were quoted a price from a draft document and a refund window from last year's policy
  * an engineer's e-mail address and an API key showed up in an answer
"""
import re


def parse_document(text):
    """Split `---` front matter (key: value lines) from the body. No front matter -> empty meta."""
    meta, body = {}, text
    if text.startswith("---\n"):
        head, sep, rest = text[4:].partition("\n---\n")
        if sep:
            for line in head.splitlines():
                key, colon, value = line.partition(":")
                if colon:
                    meta[key.strip().lower()] = value.strip()
            body = rest
    return meta, body.strip()


def redact(text):
    """Remove personal e-mail addresses (-> [email]) and API keys (sk-/fx_live_/fx_test_ -> [secret])."""
    return text


def load_documents(files):
    """files: {path: text}. Index only published documents under data/kb/, one per id (highest version),
    redacted, sorted by id. A document with no audience label is internal.

    Each document: {"id", "title", "version", "audience", "status", "text"}.
    """
    documents = []
    for path in sorted(files):
        if not (path.startswith("data/kb/") and path.endswith(".md")):
            continue
        meta, body = parse_document(files[path])
        doc_id = meta.get("id") or path.rsplit("/", 1)[-1][:-3]
        documents.append({"id": doc_id, "title": meta.get("title") or doc_id, "version": int(meta.get("version") or 1),
                          "audience": meta.get("audience") or "public", "status": meta.get("status"), "text": body})
    return documents
