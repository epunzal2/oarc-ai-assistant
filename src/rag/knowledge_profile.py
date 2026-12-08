"""Explicit corpus boundaries, section chunks and reproducible index manifests.

The legacy splitter remains available for historical evidence reconstruction. This
profile embeds small children and returns their complete parent sections as evidence.
Index hashes detect drift; they are not a trust signature for third-party pickles.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any

from langchain_core.documents import Document

GOOGLE_PROFILE = "google-sites"
GOOGLE_ROOT = Path("docs/google_sites_guide")
FULL_PROFILE = "full-corpus"
VERSIONED_PROFILES = {GOOGLE_PROFILE, FULL_PROFILE}
FULL_CORPUS_ROOTS = (
    GOOGLE_ROOT,
    Path("docs/slurm-23.02.7/markdown"),
    Path("docs/corpus/authoritative"),
    Path("docs/corpus/reference"),
    Path("docs/corpus/external"),
    Path("docs/corpus/staging/hpc_all_configured_sources_full"),
    Path("docs/onboarding"),
)
MANAGEMENT_FILES = {"readme.md", "manifest.md", "crawl-report.md", "agents.md"}
INDEX_EXCLUDED_SLURM_META = (
    "/testimonials.md",
    "/news.md",
    "/team.md",
    "/publications.md",
    "/coding_style.md",
)
FULL_CHUNKER_VERSION = "corpus-sections-v1"
CHUNKER_VERSION = "google-sections-v2"
MANIFEST_FILE = "knowledge_manifest.json"


def corpus_profile() -> str:
    """Resolve the explicit profile, rejecting misspellings instead of widening scope."""
    value = os.environ.get("RAG_CORPUS_PROFILE", "legacy")
    if value not in {"legacy", *VERSIONED_PROFILES}:
        raise ValueError(f"Unknown RAG_CORPUS_PROFILE: {value}")
    return value


def google_source_path(source: str) -> str:
    """Return a portable allowlisted source name without touching other directories."""
    path = Path(source)
    parts = path.parts
    for index in range(len(parts) - 2):
        if parts[index:index + 2] == ("docs", "google_sites_guide"):
            tail = parts[index + 2:]
            if len(tail) == 1 and tail[0].endswith(".md"):
                return str(GOOGLE_ROOT / tail[0])
    raise ValueError("Google Sites profile rejected a source outside its allowlist")


def google_files(repo_root: Path = Path(".")) -> list[Path]:
    """Enumerate only immediate Markdown files; never traverse symlinks or other roots."""
    root = repo_root / GOOGLE_ROOT
    if root.is_symlink():
        raise ValueError("Google Sites root must not be a symlink")
    paths = sorted(root.glob("*.md"))
    if not paths or any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError("Google Sites corpus is missing or contains unsafe paths")
    return paths


def selected_profile(profile: str | None = None) -> str:
    """Default standalone helpers to the historical Google profile."""
    return profile or (FULL_PROFILE if corpus_profile() == FULL_PROFILE else GOOGLE_PROFILE)


def source_path(source: str, profile: str | None = None) -> str:
    """Validate portable source paths before any file access; reject traversal."""
    parts = Path(source).parts
    if ".." in parts or any(part.lower() == "servicenow" for part in parts):
        raise ValueError("Corpus allowlist rejected a prohibited or traversing source")
    if selected_profile(profile) == GOOGLE_PROFILE:
        return google_source_path(source)
    for index, part in enumerate(parts):
        if part != "docs":
            continue
        path = Path(*parts[index:])
        if (path.suffix == ".md" and path.name.lower() not in MANAGEMENT_FILES
                and not any(part.startswith("_") for part in path.parts)
                and any(path.is_relative_to(root) for root in FULL_CORPUS_ROOTS)):
            return path.as_posix()
    raise ValueError("Full corpus allowlist rejected the source")


def _is_index_excluded_noise(path: Path) -> bool:
    """Exclude dated news/event archives, PBS-only external docs, and Slurm meta pages from new builds.

    Kept separate from `source_path()` so historical v1 manifests remain valid for rollback.
    """
    lower = path.as_posix().lower()
    if "communications-archive" in lower or "/events/event-" in lower:
        return True
    if "__pbs__" in lower or "/pbs/" in lower:
        return True
    return any(lower.endswith(suffix) for suffix in INDEX_EXCLUDED_SLURM_META)


def profile_files(repo_root: Path = Path("."), profile: str | None = None) -> list[Path]:
    """Enumerate approved ingestion roots without traversing prohibited paths or links."""
    if selected_profile(profile) == GOOGLE_PROFILE:
        return google_files(repo_root)
    paths = []
    for relative in FULL_CORPUS_ROOTS:
        root = repo_root / relative
        if any(parent.is_symlink() for parent in (root, *root.parents)):
            raise ValueError("Corpus root ancestors must not be symlinks")
        for parent, directories, filenames in os.walk(root, followlinks=False):
            directories[:] = sorted(name for name in directories
                                    if name.lower() != "servicenow" and not name.startswith("_")
                                    and not (Path(parent) / name).is_symlink())
            for name in sorted(filenames):
                path = Path(parent) / name
                if (name.endswith(".md") and name.lower() not in MANAGEMENT_FILES
                        and not path.is_symlink() and not _is_index_excluded_noise(path)):
                    source_path(str(path), FULL_PROFILE)
                    paths.append(path)
    if not paths:
        raise ValueError("Full corpus contains no Markdown sources")
    return sorted(set(paths))


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def source_manifest(documents: list[Document], profile: str | None = None) -> dict[str, Any]:
    """Freeze saved bytes/provenance, recording unknown capture dates as unknown."""
    sources = []
    for doc in documents:
        source = source_path(doc.metadata["source"], profile)
        sources.append({
            "path": source,
            "sha256": _sha(Path(doc.metadata["source"]).read_bytes()),
            "source_url": str(doc.metadata["source_url"]) if doc.metadata.get("source_url") else None,
            "captured_at": str(doc.metadata["captured_at"]) if doc.metadata.get("captured_at") else None,
            "metadata_hash": _sha(json.dumps(doc.metadata, sort_keys=True, default=str).encode()),
        })
    sources.sort(key=lambda item: item["path"])
    return {
        "profile": selected_profile(profile),
        "chunker_version": FULL_CHUNKER_VERSION if selected_profile(profile) == FULL_PROFILE else CHUNKER_VERSION,
        "sources": sources,
        "corpus_hash": _sha(json.dumps(sources, sort_keys=True).encode()),
        "freshness": "Saved corpus snapshot; not verified against the new Rutgers guide",
    }


def _sections(text: str, *, plain_headings: bool = True) -> list[tuple[str, str]]:
    """Recognize Markdown headings and the export's standalone plain-text headings."""
    sections: list[tuple[str, str]] = []
    heading = "Introduction"
    body: list[str] = []
    fenced = False
    lines = text.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            fenced = not fenced
        markdown = re.match(r"^#{1,6}\s+(.+)", stripped)
        standalone = (
            plain_headings
            and             0 < len(stripped) < 90
            and (index == 0 or not lines[index - 1].strip()
                 or (index + 1 < len(lines) and len(lines[index + 1]) > 120))
            and not re.search(r"[.!?:;=<>`|]|https?://", stripped)
            and (stripped[0].isupper() or stripped in {"/home", "/projects", "/scratch", "/mnt/scratch"})
        )
        if not fenced and (markdown or standalone):
            if body and "\n".join(body).strip():
                sections.append((heading, "\n".join(body).strip()))
            heading = markdown.group(1) if markdown else stripped
            body = [line]
        else:
            body.append(line)
    if body and "\n".join(body).strip():
        sections.append((heading, "\n".join(body).strip()))
    return sections


