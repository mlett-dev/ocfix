from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

from common import cap, is_rag_enabled, safe_json_loads
from config import (
    EMBEDDING_MODEL,
    RAG_DB_PATH,
    RAG_FAISS_FETCH_K,
    RAG_KEYWORD_MIN_TOKEN_LEN,
    RAG_KEYWORD_WEIGHT,
    RAG_MAX_RESULT_CHARS,
    RAG_SEARCH_MODE,
    RAG_SEMANTIC_WEIGHT,
    RAG_TOP_K,
    RAG_VECTOR_BACKEND,
)
from ocfix_types import OCFixState
from rag.index import (
    cosine_similarity,
    make_embedder,
    normalize_rag_vector_backend,
    rag_db,
    rag_faiss_semantic_candidates,
    rag_init_db,
    rag_select_all_chunks,
    rag_stats,
    vector_from_json,
)
from state import infer_npm_package


def build_rag_query(state: OCFixState) -> str:
    parts: List[str] = [state.get("user_problem", "")]
    sig = state.get("signature", {}) or {}
    if isinstance(sig, dict):
        for key in ("summary", "affected_component"):
            if sig.get(key):
                parts.append(str(sig.get(key)))
        for key in ("error_terms", "search_terms", "likely_domains"):
            value = sig.get(key)
            if isinstance(value, list):
                parts.extend([str(x) for x in value[:8]])
            elif isinstance(value, str):
                parts.append(value)

    pkg = infer_npm_package(state)
    if pkg:
        parts.append(pkg)

    query = "\n".join([p.strip() for p in parts if p and p.strip()])
    return cap(query, 4000)


def normalize_rag_search_mode(mode: Optional[str]) -> str:
    value = (mode or RAG_SEARCH_MODE or "hybrid").strip().lower()
    if value not in {"semantic", "keyword", "hybrid"}:
        return "hybrid"
    return value


def tokenize_for_keyword_search(text: str) -> List[str]:
    """
    Extract robust diagnostic tokens.
    This intentionally keeps dots, dashes, slashes and @ because diagnostics often
    depend on package names, file paths, URLs, versions and error symbols.
    """
    if not text:
        return []

    raw_tokens = re.findall(r"[A-Za-z0-9_@./:+-]+", text.lower())
    tokens: List[str] = []

    for token in raw_tokens:
        token = token.strip(".,;:()[]{}<>\\\"'")
        if len(token) < RAG_KEYWORD_MIN_TOKEN_LEN:
            continue
        # Extremely long absolute paths are usually too specific as a whole.
        if len(token) > 140:
            continue
        if token not in tokens:
            tokens.append(token)

    return tokens[:80]


def build_keyword_terms(query: str) -> Dict[str, Any]:
    quoted = [m.group(1) or m.group(2) for m in re.finditer(r"'([^']{3,120})'|\"([^\"]{3,120})\"", query)]
    tokens = tokenize_for_keyword_search(query)

    high_value: List[str] = []

    for pattern in [
        r"ERR_[A-Z0-9_]+",
        r"[A-Za-z0-9_.-]+@[0-9][A-Za-z0-9_.:-]*",
        r"(@[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+-[A-Za-z0-9_.-]+",
        r"[A-Za-z0-9_.-]+\.js",
        r"[A-Za-z0-9_.-]+\.json",
    ]:
        for m in re.finditer(pattern, query):
            value = m.group(0).strip().lower()
            if len(value) >= RAG_KEYWORD_MIN_TOKEN_LEN and value not in high_value:
                high_value.append(value)

    # Keep quoted phrases as exact phrases but do not explode the list.
    exact_phrases: List[str] = []
    for phrase in quoted + high_value:
        phrase = phrase.strip().lower()
        if 3 <= len(phrase) <= 160 and phrase not in exact_phrases:
            exact_phrases.append(phrase)

    return {
        "tokens": tokens,
        "exact_phrases": exact_phrases[:30],
        "high_value_terms": high_value[:30],
    }


