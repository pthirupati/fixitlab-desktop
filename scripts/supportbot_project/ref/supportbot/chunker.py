"""Split documents into overlapping chunks that never cross a section heading."""


def split_sections(body):
    """[(heading, text)] for the `## ` sections; text before the first one has an empty heading."""
    sections, heading, lines = [], "", []
    for line in body.splitlines():
        if line.startswith("## "):
            sections.append((heading, "\n".join(lines).strip()))
            heading, lines = line[3:].strip(), []
        elif not line.startswith("# "):
            lines.append(line)
    sections.append((heading, "\n".join(lines).strip()))
    return [(h, t) for h, t in sections if t]


def chunk_document(doc, max_words=60, overlap=12):
    """Chunks of at most `max_words` words; neighbours inside a section share `overlap` words."""
    if max_words <= 0 or not 0 <= overlap < max_words:
        raise ValueError("overlap must be at least 0 and smaller than max_words")
    chunks = []
    for heading, text in split_sections(doc["text"]):
        words, start = text.split(), 0
        while words:
            chunks.append({"chunk_id": f"{doc['id']}#{len(chunks) + 1}", "doc_id": doc["id"], "title": doc["title"],
                           "heading": heading, "audience": doc["audience"],
                           "text": " ".join(words[start:start + max_words])})
            if start + max_words >= len(words):
                break
            start += max_words - overlap
    return chunks
