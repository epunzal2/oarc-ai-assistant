"""Retriever and vector-store factories for runtime and index-building scripts."""

import os
import re
import math
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from qdrant_client.http.models import Distance, VectorParams

from src.rag.config import EMBEDDING_MODEL, QDRANT_HOST, QDRANT_PORT, QDRANT_COLLECTION_NAME
from src.rag.logger import get_logger
from src.rag.source_metadata import infer_source_metadata_from_path, stable_content_hash
from src.rag.knowledge_profile import (
    VERSIONED_PROFILES, corpus_profile, section_chunks, validate_index_manifest,
)

logger = get_logger(__name__)
_RAW_TOKEN_RE = re.compile(r"[a-z0-9_./-]+")


@dataclass
class KeywordDocument:
    """Minimal document shape used by the lightweight keyword retriever."""

    page_content: str
    metadata: dict


class KeywordRetriever:
    """In-process inverted-index BM25 retriever for keyword and hybrid modes.

    Scores and ranking are identical to tokenizing each document's full text
    (``_document_text``), but term counts and substring token sets are cached per
    distinct metadata value and queried through inverted posting lists rather than
    scanning all ~25k chunks per request.
    """

    def __init__(self, documents, *, k=4):
        self.documents = documents
        self.k = k
        count_cache: dict[str, dict[str, int]] = {}
        meta_str_docs: dict[str, list[int]] = defaultdict(list)
        postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        page_raw_postings: dict[str, list[int]] = defaultdict(list)
        doc_lengths: list[int] = []

        for index, doc in enumerate(documents):
            page = str(getattr(doc, "page_content", ""))
            page_counts = _term_counts(page)
            for token in _raw_tokens(page):
                page_raw_postings[token].append(index)

            total_counts = dict(page_counts)
            doc_len = sum(page_counts.values())
            seen_meta: set[str] = set()
            for raw_value in getattr(doc, "metadata", {}).values():
                value = str(raw_value)
                counts = count_cache.get(value)
                if counts is None:
                    counts = count_cache[value] = _term_counts(value)
                for token, count in counts.items():
                    total_counts[token] = total_counts.get(token, 0) + count
                    doc_len += count
                if value not in seen_meta:
                    seen_meta.add(value)
                    meta_str_docs[value].append(index)

            doc_lengths.append(doc_len)
            for token, tf in total_counts.items():
                postings[token].append((index, tf))

        meta_raw_sets: dict[str, set[int]] = defaultdict(set)
        for value, doc_indices in meta_str_docs.items():
            for token in _raw_tokens(value):
                meta_raw_sets[token].update(doc_indices)

        total_docs = len(documents)
        self._doc_lengths = doc_lengths
        self._avgdl = sum(doc_lengths) / total_docs if total_docs else 0.0
        k1 = 1.5
        b = 0.75
        avgdl_safe = max(self._avgdl, 1.0)
        self._norm_denoms = [k1 * (1 - b + b * dl / avgdl_safe) for dl in doc_lengths]
        self._postings = dict(postings)
        self._idf = {
            token: math.log(1 + (total_docs - len(doc_list) + 0.5) / (len(doc_list) + 0.5))
            for token, doc_list in postings.items()
        }
        self._meta_raw_postings = {
            token: tuple(indices) for token, indices in meta_raw_sets.items()
        }
        self._page_raw_postings = {
            token: tuple(indices) for token, indices in page_raw_postings.items()
        }
        self._meta_vocab = tuple(self._meta_raw_postings.keys())
        self._page_vocab = tuple(self._page_raw_postings.keys())
        self._doc_source_groups = tuple(
            str((getattr(doc, "metadata", {}) or {}).get("source_group") or "")
            for doc in documents
        )

    def invoke(self, query, *, source_group: str | None = None, k: int | None = None):
        query_terms = _terms(query)
        unique_terms = list(dict.fromkeys(query_terms))
        if not unique_terms:
            return []

        scores: dict[int, float] = defaultdict(float)
        postings = self._postings
        idf_map = self._idf
        norm_denoms = self._norm_denoms
        meta_raw_postings = self._meta_raw_postings
        page_raw_postings = self._page_raw_postings
        meta_vocab = self._meta_vocab
        page_vocab = self._page_vocab

        for term in unique_terms:
            idf = idf_map.get(term)
            if idf:
                for index, tf in postings[term]:
                    scores[index] += idf * (tf * 2.5) / (tf + norm_denoms[index])

            meta_hits: set[int] = set()
            for token in meta_vocab:
                if term in token:
                    meta_hits.update(meta_raw_postings[token])
            for index in meta_hits:
                scores[index] += 0.5

            if len(term) > 8:
                long_hits = set(meta_hits)
                for token in page_vocab:
                    if term in token:
                        long_hits.update(page_raw_postings[token])
                for index in long_hits:
                    scores[index] += 1.0

        items = scores.items()
        if source_group is not None:
            groups = self._doc_source_groups
            items = ((index, score) for index, score in items if groups[index] == source_group)
        ranked = sorted(items, key=lambda item: (-item[1], item[0]))
        limit = self.k if k is None else k
        return [self.documents[index] for index, _ in ranked[:limit]]

    def get_relevant_documents(self, query):
        return self.invoke(query)

    def __call__(self, query):
        return self.invoke(query)


