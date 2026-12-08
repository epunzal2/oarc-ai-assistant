"""Embedding bake-off batch runner.

The runner executes the Phase 3c embedding evaluation sweep by iterating over
embedding models, chunking parameters, and retrieval settings. For each run it
collects retrieval and generation metrics and persists structured outputs for
later analysis.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import hashlib
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml
from langchain_core.documents import Document
from langchain_text_splitters import TokenTextSplitter, RecursiveCharacterTextSplitter
from langchain_community.document_loaders import DirectoryLoader
from langchain_community.vectorstores import FAISS
from langchain_community.vectorstores.utils import DistanceStrategy

from src.evaluation.llm_judge import LLMJudge
from src.evaluation.model_provider import (
    ModelNotFoundError,
    ModelNotReadyError,
    get_llm_model_path,
    load_embedding_from_spec,
)
from src.rag import mlflow_tracker
from src.rag.data_loader import load_servicenow_documents
from src.rag.llm_provider import get_llm_provider
from src.rag.logger import get_logger
from src.rag.rag_pipeline import create_rag_chain

logger = get_logger(__name__)


@dataclass
class QueryExample:
    """Gold query example loaded from JSONL."""

    query_id: str
    text: str


@dataclass
class Answer:
    """Gold answer keyed by query ID."""

    query_id: str
    text: str


def load_jsonl(path: str) -> List[Dict[str, Any]]:
    """Load newline-delimited JSON records."""

    with open(path, "r") as handle:
        return [json.loads(line) for line in handle]


def load_queries(path: str) -> List[QueryExample]:
    """Load query examples from the gold dataset."""

    return [QueryExample(query_id=entry["id"], text=entry["text"]) for entry in load_jsonl(path)]


def load_answers(path: str) -> Dict[str, Answer]:
    """Load answers keyed by query ID for judge/evaluator inputs."""

    answers = {}
    for entry in load_jsonl(path):
        answers[entry["id"]] = Answer(query_id=entry["id"], text=entry["text"])
    return answers


def load_qrels(path: str) -> Dict[str, List[str]]:
    """Load positive qrels from a TREC-style whitespace-delimited file."""

    mapping: Dict[str, List[str]] = {}
    with open(path, "r") as handle:
        for line in handle:
            query_id, _, doc_id, relevance = line.strip().split()
            if int(relevance) <= 0:
                continue
            mapping.setdefault(query_id, []).append(doc_id)
    return mapping


def load_corpus(markdown_dir: str, servicenow_jsonl: str | None) -> List[Document]:
    """Load the evaluation corpus from Markdown plus optional prepared ServiceNow JSONL."""

    loader = DirectoryLoader(markdown_dir, glob="**/*.md", show_progress=True)
    documents = loader.load()
    if servicenow_jsonl:
        documents.extend(load_servicenow_documents(servicenow_jsonl))
    logger.info("Loaded %s source documents for evaluation", len(documents))
    return documents


def _doc_key(md: Dict[str, Any]) -> str:
    return (
        md.get("source")
        or md.get("id")
        or md.get("document_id")
        or md.get("sys_id")
        or "__unknown__"
    )


def _rel_source_path(path: str) -> str:
    if not path:
        return ""
    # Normalize to a path that sorts stably across machines
    marker = "/docs/"
    idx = path.find(marker)
    return path[idx + len(marker) :] if idx >= 0 else path


def build_doc_id_map(documents: Iterable[Document]) -> Tuple[Dict[str, str], List[Dict[str, Any]]]:
    """Create a stable mapping from source documents to docN IDs.

    - Markdown docs (with a '.md' source) are numbered first, sorted by relative path.
    - All other docs (e.g., ServiceNow) are numbered after, in a deterministic order.
    Returns the key->docN mapping and a list of records for persistence.
    """
    docs_list = list(documents)
    markdown: List[Tuple[str, Dict[str, Any]]] = []
    others: List[Tuple[str, Dict[str, Any]]] = []
    for d in docs_list:
        md = dict(getattr(d, "metadata", {}) or {})
        key = _doc_key(md)
        src = md.get("source", "")
        if isinstance(src, str) and src.endswith(".md"):
            markdown.append((key, md))
        else:
            others.append((key, md))

    markdown.sort(key=lambda km: _rel_source_path(km[1].get("source", "")))
    # For non-markdown, sort by best-effort stable keys
    def sort_other(km: Tuple[str, Dict[str, Any]]):
        md = km[1]
        return (
            md.get("id")
            or md.get("document_id")
            or md.get("sys_id")
            or _rel_source_path(md.get("source", ""))
            or km[0]
        )

    others.sort(key=sort_other)

    mapping: Dict[str, str] = {}
    records: List[Dict[str, Any]] = []
    counter = 1
    for key, md in markdown + others:
        if key in mapping:
            continue
        doc_id = f"doc{counter}"
        mapping[key] = doc_id
        records.append(
            {
                "doc_id": doc_id,
                "source": md.get("source") or md.get("id") or md.get("document_id") or "",
                "type": "markdown" if (md.get("source", "").endswith(".md")) else "other",
            }
        )
        counter += 1

    return mapping, records


def chunk_documents(
    documents: Iterable[Document],
    chunk_size: int,
    chunk_overlap: int,
    key_to_docid: Dict[str, str] | None = None,
) -> List[Document]:
    """Split corpus documents and assign qrels-compatible parent doc IDs."""

    # Ensure list realization for stable ordering
    docs_list = list(documents)
    try:
        splitter = TokenTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            encoding_name="cl100k_base",
        )
    except ImportError:
        # Fallback if tiktoken is not installed
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )

    # Split while preserving each document's metadata
    chunks = splitter.split_documents(docs_list)

    # Build or use stable per-document ID mapping to align with qrels-style IDs (doc1..docN)
    if key_to_docid is None:
        key_to_docid, _ = build_doc_id_map(docs_list)

    # Assign chunk_id based on parent document key so all chunks of a document share the same id
    for chunk in chunks:
        chunk.metadata = dict(chunk.metadata)
        key = _doc_key(chunk.metadata)
        chunk.metadata["chunk_id"] = key_to_docid[key]

    logger.info("Created %s chunks (chunk_size=%s, overlap=%s)", len(chunks), chunk_size, chunk_overlap)
    return chunks


def build_vector_store(chunks: List[Document], embedding_model) -> FAISS:
    """Build an in-memory FAISS index for one evaluation sweep run."""

    return FAISS.from_documents(
        chunks,
        embedding_model,
        distance_strategy=DistanceStrategy.COSINE,
    )


def sanitize_name(name: str) -> str:
    """Normalize a model/config name for filesystem-safe run IDs."""

    return name.replace("/", "_").replace(" ", "-")


def recall_at_k(retrieved: List[str], relevant: List[str], k: int) -> float:
    """Compute document-level recall at k after deduplicating retrieved IDs."""

    if not relevant:
        return 0.0
    relevant_set = set(relevant)
    # Deduplicate retrieved IDs in order; consider only first occurrence of each doc
    seen = set()
    unique_retrieved: List[str] = []
    for doc_id in retrieved:
        if doc_id in seen:
            continue
        seen.add(doc_id)
        unique_retrieved.append(doc_id)
    retrieved_k = unique_retrieved[:k]
    hits = sum(1 for doc_id in retrieved_k if doc_id in relevant_set)
    return hits / len(relevant_set)


def ndcg_at_k(retrieved: List[str], relevant: List[str], k: int) -> float:
    """Compute binary nDCG at k after deduplicating retrieved IDs."""

    # Deduplicate retrieved IDs in order
    seen = set()
    unique_retrieved: List[str] = []
    for doc_id in retrieved:
        if doc_id in seen:
            continue
        seen.add(doc_id)
        unique_retrieved.append(doc_id)
    retrieved_k = unique_retrieved[:k]
    if not retrieved_k or not relevant:
        return 0.0

    dcg = 0.0
    for idx, doc_id in enumerate(retrieved_k):
        rel = 1 if doc_id in relevant else 0
        if rel:
            dcg += (2**rel - 1) / math.log2(idx + 2)

    ideal_hits = min(len(relevant), k)
    if ideal_hits == 0:
        return 0.0
    idcg = sum((2**1 - 1) / math.log2(i + 2) for i in range(ideal_hits))
    if idcg == 0:
        return 0.0
    return dcg / idcg


class BatchRunner:
    """Execute a configured embedding/retrieval/generation evaluation sweep."""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        dataset_cfg = config["dataset"]
        self.queries = load_queries(dataset_cfg["queries_path"])
        self.answers = load_answers(dataset_cfg["answers_path"])
        self.qrels = load_qrels(dataset_cfg["qrels_path"])
        self.corpus = load_corpus(
            dataset_cfg["document_source"]["markdown_dir"],
            dataset_cfg["document_source"].get("servicenow_jsonl"),
        )
        # Build a deterministic doc-id mapping and persist it for verification
        self.key_to_docid, doc_id_records = build_doc_id_map(self.corpus)
        self.doc_id_records = doc_id_records
        try:
            md_count = sum(1 for r in doc_id_records if r.get("type") == "markdown")
            other_count = sum(1 for r in doc_id_records if r.get("type") != "markdown")
            logger.info("Doc ID mapping built: %s markdown, %s other", md_count, other_count)
        except Exception:
            pass
        self.corpus_hash = self._hash_json(doc_id_records)
        runtime_cfg = config.get("runtime", {})

        max_queries = runtime_cfg.get("max_queries")
        if max_queries is not None and max_queries > 0:
            original_count = len(self.queries)
            self.queries = self.queries[:max_queries]
            logger.info(
                "Limiting queries from %s to %s for this run", original_count, len(self.queries)
            )

        self.persist_responses = runtime_cfg.get("persist_responses", True)

        self.output_dir = config["experiment"]["output_dir"]
        self.per_run_metrics_path = os.path.join(
            self.output_dir, config["experiment"]["per_run_metrics_file"]
        )
        self.summary_path = os.path.join(
            self.output_dir, config["experiment"]["summary_file"]
        )
        self.detailed_dir = os.path.join(
            self.output_dir, config["experiment"].get("detailed_results_dir", "runs")
        )
        self.retrieval_k = config["frozen"]["metrics"]["retrieval_k"]
        self.generator_config = config["frozen"]["generator"]
        self.judge_config = config["judge"]
        self._generator_llm = None
        self._judge = None
        self.provider_name = self.generator_config.get("provider", "unknown")
        self.model_name = self.generator_config.get("llm_name", "unknown")
        index_config = config.get("frozen", {}).get("index", {})
        self.index_version = self._hash_json(index_config)
        template_path = self.generator_config.get("chat_template")
        self.prompt_template_path = Path(template_path) if template_path else None
        self.prompt_version = self._compute_prompt_version(self.prompt_template_path)

        os.makedirs(self.output_dir, exist_ok=True)
        os.makedirs(self.detailed_dir, exist_ok=True)
        # Persist doc-id map for external validation
        try:
            with open(os.path.join(self.output_dir, "doc_id_map.json"), "w") as _map:
                json.dump(doc_id_records, _map, indent=2)
        except Exception:
            logger.exception("Failed to persist doc_id_map.json")

    def _get_generator_llm(self):
        if self._generator_llm is not None:
            return self._generator_llm
        provider_name = self.generator_config["provider"]
        model_path = get_llm_model_path(self.generator_config["llm_name"])
        temperature = self.generator_config.get("temperature", 0.0)
        max_new_tokens = self.generator_config.get("max_new_tokens", 256)
        # Increase context window to accommodate retrieved context + prompt + generation
        n_ctx = self.generator_config.get("n_ctx", 4096)
        n_batch = self.generator_config.get("n_batch", 512)
        chat_format = self.generator_config.get("chat_format")
        chat_template = self.generator_config.get("chat_template")
        if chat_template and os.path.exists(chat_template):
            with open(chat_template, "r") as _ct:
                chat_template = _ct.read()
        self._generator_llm = get_llm_provider(
            provider_name,
            model_path=model_path,
            temperature=temperature,
            max_tokens=max_new_tokens,
            n_ctx=n_ctx,
            n_batch=n_batch,
            chat_format=chat_format,
            chat_template=chat_template,
        ).get_llm()
        return self._generator_llm

    def _get_judge(self) -> LLMJudge:
        if self._judge is not None:
            return self._judge
        provider = get_llm_provider(
            self.judge_config["provider"],
            model_path=get_llm_model_path(self.judge_config["llm_name"]),
            temperature=0.0,
            max_tokens=256,
            n_ctx=self.judge_config.get("n_ctx", 4096),
            n_batch=self.judge_config.get("n_batch", 512),
            chat_format=self.judge_config.get("chat_format"),
            chat_template=(
                open(self.judge_config["chat_template"], "r").read()
                if self.judge_config.get("chat_template") and os.path.exists(self.judge_config["chat_template"]) else self.judge_config.get("chat_template")
            ),
        )
        self._judge = LLMJudge(self.judge_config, provider)
        return self._judge

    def iter_runs(self):
        sweep_cfg = self.config["sweeps"]
        for embedding_spec, chunk_size, chunk_overlap, top_k in itertools.product(
            sweep_cfg["embedding_models"],
            sweep_cfg["chunk_size"],
            sweep_cfg["chunk_overlap"],
            sweep_cfg["top_k"],
        ):
            yield embedding_spec, chunk_size, chunk_overlap, top_k

    def run(self) -> Dict[str, Any]:
        logger.info("Starting embedding bake-off sweep")
        per_run_summary = []
        experiment_name = self.config["experiment"].get("name", "embedding_sweep")
        parent_tags = {
            "run_type": "evaluation",
            "provider": self.provider_name,
            "model": self.model_name,
            "index_version": self.index_version,
            "prompt_version": self.prompt_version,
            "corpus_hash": self.corpus_hash,
        }
        with mlflow_tracker.start_run(run_name=experiment_name, tags=parent_tags):
            mlflow_tracker.log_params(
                {
                    "total_queries": len(self.queries),
                    "persist_responses": self.persist_responses,
                    "doc_count": len(self.corpus),
                    "experiment_name": experiment_name,
                }
            )
            for embedding_spec, chunk_size, chunk_overlap, top_k in self.iter_runs():
                per_run_summary.append(
                    self._run_single(embedding_spec, chunk_size, chunk_overlap, top_k)
                )
            # Each completed run has its own checkpoint. Keep previous sweep summaries
            # intact if a resume encounters an incompatible checkpoint.
            with open(self.per_run_metrics_path, "w") as metrics_stream:
                for run_result in per_run_summary:
                    metrics_stream.write(json.dumps(run_result) + "\n")

            best = sorted(
                (row for row in per_run_summary if row["status"] == "completed"),
                key=lambda x: (
                    x["metrics"]["recall@10"],
                    x["metrics"]["ndcg@10"],
                    -1 if x["metrics"]["faithfulness"] is None else x["metrics"]["faithfulness"],
                ),
                reverse=True,
            )
            summary = {
                "total_runs": len(per_run_summary),
                "best_run_id": best[0]["run_id"] if best else None,
                "runs": per_run_summary,
            }
            with open(self.summary_path, "w") as summary_stream:
                json.dump(summary, summary_stream, indent=2)
            mlflow_tracker.log_dict(summary, "summary_metrics.json")
            mlflow_tracker.log_jsonl(self.doc_id_records, "corpus/doc_id_map.jsonl")
        logger.info("Sweep complete. Results written to %s", self.summary_path)
        return summary

    def _run_single(
        self,
        embedding_spec: Dict[str, Any],
        chunk_size: int,
        chunk_overlap: int,
        top_k: int,
    ) -> Dict[str, Any]:
        run_id = f"{sanitize_name(embedding_spec['name'])}_cs{chunk_size}_co{chunk_overlap}_k{top_k}"
        retriever_version = self._retriever_version(embedding_spec, chunk_size, chunk_overlap, top_k)
        run_tags = {
            "run_type": "evaluation",
            "provider": self.provider_name,
            "model": self.model_name,
            "index_version": self.index_version,
            "prompt_version": self.prompt_version,
            "retriever_version": retriever_version,
            "corpus_hash": self.corpus_hash,
        }
        # Optional resume: if metrics exist and resume=true, load and return cached result
        try:
            if self.config.get("runtime", {}).get("resume", False):
                run_dir = os.path.join(self.detailed_dir, run_id)
                metrics_fp = os.path.join(run_dir, "metrics.json")
                if os.path.exists(metrics_fp):
                    with open(metrics_fp, "r") as fh:
                        cached = json.load(fh)
                    if "judged_count" in cached.get("metrics", {}):
                        logger.info("Resuming: skipping existing run %s", run_id)
                        return cached
                    raise ValueError("Legacy judge metrics found. Select a fresh output_dir.")
        except (OSError, json.JSONDecodeError):
            pass
        logger.info("Running configuration %s", run_id)

        mlflow_params = {
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "top_k": top_k,
            "retrieval_k": self.retrieval_k,
            "embedding_name": embedding_spec.get("name"),
            "retriever_version": retriever_version,
        }

        try:
            embedding_model = load_embedding_from_spec(embedding_spec)
        except (ModelNotFoundError, ModelNotReadyError) as exc:
            logger.error("Skipping %s: %s", run_id, exc)
            with mlflow_tracker.start_run(run_name=run_id, tags=run_tags, nested=True):
                mlflow_tracker.log_params({**mlflow_params, "status": "skipped"})
                mlflow_tracker.log_params({"skip_reason": str(exc)})
            return {
                "run_id": run_id,
                "status": "skipped",
                "reason": str(exc),
            }

        chunks = chunk_documents(
            self.corpus,
            chunk_size,
            chunk_overlap,
            key_to_docid=self.key_to_docid,
        )
        vector_store = build_vector_store(chunks, embedding_model)
        retriever = vector_store.as_retriever(search_kwargs={"k": top_k})

        # Provide a strict token cap for RAG context to avoid n_ctx overflows in llama.cpp
        try:
            n_ctx = int(self.generator_config.get("n_ctx", 4096))
            max_new = int(self.generator_config.get("max_new_tokens", 256))
            margin = int(self.generator_config.get("n_ctx_margin", 768))  # allow YAML override
            allowed_tokens = max(512, n_ctx - max_new - margin)
            # Export for the RAG chain to honor a token cap when formatting context
            os.environ["RAG_MAX_CONTEXT_TOKENS"] = str(allowed_tokens)
        except Exception:
            pass

        rag_chain = create_rag_chain(
            llm=self._get_generator_llm(),
            retriever=retriever,
            max_context_chars=self._compute_max_context_chars(),
            include_generator_evidence=True,
        )

        try:
            judge = self._get_judge()
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            logger.warning("Judge unavailable for %s (%s)", run_id, type(exc).__name__)
            judge = None

        responses = []
        retrieval_scores: List[Tuple[str, List[str]]] = []
        judge_scores: List[int] = []

        for query in self.queries:
            result = rag_chain.invoke(query.text)
            context_docs: List[Document] = result.get("context", [])
            doc_ids = [doc.metadata.get("chunk_id") for doc in context_docs]
            answer = result.get("answer", "")
            ground_truth = self.answers.get(query.query_id)
            judge_score, judge_status = self._score_grounding(
                judge, query, answer, result.get("generator_evidence")
            )
            if judge_score is not None:
                judge_scores.append(judge_score)

            responses.append(
                {
                    "query_id": query.query_id,
                    "question": query.text,
                    "answer": answer,
                    "ground_truth": ground_truth.text if ground_truth else "",
                    "retrieved_doc_ids": doc_ids,
                    "judge_score": judge_score,
                    "judge_status": judge_status,
                }
            )
            retrieval_scores.append((query.query_id, doc_ids))

        metrics = self._compute_metrics(retrieval_scores, judge_scores)
        artifact_top_k = min(self.retrieval_k, mlflow_tracker.config.MLFLOW.artifact_top_k)
        sanitized_responses = mlflow_tracker.sanitize_records(
            responses,
            top_k=artifact_top_k,
            include_answer=True,
        )

        run_payload = {
            "run_id": run_id,
            "status": "completed",
            "configuration": {
                "embedding": embedding_spec,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
                "top_k": top_k,
            },
            "metrics": metrics,
        }

        run_dir = os.path.join(self.detailed_dir, run_id)
        os.makedirs(run_dir, exist_ok=True)

        if self.persist_responses:
            with open(os.path.join(run_dir, "responses.jsonl"), "w") as handle:
                for response in sanitized_responses:
                    handle.write(json.dumps(response) + "\n")

        with open(os.path.join(run_dir, "metrics.json"), "w") as handle:
            json.dump(run_payload, handle, indent=2)

        with mlflow_tracker.start_run(run_name=run_id, tags=run_tags, nested=True):
            mlflow_tracker.log_params(mlflow_params)
            mlflow_tracker.log_metrics(metrics)
            mlflow_tracker.log_jsonl(sanitized_responses, f"{run_id}/responses.jsonl")
            mlflow_tracker.log_dict(run_payload, f"{run_id}/metrics.json")
            mlflow_tracker.log_dict(
                self._build_retriever_artifact(embedding_spec, chunk_size, chunk_overlap, top_k),
                f"{run_id}/retriever_config.json",
            )
            if self.prompt_template_path and self.prompt_template_path.exists():
                try:
                    content = self.prompt_template_path.read_text(encoding="utf-8")
                    suffix = self.prompt_template_path.suffix.lstrip(".") or "txt"
                    mlflow_tracker.log_text(content, f"{run_id}/prompt_template.{suffix}")
                except Exception:
                    logger.debug("Failed to log prompt template for %s", run_id, exc_info=True)

        logger.info("Finished run %s", run_id)
        return run_payload

    @staticmethod
    def _score_grounding(
        judge: LLMJudge | None, query: QueryExample, answer: str, evidence: str | None,
    ) -> tuple[int | None, str]:
        """Return a verdict or a text-free status suitable for sanitized artifacts."""
        if judge is None:
            return None, "judge_unavailable"
        if not evidence or not evidence.strip():
            return None, "missing_evidence"
        if not answer or not answer.strip():
            return None, "missing_answer"
        try:
            score, _ = judge.evaluate_grounding(query.text, answer, evidence)
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            logger.warning("Judge failed for %s (%s)", query.query_id, type(exc).__name__)
            return None, "judge_error"
        return score, "scored" if score is not None else "invalid_score"

    def _compute_metrics(
        self,
        retrieval_scores: List[Tuple[str, List[str]]],
        judge_scores: List[int],
    ) -> Dict[str, Any]:
        recall_total = 0.0
        ndcg_total = 0.0
        for query_id, doc_ids in retrieval_scores:
            relevant = self.qrels.get(query_id, [])
            recall_total += recall_at_k(doc_ids, relevant, self.retrieval_k)
            ndcg_total += ndcg_at_k(doc_ids, relevant, self.retrieval_k)

        examples = len(retrieval_scores)
        mean_recall = recall_total / examples if examples else 0.0
        mean_ndcg = ndcg_total / examples if examples else 0.0

        judged = len(judge_scores)
        faithfulness_threshold = self.judge_config.get("faithfulness_threshold", 4)
        faithful = sum(1 for score in judge_scores if score >= faithfulness_threshold)
        hallucination_threshold = self.judge_config.get("hallucination_threshold", 2)
        hallucinations = sum(1 for score in judge_scores if score <= hallucination_threshold)

        return {
            "recall@10": round(mean_recall, 4),
            "ndcg@10": round(mean_ndcg, 4),
            "judged_count": judged,
            "unjudged_count": examples - judged,
            "faithfulness": round(faithful / judged, 4) if judged else None,
            "hallucination_rate": round(hallucinations / judged, 4) if judged else None,
            "mean_judge_score": round(sum(judge_scores) / judged, 4) if judged else None,
        }

    def _compute_max_context_chars(self) -> int:
        """Compute a conservative context cap in characters to prevent n_ctx overflow.

        Approximate 1 token ≈ 4 chars. Reserve margin for prompt and generation.
        """
        n_ctx = int(self.generator_config.get("n_ctx", 4096))
        max_new = int(self.generator_config.get("max_new_tokens", 256))
        margin = 512
        allowed_tokens = max(512, n_ctx - max_new - margin)
        # Cap to a reasonable upper bound
        allowed_tokens = max(512, min(allowed_tokens, n_ctx))
        return allowed_tokens * 4

    @staticmethod
    def _hash_json(payload: Any) -> str:
        try:
            serialized = json.dumps(payload, sort_keys=True, default=str)
        except (TypeError, ValueError):
            serialized = str(payload)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]

    def _compute_prompt_version(self, path: Optional[Path]) -> str:
        if not path:
            return "unknown"
        if not path.exists():
            return path.stem or "missing"
        try:
            data = path.read_text(encoding="utf-8")
        except Exception:
            return path.stem or "unreadable"
        digest = hashlib.sha256(data.encode("utf-8")).hexdigest()[:12]
        base = path.stem or "prompt"
        return f"{base}:{digest}"

    def _build_retriever_artifact(
        self,
        embedding_spec: Dict[str, Any],
        chunk_size: int,
        chunk_overlap: int,
        top_k: int,
    ) -> Dict[str, Any]:
        return {
            "embedding": embedding_spec,
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "top_k": top_k,
            "retrieval_k": self.retrieval_k,
        }

    def _retriever_version(
        self,
        embedding_spec: Dict[str, Any],
        chunk_size: int,
        chunk_overlap: int,
        top_k: int,
    ) -> str:
        payload = {
            "embedding": embedding_spec,
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "top_k": top_k,
        }
        return self._hash_json(payload)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the embedding bake-off evaluation sweep.")
    parser.add_argument(
        "--config",
        type=str,
        required=True,
        help="Path to the Phase 3c embedding bake-off configuration file.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    with open(args.config, "r") as handle:
        config = yaml.safe_load(handle)
    runner = BatchRunner(config)
    runner.run()


if __name__ == "__main__":
    main()