def keyword_score_text(text: str, keyword_terms: Dict[str, Any]) -> Dict[str, Any]:
    text_l = (text or "").lower()
    tokens = keyword_terms.get("tokens", []) or []
    exact_phrases = keyword_terms.get("exact_phrases", []) or []
    high_value_terms = keyword_terms.get("high_value_terms", []) or []

    matched_tokens: List[str] = []
    matched_phrases: List[str] = []
    matched_high_value: List[str] = []

    raw = 0.0

    for phrase in exact_phrases:
        if phrase and phrase in text_l:
            matched_phrases.append(phrase)
            raw += 5.0

    for term in high_value_terms:
        if term and term in text_l and term not in matched_high_value:
            matched_high_value.append(term)
            raw += 3.0

    # Token overlap still matters for semantic-ish broad recall, but gets lower weight.
    for token in tokens:
        if token and token in text_l:
            matched_tokens.append(token)
            if any(ch in token for ch in "._/@:-"):
                raw += 1.5
            else:
                raw += 1.0

    # Mild density normalization so huge chunks don't always win just by containing everything.
    length_penalty = max(1.0, math.log10(max(len(text_l), 10)) - 2.0)
    normalized_raw = raw / length_penalty

    return {
        "raw": normalized_raw,
        "matched_tokens": matched_tokens[:25],
        "matched_phrases": matched_phrases[:12],
        "matched_high_value": matched_high_value[:12],
        "hit_count": len(matched_tokens) + len(matched_phrases) + len(matched_high_value),
    }


def normalize_score(value: float, minimum: float, maximum: float) -> float:
    if maximum <= minimum:
        return 1.0 if value > 0 else 0.0
    return max(0.0, min(1.0, (value - minimum) / (maximum - minimum)))


