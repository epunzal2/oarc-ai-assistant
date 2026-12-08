"""KeywordRetriever must score exactly like naive per-document tokenization while
sharing work across chunks that carry the same parent_text."""

import math
from dataclasses import dataclass

from src.rag import vector_store
from src.rag.vector_store import KeywordRetriever, _document_text, _terms


@dataclass
class Doc:
    page_content: str
    metadata: dict


def _naive_ranking(documents, query, k):
    """Reference: the pre-cache implementation (tokenize each full document text)."""
    tokenized = [_terms(_document_text(doc)) for doc in documents]
    avgdl = sum(len(t) for t in tokenized) / len(tokenized)
    df = {}
    for tokens in tokenized:
        for token in set(tokens):
            df[token] = df.get(token, 0) + 1
    idf = {t: math.log(1 + (len(tokenized) - f + 0.5) / (f + 0.5)) for t, f in df.items()}
    query_terms = _terms(query)
    scored = []
    for doc, tokens in zip(documents, tokenized):
        score = 0.0
        if query_terms and tokens:
            tf_all = {}
            for term in tokens:
                tf_all[term] = tf_all.get(term, 0) + 1
            for term in set(query_terms):
                tf = tf_all.get(term, 0)
                if tf:
                    denom = tf + 1.5 * (1 - 0.75 + 0.75 * len(tokens) / max(avgdl, 1.0))
                    score += idf.get(term, 0.0) * (tf * 2.5) / denom
        metadata_text = " ".join(str(v) for v in doc.metadata.values()).lower()
        for term in set(query_terms):
            if term in metadata_text:
                score += 0.5
            if len(term) > 8 and term in _document_text(doc).lower():
                score += 1.0
        if score:
            scored.append((score, doc))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [doc for _, doc in scored[:k]]


def _corpus():
    parent_a = "Request GPUs with sbatch --gres=gpu:1 on the gpu partition. " * 40
    parent_b = "Snapshots of /projects live under .snapshot directories. Restoration " * 30
    docs = []
    for i in range(12):
        parent = parent_a if i % 2 else parent_b
        docs.append(Doc(f"Chunk {i} about partition limits and snapshot policy {i}",
                        {"source": f"docs/x/{i % 3}.md", "parent_text": parent, "trust_tier": "local",
                         "chunk_id": f"c{i}", "example_only": i % 4 == 0}))
    docs.append(Doc("", {}))
    return docs


def test_rankings_match_naive_tokenization():
    docs = _corpus()
    retriever = KeywordRetriever(docs, k=len(docs))
    for query in ["How do I request a GPU with sbatch?", "Where are /projects snapshots restoration",
                  "partition", "", "zzz-unknown-term", "snapshot directories restoration policy"]:
        assert retriever.invoke(query) == _naive_ranking(docs, query, len(docs)), query


def test_shared_parent_text_is_tokenized_once(monkeypatch):
    docs = _corpus()
    calls = []
    real_terms = vector_store._terms
    monkeypatch.setattr(vector_store, "_terms", lambda text: calls.append(len(text)) or real_terms(text))
    KeywordRetriever(docs, k=4)
    big_calls = [n for n in calls if n > 1000]
    assert len(big_calls) == 2  # one per distinct parent_text, not one per chunk