def _raw_tokens(text):
    """Extract unique lowercased `[a-z0-9_./-]+` tokens of length > 2 (including stopwords)."""
    return {token for token in _RAW_TOKEN_RE.findall(text.lower()) if len(token) > 2}


def _term_counts(text):
    counts = {}
    for term in _terms(text):
        counts[term] = counts.get(term, 0) + 1
    return counts


def get_embedding_model():
    """Load the configured Hugging Face embedding model."""

    logger.info(f"Loading embedding model: {EMBEDDING_MODEL}")
    model_kwargs = {}
    if os.environ.get("EMBEDDING_MODEL_REVISION"):
        model_kwargs["revision"] = os.environ["EMBEDDING_MODEL_REVISION"]
    embedding_device = os.environ.get("EMBEDDING_DEVICE")
    if embedding_device:
        model_kwargs["device"] = embedding_device
    from langchain_huggingface import HuggingFaceEmbeddings

    embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL, model_kwargs=model_kwargs)
    return embeddings


def get_keyword_retriever(paths=None, *, k=4):
    """Build a keyword retriever from Markdown corpus paths.

    Raw ServiceNow task JSON is intentionally ignored here; approved ServiceNow
    content should be prepared to JSONL and loaded through `data_loader.py`.
    """

    if corpus_profile() in VERSIONED_PROFILES:
        from src.rag.data_loader import load_markdown_documents

        embeddings = get_embedding_model()
        return KeywordRetriever(section_chunks(
            load_markdown_documents(), embeddings._client.tokenizer,
            embeddings._client.max_seq_length,
        ), k=k)
    raw_paths = paths or os.environ.get(
        "KEYWORD_CORPUS_PATHS",
        os.environ.get("DATA_PATH", "docs/google_sites_guide:docs/slurm-23.02.7/markdown"),
    )
    if isinstance(raw_paths, (list, tuple, set)):
        corpus_paths = [Path(item) for item in raw_paths if item]
    else:
        corpus_paths = [Path(item) for item in str(raw_paths).split(":") if item]
    documents = []
    for corpus_path in corpus_paths:
        if "servicenow" in corpus_path.parts:
            raise ValueError("The prohibited ServiceNow directory must not be accessed")
        if not corpus_path.exists():
            continue
        from src.rag.data_loader import _markdown_paths

        for path in _markdown_paths(corpus_path):
            if _is_blocked_path(path):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            documents.extend(_chunk_keyword_document(path, text))
    logger.info("Loaded %s keyword corpus chunks.", len(documents))
    return KeywordRetriever(documents, k=k)


def get_docstore_keyword_retriever(retriever, *, k=4):
    """Build a keyword retriever from documents already embedded in a vector store."""

    vector_store = getattr(retriever, "vectorstore", None)
    docstore = getattr(vector_store, "docstore", None)
    doc_dict = getattr(docstore, "_dict", None)
    if not isinstance(doc_dict, dict):
        return None
    documents = [
        doc
        for doc in doc_dict.values()
        if hasattr(doc, "page_content") and hasattr(doc, "metadata")
    ]
    if not documents:
        return None
    logger.info("Loaded %s keyword fallback chunks from vector-store docstore.", len(documents))
    return KeywordRetriever(documents, k=k)