def rag_search(
    query: str,
    *,
    top_k: int = RAG_TOP_K,
    mode: Optional[str] = None,
    vector_backend: Optional[str] = None,
) -> Dict[str, Any]:
    if not query.strip():
        return {"ok": False, "error": "empty query", "results": []}

    if not RAG_DB_PATH.exists():
        return {
            "ok": False,
            "error": f"RAG DB not found: {RAG_DB_PATH}",
            "hint": "Run: ocfix rag-index",
            "results": [],
        }

    search_mode = normalize_rag_search_mode(mode)
    requested_backend = normalize_rag_vector_backend(vector_backend)
    keyword_terms = build_keyword_terms(query)

    qvec = None
    semantic_error = None
    faiss_info: Dict[str, Any] = {"used": False}
    faiss_scores: Dict[str, Dict[str, Any]] = {}

    if search_mode in {"semantic", "hybrid"}:
        if requested_backend == "faiss":
            fetch_k = max(top_k * 8, RAG_FAISS_FETCH_K)
            faiss_result = rag_faiss_semantic_candidates(query, fetch_k=fetch_k)
            faiss_info = {k: v for k, v in faiss_result.items() if k != "scores_by_chunk_id"}
            if faiss_result.get("ok"):
                faiss_scores = faiss_result.get("scores_by_chunk_id", {}) or {}
                faiss_info["used"] = True
            else:
                semantic_error = faiss_result.get("error")
                if search_mode == "semantic":
                    return {
                        "ok": False,
                        "mode": search_mode,
                        "vector_backend_requested": requested_backend,
                        "vector_backend_used": "faiss",
                        "error": semantic_error,
                        "hint": faiss_result.get("hint"),
                        "results": [],
                    }
                search_mode = "keyword"
        else:
            try:
                embedder = make_embedder()
                qvec = embedder.embed_query(query)
            except Exception as e:
                semantic_error = str(e)
                if search_mode == "semantic":
                    return {
                        "ok": False,
                        "mode": search_mode,
                        "vector_backend_requested": requested_backend,
                        "vector_backend_used": "sqlite",
                        "error": semantic_error,
                        "hint": f"Prüfe: ollama pull {EMBEDDING_MODEL}",
                        "results": [],
                    }
                search_mode = "keyword"

    candidates: List[Dict[str, Any]] = []

    with rag_db() as conn:
        rag_init_db(conn)
        if requested_backend == "faiss" and search_mode == "semantic" and faiss_scores:
            placeholders = ",".join(["?"] * len(faiss_scores))
            rows = conn.execute(
                f"""
                SELECT c.chunk_id, c.doc_id, c.chunk_index, c.text, c.embedding_json,
                       d.source_type, d.source_path, d.title, d.metadata_json
                FROM rag_chunks c
                JOIN rag_documents d ON d.doc_id = c.doc_id
                WHERE c.chunk_id IN ({placeholders})
                """,
                list(faiss_scores.keys()),
            ).fetchall()
        else:
            rows = rag_select_all_chunks(conn)

        for row in rows:
            text_value = row["text"] or ""
            semantic_score = None
            semantic_norm = 0.0

            if requested_backend == "faiss" and faiss_scores:
                f = faiss_scores.get(row["chunk_id"])
                if f:
                    semantic_score = f.get("semantic_score")
                    semantic_norm = float(f.get("semantic_norm") or 0.0)
            elif qvec is not None and search_mode in {"semantic", "hybrid"}:
                vec = vector_from_json(row["embedding_json"])
                semantic_score = cosine_similarity(qvec, vec)
                semantic_norm = max(0.0, min(1.0, (semantic_score + 1.0) / 2.0))

            kw = keyword_score_text(text_value, keyword_terms)
            candidates.append(
                {
                    "semantic_score": semantic_score,
                    "semantic_norm": semantic_norm,
                    "keyword_raw": kw["raw"],
                    "keyword_hit_count": kw["hit_count"],
                    "matched_tokens": kw["matched_tokens"],
                    "matched_phrases": kw["matched_phrases"],
                    "matched_high_value": kw["matched_high_value"],
                    "chunk_id": row["chunk_id"],
                    "doc_id": row["doc_id"],
                    "chunk_index": row["chunk_index"],
                    "source_type": row["source_type"],
                    "source_path": row["source_path"],
                    "title": row["title"],
                    "text_excerpt": cap(text_value, RAG_MAX_RESULT_CHARS),
                    "metadata": safe_json_loads(row["metadata_json"] or "{}"),
                }
            )

    max_keyword = max((c.get("keyword_raw", 0.0) for c in candidates), default=0.0)

    results: List[Dict[str, Any]] = []
    for c in candidates:
        keyword_norm = (c.get("keyword_raw", 0.0) / max_keyword) if max_keyword > 0 else 0.0

        if search_mode == "semantic":
            final_score = c.get("semantic_norm", 0.0)
        elif search_mode == "keyword":
            final_score = keyword_norm
        else:
            final_score = (RAG_SEMANTIC_WEIGHT * c.get("semantic_norm", 0.0)) + (RAG_KEYWORD_WEIGHT * keyword_norm)
            exact_hits = len(c.get("matched_phrases", [])) + len(c.get("matched_high_value", []))
            final_score += min(0.15, exact_hits * 0.035)

        c["score"] = final_score
        c["keyword_score"] = keyword_norm
        results.append(c)

    if search_mode == "keyword":
        results = [r for r in results if r.get("keyword_raw", 0.0) > 0]

    results.sort(key=lambda x: x.get("score", 0.0), reverse=True)

    return {
        "ok": True,
        "db_path": str(RAG_DB_PATH),
        "embedding_model": EMBEDDING_MODEL,
        "query": query,
        "mode": search_mode,
        "requested_mode": normalize_rag_search_mode(mode),
        "vector_backend_requested": requested_backend,
        "vector_backend_used": requested_backend,
        "faiss": faiss_info,
        "semantic_available": bool(qvec is not None or faiss_scores),
        "semantic_error": semantic_error,
        "weights": {
            "semantic": RAG_SEMANTIC_WEIGHT,
            "keyword": RAG_KEYWORD_WEIGHT,
        },
        "keyword_terms": keyword_terms,
        "top_k": top_k,
        "total_chunks_scored": len(candidates),
        "total_results_after_filter": len(results),
        "results": results[:top_k],
    }


def probe_rag_context(state: OCFixState) -> Dict[str, Any]:
    if not is_rag_enabled(state):
        return {
            "name": "rag_context",
            "enabled": False,
            "skipped": "rag disabled; use --rag or OCFIX_ENABLE_RAG=1",
        }

    query = build_rag_query(state)
    result = rag_search(query, top_k=RAG_TOP_K, mode=RAG_SEARCH_MODE, vector_backend=RAG_VECTOR_BACKEND)
    return {
        "name": "rag_context",
        "enabled": True,
        "query": query,
        "index_stats": rag_stats(),
        "search": result,
        "note": "RAG nutzt Hybrid Search: semantische Ollama-Embeddings plus Keyword-/Fehlermeldungs-Matching. Vector-Backend: sqlite oder faiss (FAISS ist lokaler LangChain-VectorStore-Sidecar).",
    }