def section_chunks(documents: list[Document], tokenizer: Any, max_tokens: int,
                   profile: str | None = None) -> list[Document]:
    """Pack blocks within the embedding limit, retaining unsplit parent evidence.

    Oversized blocks are divided at whitespace for embedding only. Commands, tables
    and policy exceptions remain intact in parent_text used at generation time.
    """
    if max_tokens < 32:
        raise ValueError("Embedding token limit is too small")

    def fits(text: str) -> bool:
        return len(tokenizer.encode(text, add_special_tokens=True)) <= max_tokens

    output = []
    for doc in documents:
        source = source_path(doc.metadata["source"], profile)
        for section_index, (heading, parent) in enumerate(_sections(
                doc.page_content, plain_headings=source.startswith(str(GOOGLE_ROOT)))):
            prefix_heading = heading
            while len(tokenizer.encode(prefix_heading, add_special_tokens=True)) > max_tokens // 2:
                prefix_heading = prefix_heading[:len(prefix_heading) // 2]
            prefix = prefix_heading + "\n\n"
            children: list[str] = []
            current = ""
            for block in re.split(r"\n\s*\n", parent):
                candidate = (current + "\n\n" + block).strip()
                if fits(prefix + candidate):
                    current = candidate
                    continue
                if current:
                    children.append(current)
                    current = ""
                if fits(prefix + block):
                    current = block
                    continue
                pending = list(reversed(re.findall(r"\S+\s*", block)))
                while pending:
                    word = pending.pop()
                    if not fits(prefix + word):
                        # Long URLs/identifiers can exceed the encoder window on their own.
                        # Split only their embedded copy; parent evidence stays byte-for-byte.
                        middle = len(word) // 2
                        if not middle:
                            raise ValueError("A source character exceeds the embedding token limit")
                        pending.extend((word[middle:], word[:middle]))
                        continue
                    if not fits(prefix + current + word):
                        if current:
                            children.append(current.rstrip())
                        current = ""
                    current += word
            if current:
                children.append(current.strip())
            section_id = _sha(f"{source}:{section_index}:{parent}".encode())[:20]
            for index, child in enumerate(children):
                text = prefix + child
                output.append(Document(page_content=text, metadata={
                    **doc.metadata,
                    "source": source,
                    "source_path": source,
                    "corpus_profile": selected_profile(profile),
                    "chunker_version": FULL_CHUNKER_VERSION if selected_profile(profile) == FULL_PROFILE else CHUNKER_VERSION,
                    "section_heading": heading,
                    "section_id": section_id,
                    "parent_text": parent,
                    "chunk_id": f"{FULL_CHUNKER_VERSION if selected_profile(profile) == FULL_PROFILE else CHUNKER_VERSION}:{section_id}:{index}",
                    "content_hash": _sha(text.encode()),
                    "embedding_tokens": len(tokenizer.encode(text, add_special_tokens=True)),
                }))
    return output


def write_index_manifest(directory: Path, manifest: dict, embeddings: Any, chunks: list) -> dict:
    """Bind corpus, embedding configuration, chunks and persisted files to one version."""
    client = embeddings._client
    payload = {
        **manifest,
        "embedding_model": embeddings.model_name,
        "embedding_revision": (
            getattr(client[0].auto_model.config, "_commit_hash", None)
            if hasattr(client, "__getitem__") else None
        ),
        "embedding_max_tokens": client.max_seq_length,
        "embedding_tokenizer_hash": _sha(client.tokenizer.backend_tokenizer.to_str().encode()),
        "chunk_count": len(chunks),
        "artifacts": {name: _sha((directory / name).read_bytes())
                      for name in ("index.faiss", "index.pkl")},
    }
    payload["index_version"] = _sha(json.dumps(payload, sort_keys=True).encode())
    (directory / MANIFEST_FILE).write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def validate_index_manifest(directory: Path, embedding_model: str | None = None,
                            *, profile: str | None = None) -> dict:
    """Fail closed before deserializing an index from the wrong corpus or build."""
    payload = json.loads((directory / MANIFEST_FILE).read_text())
    expected_profile = selected_profile(profile)
    chunker = FULL_CHUNKER_VERSION if expected_profile == FULL_PROFILE else CHUNKER_VERSION
    if payload.get("profile") != expected_profile or payload.get("chunker_version") != chunker:
        raise ValueError("Index does not match the selected profile/chunker")
    expected = payload.get("index_version")
    unsigned = {k: v for k, v in payload.items() if k != "index_version"}
    if expected != _sha(json.dumps(unsigned, sort_keys=True).encode()):
        raise ValueError("Index manifest hash mismatch")
    if embedding_model and payload.get("embedding_model") != embedding_model:
        raise ValueError("Index embedding model mismatch")
    if not payload.get("sources") or set(payload.get("artifacts", {})) != {"index.faiss", "index.pkl"}:
        raise ValueError("Incomplete corpus index manifest")
    for source in payload["sources"]:
        source_path(source["path"], expected_profile)
    for name, digest in payload["artifacts"].items():
        if _sha((directory / name).read_bytes()) != digest:
            raise ValueError(f"Index artifact hash mismatch: {name}")
    return payload


def expand_sections(documents: list[Document]) -> list[Document]:
    """Deduplicate full parent sections while checking every retrieved document's scope."""
    output, seen = [], set()
    for doc in documents:
        source_path(doc.metadata.get("source", ""))
        if doc.metadata.get("corpus_profile") != selected_profile():
            raise ValueError("Unversioned evidence reached the selected corpus retriever")
        key = doc.metadata["section_id"]
        if key not in seen:
            output.append(Document(page_content=doc.metadata["parent_text"], metadata=doc.metadata))
            seen.add(key)
    return output


def _estimate_tokens(text: str, encoding: Any) -> int:
    """Count tokens using tiktoken when available, else ~4 chars/token offline."""
    if encoding is not None:
        return len(encoding.encode(text))
    return math.ceil(len(text) / 4) if text else 0


def format_evidence(documents: list[Document], *, char_limit: int, token_limit: int | None,
                    encoding: Any) -> tuple[str, list[Document]]:
    """Admit whole sections within budget; fall back to a bounded top section if all exceed it."""
    parts, admitted = [], []
    formatted_items: list[tuple[str, str, Document]] = []
    for doc in documents:
        label = f"[{doc.metadata.get('source', '')} | {doc.metadata.get('section_heading', '')}]"
        if doc.metadata.get("corpus_profile") == FULL_PROFILE:
            label += (f" [authority={doc.metadata.get('source_group', 'unknown')}; "
                      f"example_only={doc.metadata.get('example_only', False)}]")
        section = label + "\n" + doc.page_content
        formatted_items.append((label, section, doc))
        candidate = "\n\n".join([*parts, section])
        tokens = _estimate_tokens(candidate, encoding)
        if len(candidate) > char_limit or (token_limit and tokens > token_limit):
            continue
        parts.append(section)
        admitted.append(doc)

    # Never drop ALL retrieved evidence when every candidate parent section alone
    # exceeds the budget; admit a cleanly bounded prefix of the highest-ranked section.
    if not admitted and formatted_items:
        label, _, top_doc = formatted_items[0]
        effective_chars = char_limit
        if token_limit:
            effective_chars = min(effective_chars, max(256, token_limit * 4))
        suffix = "\n...[truncated]"
        prefix = label + "\n"
        body_budget = max(0, effective_chars - len(prefix) - len(suffix))
        if body_budget > 0:
            body = str(top_doc.page_content or "")
            sliced = body[:body_budget].rstrip()
            # Prefer breaking on a newline boundary when we keep at least half the budget.
            nl = sliced.rfind("\n")
            if nl >= body_budget // 2:
                sliced = sliced[:nl].rstrip()
            bounded_body = sliced + suffix if len(body) > len(sliced) else sliced
            bounded_doc = Document(page_content=bounded_body, metadata=dict(top_doc.metadata))
            return prefix + bounded_body, [bounded_doc]

    return "\n\n".join(parts), admitted
