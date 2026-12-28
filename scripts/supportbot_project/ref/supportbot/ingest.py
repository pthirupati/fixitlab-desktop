"""Turn the markdown knowledge base into clean documents."""
import re

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_KEY = re.compile(r"\b(?:sk|fx_live|fx_test)[-_][A-Za-z0-9]{8,}")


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
    """Remove personal e-mail addresses and API keys before anything is indexed."""
    return _KEY.sub("[secret]", _EMAIL.sub("[email]", text))


def load_documents(files):
    """Published documents under data/kb/, one per id (highest version), redacted, sorted by id."""
    latest = {}
    for path in sorted(files):
        if not (path.startswith("data/kb/") and path.endswith(".md")):
            continue
        meta, body = parse_document(files[path])
        if meta.get("status") != "published":
            continue
        doc_id = meta.get("id") or path.rsplit("/", 1)[-1][:-3]
        version = int(meta.get("version") or 1)
        if doc_id in latest and latest[doc_id]["version"] >= version:
            continue
        latest[doc_id] = {"id": doc_id, "title": redact(meta.get("title") or doc_id), "version": version,
                          "audience": meta.get("audience") or "internal", "status": "published", "text": redact(body)}
    return [latest[key] for key in sorted(latest)]
