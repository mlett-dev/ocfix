from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from langchain_core.embeddings import Embeddings
from langchain_ollama import OllamaEmbeddings as LangChainOllamaEmbeddings

try:
    from langchain_community.vectorstores import FAISS as LangChainFAISS
except Exception:
    LangChainFAISS = None

try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except Exception:
    RecursiveCharacterTextSplitter = None

from common import cap, latest_session_files, openclaw_state_dirs, safe_json_loads
from config import (
    EMBED_KEEP_ALIVE,
    EMBED_TIMEOUT_SECONDS,
    EMBEDDING_MODEL,
    OCFIX_EMBEDDINGS_PROVIDER,
    OLLAMA_BASE_URL,
    RAG_BATCH_SIZE,
    RAG_CHUNK_OVERLAP,
    RAG_CHUNK_SIZE,
    RAG_DB_PATH,
    RAG_FAISS_DIR,
    RAG_FAISS_INDEX_NAME,
    RAG_FAISS_REBUILD_ON_INDEX,
    RAG_VECTOR_BACKEND,
    REPORT_DIR,
    RULE_CANDIDATES_DIR,
    RULES_DIR,
    VERIFY_DIR,
    WEB_CACHE_DIR,
)
from ocfix_types import OCFixState
from web_cache import html_to_text


def normalize_ollama_base_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    url = url.strip()
    if not url:
        return None
    if not re.match(r"^https?://", url):
        url = "http://" + url
    return url.rstrip("/")


class CleanOllamaEmbeddings(Embeddings):
    """LangChain-compatible Ollama /api/embed client with a clean payload.

    This keeps ocfix inside the LangStack: it implements LangChain's Embeddings
    interface (`embed_documents` + `embed_query`) and is passed into LangChain
    FAISS/vectorstore code just like any other embedding provider.

    Why not always use langchain_ollama.OllamaEmbeddings directly here? In the
    affected local setup, /api/embed was receiving generation-only sampling
    options such as mirostat, mirostat_eta, mirostat_tau or tfs_z. Ollama logs
    those as invalid options for embedding models. This adapter intentionally
    sends only the fields needed by Ollama's embed endpoint: model, input and
    keep_alive.
    """

    def __init__(self, model: str, base_url: Optional[str] = None, timeout: int = EMBED_TIMEOUT_SECONDS):
        self.model = model
        self.base_url = normalize_ollama_base_url(base_url) or "http://127.0.0.1:11434"
        self.timeout = timeout

    def _embed(self, inputs: Sequence[str]) -> List[List[float]]:
        values = [str(x) for x in inputs]
        payload: Dict[str, Any] = {
            "model": self.model,
            "input": values,
        }
        if EMBED_KEEP_ALIVE:
            payload["keep_alive"] = EMBED_KEEP_ALIVE

        req = urllib.request.Request(
            f"{self.base_url}/api/embed",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read(50_000_000).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            body = e.read(8000).decode("utf-8", errors="replace") if hasattr(e, "read") else ""
            raise RuntimeError(f"Ollama /api/embed HTTP {e.code}: {cap(body, 2000)}") from e
        except Exception as e:
            raise RuntimeError(f"Ollama /api/embed failed for model {self.model}: {e}") from e

        data = safe_json_loads(raw)
        if not isinstance(data, dict):
            raise RuntimeError(f"Ollama /api/embed returned non-object JSON: {cap(raw, 1000)}")

        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list):
            raise RuntimeError(f"Ollama /api/embed response missing embeddings: {cap(raw, 2000)}")

        result: List[List[float]] = []
        for item in embeddings:
            if not isinstance(item, list):
                raise RuntimeError(f"Ollama /api/embed returned malformed embedding item: {type(item).__name__}")
            result.append([float(x) for x in item])

        if len(result) != len(values):
            raise RuntimeError(f"Ollama /api/embed returned {len(result)} embeddings for {len(values)} inputs")

        return result

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> List[float]:
        return self._embed([text])[0]


def make_embedder() -> Embeddings:
    """Return a LangChain Embeddings implementation.

    Default: CleanOllamaEmbeddings, a LangChain-compatible adapter that avoids
    leaking generation-only options into Ollama /api/embed.

    Escape hatch for comparison/debugging:
      OCFIX_EMBEDDINGS_PROVIDER=langchain-ollama
    """
    provider = OCFIX_EMBEDDINGS_PROVIDER
    base_url = normalize_ollama_base_url(OLLAMA_BASE_URL)

    if provider in {"langchain-ollama", "official", "ollamaembeddings"}:
        kwargs: Dict[str, Any] = {"model": EMBEDDING_MODEL}
        if base_url:
            kwargs["base_url"] = base_url
        return LangChainOllamaEmbeddings(**kwargs)

    return CleanOllamaEmbeddings(model=EMBEDDING_MODEL, base_url=base_url)