def _chunk_keyword_document(path, text, *, chunk_chars=1400, overlap=200):
    """Split one Markdown file into overlapping keyword-searchable chunks."""

    normalized = "\n".join(line.rstrip() for line in text.splitlines())
    chunks = []
    start = 0
    index = 0
    while start < len(normalized):
        chunk = normalized[start : start + chunk_chars].strip()
        if chunk:
            chunks.append(
                KeywordDocument(
                    page_content=chunk,
                    metadata={
                        "source": str(path),
                        "title": path.stem.replace("-", " ").replace("_", " ").title(),
                        "chunk_id": f"{path}:{index}",
                        "content_hash": stable_content_hash(chunk),
                        **infer_source_metadata_from_path(path, content=chunk),
                    },
                )
            )
        index += 1
        start += max(1, chunk_chars - overlap)
    return chunks


def _terms(text):
    stopwords = {
        "what",
        "does",
        "mean",
        "slurm",
        "oarc",
        "amarel",
        "guide",
        "once",
        "ready",
        "command",
    }
    return [
        term
        for term in re.findall(r"[a-z0-9_./-]+", str(text).lower())
        if len(term) > 2 and term not in stopwords
    ]


def _is_blocked_path(path):
    """Prevent raw ServiceNow task JSON from entering keyword retrieval."""

    parts = {part.lower() for part in path.parts}
    return "servicenow" in parts and path.name.startswith("task") and path.suffix == ".json"

def get_vector_store(embeddings, vector_store_type="qdrant", documents=None):
    """Create or connect to the requested vector-store backend."""

    if vector_store_type == "qdrant":
        from langchain_community.vectorstores import Qdrant
        from qdrant_client import QdrantClient

        logger.info(f"Connecting to Qdrant at {QDRANT_HOST}:{QDRANT_PORT}")
        client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)

        # Get the embedding dimension by embedding a dummy text
        dummy_embedding = embeddings.embed_query("test")
        embedding_dim = len(dummy_embedding)
        logger.info(f"Deduced embedding dimension: {embedding_dim}")

        # Check if the collection exists
        try:
            client.get_collection(collection_name=QDRANT_COLLECTION_NAME)
            logger.info(f"Collection '{QDRANT_COLLECTION_NAME}' already exists.")
        except Exception:
            logger.info(f"Collection '{QDRANT_COLLECTION_NAME}' not found. Creating new collection.")
            client.recreate_collection(
                collection_name=QDRANT_COLLECTION_NAME,
                vectors_config=VectorParams(size=embedding_dim, distance=Distance.COSINE),
            )
            logger.info(f"Collection '{QDRANT_COLLECTION_NAME}' created successfully.")

        vector_store = Qdrant(
            client=client,
            collection_name=QDRANT_COLLECTION_NAME,
            embeddings=embeddings,
        )
        logger.info(f"Connected to Qdrant collection: {QDRANT_COLLECTION_NAME}")
        return vector_store
    
    elif vector_store_type == "faiss":
        if documents is None:
            raise ValueError("Documents must be provided for in-memory vector store.")
        from langchain_community.vectorstores import FAISS

        logger.info("Creating in-memory FAISS vector store.")
        return FAISS.from_documents(documents, embeddings)

def load_faiss_index(persist_dir, embedding_model, *, k=None):
    """Load a persisted FAISS index and expose it as a retriever."""

    from langchain_community.vectorstores import FAISS

    if corpus_profile() in VERSIONED_PROFILES:
        manifest = validate_index_manifest(Path(persist_dir), EMBEDDING_MODEL)
        expected_revision = manifest.get("embedding_revision")
        actual_revision = getattr(embedding_model._client[0].auto_model.config, "_commit_hash", None)
        if expected_revision and expected_revision != actual_revision:
            raise ValueError("Runtime embedding revision does not match the index")
    logger.info(f"Loading FAISS index from '{persist_dir}'...")
    vector_store = FAISS.load_local(persist_dir, embedding_model, allow_dangerous_deserialization=True)
    logger.info("FAISS index loaded successfully.")
    search_kwargs = {"k": k} if k else None
    return vector_store.as_retriever(search_kwargs=search_kwargs) if search_kwargs else vector_store.as_retriever()

def add_documents_to_store(vector_store, documents, vector_store_type="qdrant"):
    """Add documents to mutable vector-store backends."""

    if vector_store_type == "qdrant":
        logger.info(f"Adding {len(documents)} documents to the vector store.")
        vector_store.add_documents(documents)
        logger.info("Successfully added documents to the vector store.")


def _document_text(doc):
    metadata_text = " ".join(str(value) for value in getattr(doc, "metadata", {}).values())
    return f"{getattr(doc, 'page_content', '')} {metadata_text}"
