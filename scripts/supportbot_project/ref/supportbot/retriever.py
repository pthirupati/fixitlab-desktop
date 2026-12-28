"""BM25 search over the chunks."""
import math
import re

from supportbot import access

STOPWORDS = {"a", "an", "and", "are", "can", "do", "does", "for", "how", "i", "in", "is", "it", "my", "of", "on",
             "or", "the", "to", "what", "who", "you", "your", "many", "have"}
K1, B = 1.5, 0.75


def tokenize(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words]
    return [w for w in words if w not in STOPWORDS]


class Index:
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def search(self, query, k=3, min_score=1.0, audience="public"):
        """Up to k chunks this audience may see, best first; nothing that scores below min_score."""
        pool = access.visible(self.chunks, audience)
        if not pool:
            return []
        docs = [tokenize(f"{c['title']} {c['heading']} {c['text']}") for c in pool]
        average = sum(len(d) for d in docs) / len(docs) or 1
        hits = []
        for chunk, doc in zip(pool, docs):
            score = 0.0
            for term in set(tokenize(query)):
                tf = doc.count(term)
                if not tf:
                    continue
                df = sum(1 for other in docs if term in other)
                idf = math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
                score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * len(doc) / average))
            if score > 0 and score >= min_score:
                hits.append(dict(chunk, score=score))
        hits.sort(key=lambda h: (-h["score"], h["chunk_id"]))
        return hits[:k]