def normalize_rag_vector_backend(value: Optional[str] = None) -> str:
    backend = (value or RAG_VECTOR_BACKEND or "sqlite").strip().lower()
    if backend not in {"sqlite", "faiss"}:
        return "sqlite"
    return backend


def rag_faiss_index_file() -> Path:
    return RAG_FAISS_DIR / f"{RAG_FAISS_INDEX_NAME}.faiss"


def rag_faiss_metadata_file() -> Path:
    return RAG_FAISS_DIR / "ocfix-faiss-meta.json"


def rag_faiss_index_exists() -> bool:
    return rag_faiss_index_file().exists()


def rag_faiss_available() -> bool:
    return LangChainFAISS is not None


def rag_db() -> sqlite3.Connection:
    RAG_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(RAG_DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def rag_init_db(conn: sqlite3.Connection) -> None:
    conn.execute("""
    CREATE TABLE IF NOT EXISTS rag_documents (
        doc_id TEXT PRIMARY KEY,
        source_type TEXT NOT NULL,
        source_path TEXT NOT NULL,
        title TEXT,
        content_hash TEXT NOT NULL,
        metadata_json TEXT,
        indexed_at TEXT NOT NULL
    )
    """)
    conn.execute("""
    CREATE TABLE IF NOT EXISTS rag_chunks (
        chunk_id TEXT PRIMARY KEY,
        doc_id TEXT NOT NULL,
        chunk_index INTEGER NOT NULL,
        text TEXT NOT NULL,
        embedding_json TEXT NOT NULL,
        metadata_json TEXT,
        FOREIGN KEY(doc_id) REFERENCES rag_documents(doc_id) ON DELETE CASCADE
    )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_chunks_doc_id ON rag_chunks(doc_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_documents_source_type ON rag_documents(source_type)")
    conn.commit()


def rag_faiss_stats() -> Dict[str, Any]:
    meta_path = rag_faiss_metadata_file()
    meta: Dict[str, Any] = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8", errors="replace"))
        except Exception as e:
            meta = {"metadata_error": str(e)}

    return {
        "dir": str(RAG_FAISS_DIR),
        "index_name": RAG_FAISS_INDEX_NAME,
        "index_file": str(rag_faiss_index_file()),
        "index_exists": rag_faiss_index_exists(),
        "langchain_faiss_available": rag_faiss_available(),
        "metadata": meta,
    }


def rag_stats() -> Dict[str, Any]:
    with rag_db() as conn:
        rag_init_db(conn)
        doc_count = conn.execute("SELECT COUNT(*) FROM rag_documents").fetchone()[0]
        chunk_count = conn.execute("SELECT COUNT(*) FROM rag_chunks").fetchone()[0]
        by_source = [
            dict(row)
            for row in conn.execute(
                "SELECT source_type, COUNT(*) AS docs FROM rag_documents GROUP BY source_type ORDER BY source_type"
            ).fetchall()
        ]
    return {
        "db_path": str(RAG_DB_PATH),
        "embedding_model": EMBEDDING_MODEL,
        "embeddings_provider": OCFIX_EMBEDDINGS_PROVIDER,
        "chunk_size": RAG_CHUNK_SIZE,
        "chunk_overlap": RAG_CHUNK_OVERLAP,
        "documents": doc_count,
        "chunks": chunk_count,
        "by_source": by_source,
        "vector_backend_default": normalize_rag_vector_backend(),
        "faiss": rag_faiss_stats(),
    }


def sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", errors="replace")).hexdigest()


def vector_to_json(vec: List[float]) -> str:
    return json.dumps([float(x) for x in vec], separators=(",", ":"))


def vector_from_json(text: str) -> List[float]:
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return [float(x) for x in data]
    except Exception:
        pass
    return []


def cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0 or nb <= 0:
        return 0.0
    return dot / (na * nb)


def split_text_for_rag(text: str) -> List[str]:
    text = (text or "").strip()
    if not text:
        return []

    if RecursiveCharacterTextSplitter is not None:
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=RAG_CHUNK_SIZE,
            chunk_overlap=RAG_CHUNK_OVERLAP,
            separators=["\n\n", "\n", " ", ""],
        )
        return [x.strip() for x in splitter.split_text(text) if x.strip()]

    # Minimal fallback that keeps overlap and avoids requiring langchain-text-splitters.
    chunks: List[str] = []
    step = max(1, RAG_CHUNK_SIZE - RAG_CHUNK_OVERLAP)
    i = 0
    while i < len(text):
        chunk = text[i : i + RAG_CHUNK_SIZE].strip()
        if chunk:
            chunks.append(chunk)
        i += step
    return chunks


def safe_file_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except Exception:
        return 0.0


def rag_doc_id(source_type: str, source_path: str) -> str:
    return hashlib.sha256(f"{source_type}\n{source_path}".encode("utf-8")).hexdigest()


def web_cache_document_text(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception as e:
        return f"web-cache file: {path}\nparse_error: {e}"

    url = data.get("url", "")
    status = data.get("status")
    fetched_at = data.get("fetched_at", "")
    ok = data.get("ok")

    parts = [
        f"url: {url}",
        f"ok: {ok}",
        f"status: {status}",
        f"fetched_at: {fetched_at}",
    ]

    if isinstance(data.get("text"), str):
        parts.append(html_to_text(data.get("text", "")))
    elif "data" in data:
        parts.append(json.dumps(data.get("data"), ensure_ascii=False, indent=2, default=str))
    elif data.get("body_excerpt"):
        parts.append(str(data.get("body_excerpt")))
    else:
        parts.append(json.dumps(data, ensure_ascii=False, indent=2, default=str))

    return cap("\n\n".join(parts), 120000)


def iter_rag_documents(sources: List[str], state: Optional[OCFixState] = None):
    sources = [s.strip() for s in sources if s.strip()]
    state = state or {}

    def yield_file(source_type: str, path: Path, title_prefix: str = ""):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            text = f"[read error: {e}]"
        title = f"{title_prefix}{path.name}" if title_prefix else path.name
        yield {
            "doc_id": rag_doc_id(source_type, str(path)),
            "source_type": source_type,
            "source_path": str(path),
            "title": title,
            "text": text,
            "metadata": {"mtime": safe_file_mtime(path)},
        }

    for source in sources:
        if source == "reports":
            REPORT_DIR.mkdir(parents=True, exist_ok=True)
            for path in sorted(REPORT_DIR.glob("*.md")):
                yield from yield_file("report", path)

        elif source == "verifications":
            VERIFY_DIR.mkdir(parents=True, exist_ok=True)
            for path in sorted(VERIFY_DIR.glob("*.md")):
                yield from yield_file("verification", path)

        elif source == "rules":
            RULES_DIR.mkdir(parents=True, exist_ok=True)
            for path in sorted(list(RULES_DIR.glob("*.yaml")) + list(RULES_DIR.glob("*.yml"))):
                yield from yield_file("rule", path)

        elif source in ("rule-candidates", "candidates"):
            RULE_CANDIDATES_DIR.mkdir(parents=True, exist_ok=True)
            for path in sorted(list(RULE_CANDIDATES_DIR.glob("*.yaml")) + list(RULE_CANDIDATES_DIR.glob("*.yml"))):
                yield from yield_file("rule-candidate", path)

        elif source == "web-cache":
            WEB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            for path in sorted(WEB_CACHE_DIR.glob("*.json")):
                text = web_cache_document_text(path)
                try:
                    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                except Exception:
                    data = {}
                url = data.get("url", str(path))
                yield {
                    "doc_id": rag_doc_id("web-cache", str(path)),
                    "source_type": "web-cache",
                    "source_path": str(path),
                    "title": url,
                    "text": text,
                    "metadata": {"url": url, "mtime": safe_file_mtime(path)},
                }

        elif source == "sessions":
            for path in latest_session_files(state):
                yield from yield_file("session", path)

        elif source == "configs":
            for base in openclaw_state_dirs(state):
                for path in sorted(base.glob("**/*")):
                    if path.is_file() and path.suffix.lower() in {".json", ".yaml", ".yml", ".md", ".txt"}:
                        yield from yield_file("config", path)


def rag_select_all_chunks(conn: sqlite3.Connection) -> List[sqlite3.Row]:
    return conn.execute(
        """
        SELECT c.chunk_id, c.doc_id, c.chunk_index, c.text, c.embedding_json,
               d.source_type, d.source_path, d.title, d.metadata_json
        FROM rag_chunks c
        JOIN rag_documents d ON d.doc_id = c.doc_id
        ORDER BY d.source_type, d.source_path, c.chunk_index
        """
    ).fetchall()


def rag_rebuild_faiss_from_sqlite() -> Dict[str, Any]:
    """Build a LangChain FAISS index from canonical SQLite RAG chunks.

    SQLite remains the durable source of truth for documents/chunks. FAISS is a
    faster local vector-search sidecar that can be rebuilt at any time.
    """
    if not rag_faiss_available():
        return {
            "ok": False,
            "error": "langchain-community/faiss integration is not available",
            "hint": "Install: pip install -U langchain-community faiss-cpu",
            "dir": str(RAG_FAISS_DIR),
        }

    with rag_db() as conn:
        rag_init_db(conn)
        rows = rag_select_all_chunks(conn)

    text_embeddings: List[Any] = []
    metadatas: List[Dict[str, Any]] = []
    ids: List[str] = []
    skipped = 0
    dimensions: Optional[int] = None

    for row in rows:
        vec = vector_from_json(row["embedding_json"] or "")
        text_value = row["text"] or ""
        if not vec or not text_value.strip():
            skipped += 1
            continue
        if dimensions is None:
            dimensions = len(vec)
        if len(vec) != dimensions:
            skipped += 1
            continue

        metadata = safe_json_loads(row["metadata_json"] or "{}")
        metadata.update(
            {
                "chunk_id": row["chunk_id"],
                "doc_id": row["doc_id"],
                "chunk_index": row["chunk_index"],
                "source_type": row["source_type"],
                "source_path": row["source_path"],
                "title": row["title"],
            }
        )
        text_embeddings.append((text_value, vec))
        metadatas.append(metadata)
        ids.append(row["chunk_id"])

    if not text_embeddings:
        return {
            "ok": False,
            "error": "no embedded chunks found in SQLite RAG DB",
            "db_path": str(RAG_DB_PATH),
            "dir": str(RAG_FAISS_DIR),
            "skipped_chunks": skipped,
        }

    RAG_FAISS_DIR.mkdir(parents=True, exist_ok=True)
    embedder = make_embedder()

    try:
        store = LangChainFAISS.from_embeddings(text_embeddings, embedder, metadatas=metadatas, ids=ids)
    except TypeError:
        # Older LangChain versions may not support ids here. The chunk_id is still in metadata.
        store = LangChainFAISS.from_embeddings(text_embeddings, embedder, metadatas=metadatas)

    store.save_local(str(RAG_FAISS_DIR), index_name=RAG_FAISS_INDEX_NAME)

    meta = {
        "built_at": dt.datetime.now().isoformat(timespec="seconds"),
        "embedding_model": EMBEDDING_MODEL,
        "sqlite_db_path": str(RAG_DB_PATH),
        "index_name": RAG_FAISS_INDEX_NAME,
        "chunks_indexed": len(text_embeddings),
        "skipped_chunks": skipped,
        "dimensions": dimensions,
        "source": "sqlite_rag_chunks",
    }
    rag_faiss_metadata_file().write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "dir": str(RAG_FAISS_DIR), **meta}


def rag_load_faiss_store():
    if not rag_faiss_available():
        raise RuntimeError(
            "langchain-community/faiss integration is not available; install langchain-community and faiss-cpu"
        )
    if not rag_faiss_index_exists():
        raise RuntimeError(f"FAISS index not found: {rag_faiss_index_file()} (run: ocfix rag-rebuild-faiss)")

    embedder = make_embedder()
    try:
        return LangChainFAISS.load_local(
            str(RAG_FAISS_DIR),
            embedder,
            index_name=RAG_FAISS_INDEX_NAME,
            allow_dangerous_deserialization=True,
        )
    except TypeError:
        # Compatibility with older LangChain. Only use this for ocfix-generated local indexes.
        return LangChainFAISS.load_local(str(RAG_FAISS_DIR), embedder, index_name=RAG_FAISS_INDEX_NAME)


def rag_faiss_semantic_candidates(query: str, *, fetch_k: int) -> Dict[str, Any]:
    try:
        store = rag_load_faiss_store()
        docs_and_scores = store.similarity_search_with_score(query, k=fetch_k)
    except Exception as e:
        return {
            "ok": False,
            "error": str(e),
            "hint": "Run: pip install -U langchain-community faiss-cpu && ocfix rag-rebuild-faiss",
            "scores_by_chunk_id": {},
        }

    scores_by_chunk_id: Dict[str, Dict[str, Any]] = {}
    for doc, raw_score in docs_and_scores:
        metadata = dict(getattr(doc, "metadata", {}) or {})
        chunk_id = metadata.get("chunk_id")
        if not chunk_id:
            continue
        try:
            distance = float(raw_score)
        except Exception:
            distance = 0.0

        # LangChain FAISS normally returns a distance where lower is better.
        semantic_norm = 1.0 / (1.0 + max(0.0, distance))
        scores_by_chunk_id[str(chunk_id)] = {
            "semantic_score": distance,
            "semantic_norm": semantic_norm,
            "metadata": metadata,
        }

    return {
        "ok": True,
        "backend": "faiss",
        "fetch_k": fetch_k,
        "results_returned": len(scores_by_chunk_id),
        "scores_by_chunk_id": scores_by_chunk_id,
    }


def rag_index_sources(
    sources: List[str],
    *,
    state: Optional[OCFixState] = None,
    reset: bool = False,
    limit: int = 0,
) -> Dict[str, Any]:
    state = state or {}
    embedder = make_embedder()

    stats = {
        "db_path": str(RAG_DB_PATH),
        "embedding_model": EMBEDDING_MODEL,
        "embeddings_provider": OCFIX_EMBEDDINGS_PROVIDER,
        "sources": sources,
        "reset": reset,
        "seen_documents": 0,
        "indexed_documents": 0,
        "skipped_unchanged": 0,
        "chunks_indexed": 0,
        "errors": [],
    }

    with rag_db() as conn:
        rag_init_db(conn)
        if reset:
            conn.execute("DELETE FROM rag_chunks")
            conn.execute("DELETE FROM rag_documents")
            conn.commit()

        for doc in iter_rag_documents(sources, state):
            if limit and stats["seen_documents"] >= limit:
                break
            stats["seen_documents"] += 1

            text = doc.get("text", "") or ""
            if not text.strip():
                continue

            doc_id = doc["doc_id"]
            content_hash = sha256_text(text)
            old = conn.execute("SELECT content_hash FROM rag_documents WHERE doc_id = ?", (doc_id,)).fetchone()
            if old and old["content_hash"] == content_hash and not reset:
                stats["skipped_unchanged"] += 1
                continue

            chunks = split_text_for_rag(text)
            if not chunks:
                continue

            try:
                embeddings: List[List[float]] = []
                for i in range(0, len(chunks), RAG_BATCH_SIZE):
                    batch = chunks[i : i + RAG_BATCH_SIZE]
                    embeddings.extend(embedder.embed_documents(batch))
            except Exception as e:
                stats["errors"].append(
                    {
                        "doc": doc.get("source_path"),
                        "error": str(e),
                        "hint": f"Prüfe: ollama pull {EMBEDDING_MODEL}",
                    }
                )
                continue

            conn.execute("DELETE FROM rag_chunks WHERE doc_id = ?", (doc_id,))
            conn.execute(
                """
                INSERT OR REPLACE INTO rag_documents
                (doc_id, source_type, source_path, title, content_hash, metadata_json, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    doc.get("source_type"),
                    doc.get("source_path"),
                    doc.get("title"),
                    content_hash,
                    json.dumps(doc.get("metadata", {}), ensure_ascii=False, default=str),
                    dt.datetime.now().isoformat(timespec="seconds"),
                ),
            )

            for idx, (chunk, vec) in enumerate(zip(chunks, embeddings)):
                chunk_id = f"{doc_id}:{idx:05d}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO rag_chunks
                    (chunk_id, doc_id, chunk_index, text, embedding_json, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk_id,
                        doc_id,
                        idx,
                        chunk,
                        vector_to_json(vec),
                        json.dumps({"chunk_index": idx}, ensure_ascii=False),
                    ),
                )

            conn.commit()
            stats["indexed_documents"] += 1
            stats["chunks_indexed"] += len(chunks)

    if RAG_FAISS_REBUILD_ON_INDEX and normalize_rag_vector_backend() == "faiss":
        should_rebuild_faiss = bool(reset or stats["indexed_documents"] > 0 or not rag_faiss_index_exists())
        if should_rebuild_faiss:
            stats["faiss_rebuild"] = rag_rebuild_faiss_from_sqlite()
        else:
            stats["faiss_rebuild"] = {
                "ok": True,
                "skipped": True,
                "reason": "SQLite RAG index unchanged and existing FAISS index found",
                "dir": str(RAG_FAISS_DIR),
            }

    stats["final_stats"] = rag_stats()
    return stats
