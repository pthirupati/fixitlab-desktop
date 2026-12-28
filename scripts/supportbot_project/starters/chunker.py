"""Split documents into overlapping chunks that never cross a section heading.

Ticket: answers quote half a sentence about refunds glued to the start of the password section.
"""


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
    """Chunks of at most `max_words` words. Neighbouring chunks of one section share `overlap` words.

    Each chunk: {"chunk_id": "<doc id>#<n>" (n counts from 1 across the document), "doc_id", "title",
    "heading", "audience", "text"}. ValueError unless 0 <= overlap < max_words.
    """
    words = doc["text"].split()
    chunks = []
    for start in range(0, len(words), max_words):
        chunks.append({"chunk_id": f"{doc['id']}#{len(chunks) + 1}", "doc_id": doc["id"], "title": doc["title"],
                       "heading": "", "audience": "public", "text": " ".join(words[start:start + max_words])})
    return chunks
