"""Search over the chunks.

Ticket: a long page that repeats the word "server" outranks the one page about the expired certificate,
and questions about things we do not document still get three "sources".
"""
import re

from supportbot import access

STOPWORDS = {"a", "an", "and", "are", "can", "do", "does", "for", "how", "i", "in", "is", "it", "my", "of", "on",
             "or", "the", "to", "what", "who", "you", "your", "many", "have"}


def tokenize(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words]
    return [w for w in words if w not in STOPWORDS]


class Index:
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def search(self, query, k=3, min_score=1.0, audience="public"):
        """Up to k chunks this audience may see, best first; nothing that scores below min_score.

        Rank with BM25: rare words count more (idf), repeats count less and less, long chunks are not favoured.
        Ties are ordered by chunk_id. Each hit is a copy of the chunk with a "score".
        """
        hits = []
        for chunk in access.visible(self.chunks, audience):
            doc = tokenize(f"{chunk['title']} {chunk['heading']} {chunk['text']}")
            score = sum(doc.count(term) for term in set(tokenize(query)))
            hits.append(dict(chunk, score=score))
        hits.sort(key=lambda h: -h["score"])
        return hits[:k]
