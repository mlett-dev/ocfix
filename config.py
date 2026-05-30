from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

DEFAULT_ALLOWED_WEB_HOSTS = {"api.github.com", "registry.npmjs.org", "docs.openclaw.ai", "raw.githubusercontent.com"}


def parse_allowed_web_hosts(raw: str | None) -> set[str]:
    if not raw:
        return set(DEFAULT_ALLOWED_WEB_HOSTS)
    return {host.strip().lower() for host in raw.split(",") if host.strip()}

APP_ROOT = Path(os.environ.get("OCFIX_HOME", "~/ai/ocfix")).expanduser()
REPORT_DIR = APP_ROOT / "reports"
ACTIONS_DIR = APP_ROOT / "actions"
DB_PATH = APP_ROOT / "state" / "checkpoints.sqlite"
RULES_DIR = APP_ROOT / "rules"
TRACE_DIR = APP_ROOT / "traces"
VERIFY_DIR = APP_ROOT / "verifications"
RULE_CANDIDATES_DIR = APP_ROOT / "rule-candidates"
WEB_CACHE_DIR = APP_ROOT / "web-cache"
RAG_DB_PATH = APP_ROOT / "state" / "rag.sqlite"
RAG_FAISS_DIR = Path(os.environ.get("OCFIX_RAG_FAISS_DIR", str(APP_ROOT / "state" / "rag-faiss"))).expanduser()
OCFIX_FIXTURE_DIR = os.environ.get("OCFIX_FIXTURE_DIR")
OCFIX_NPM_ROOT = os.environ.get("OCFIX_NPM_ROOT")
OCFIX_OPENCLAW_PACKAGE_DIR = os.environ.get("OCFIX_OPENCLAW_PACKAGE_DIR")
OCFIX_SCAN_ROOTS = os.environ.get("OCFIX_SCAN_ROOTS", "")

DEFAULT_MODEL = os.environ.get("OCFIX_MODEL", "qwen3.5:35b-a3b-bf16")
MAX_CHARS_PER_PROBE = int(os.environ.get("OCFIX_MAX_CHARS_PER_PROBE", "16000"))
TRACE_LLM = os.environ.get("OCFIX_TRACE_LLM", "1") == "1"
TRACE_MAX_CHARS = int(os.environ.get("OCFIX_TRACE_MAX_CHARS", "120000"))
LLM_NUM_CTX = int(os.environ.get("OCFIX_NUM_CTX", "65536"))
REPORT_MAX_EVIDENCE_CHARS = int(os.environ.get("OCFIX_REPORT_MAX_EVIDENCE_CHARS", "45000"))
REPORT_MAX_PROMPT_CHARS = int(os.environ.get("OCFIX_REPORT_MAX_PROMPT_CHARS", "52000"))

ENABLE_RAG_DEFAULT = os.environ.get("OCFIX_ENABLE_RAG", "0") == "1"
EMBEDDING_MODEL = os.environ.get("OCFIX_EMBEDDING_MODEL", "qwen3-embedding:4b")
OLLAMA_BASE_URL = os.environ.get("OCFIX_OLLAMA_BASE_URL") or os.environ.get("OLLAMA_HOST")
EMBED_TIMEOUT_SECONDS = int(os.environ.get("OCFIX_EMBED_TIMEOUT_SECONDS", "60"))
EMBED_KEEP_ALIVE = os.environ.get("OCFIX_EMBED_KEEP_ALIVE", "10m")
OCFIX_EMBEDDINGS_PROVIDER = os.environ.get("OCFIX_EMBEDDINGS_PROVIDER", "clean-ollama").strip().lower()
RAG_CHUNK_SIZE = int(os.environ.get("OCFIX_RAG_CHUNK_SIZE", "1400"))
RAG_CHUNK_OVERLAP = int(os.environ.get("OCFIX_RAG_CHUNK_OVERLAP", "220"))
RAG_BATCH_SIZE = int(os.environ.get("OCFIX_RAG_BATCH_SIZE", "16"))
RAG_TOP_K = int(os.environ.get("OCFIX_RAG_TOP_K", "8"))
RAG_MAX_RESULT_CHARS = int(os.environ.get("OCFIX_RAG_MAX_RESULT_CHARS", "2200"))
RAG_SEARCH_MODE = os.environ.get("OCFIX_RAG_SEARCH_MODE", "hybrid").strip().lower()
RAG_SEMANTIC_WEIGHT = float(os.environ.get("OCFIX_RAG_SEMANTIC_WEIGHT", "0.65"))
RAG_KEYWORD_WEIGHT = float(os.environ.get("OCFIX_RAG_KEYWORD_WEIGHT", "0.35"))
RAG_KEYWORD_MIN_TOKEN_LEN = int(os.environ.get("OCFIX_RAG_KEYWORD_MIN_TOKEN_LEN", "3"))
RAG_DEFAULT_SOURCES = os.environ.get("OCFIX_RAG_SOURCES", "reports,verifications,rules,rule-candidates,web-cache")
RAG_AUTO_INDEX_DEFAULT = os.environ.get("OCFIX_RAG_AUTO_INDEX", "1") == "1"
RAG_AUTO_INDEX_SOURCES = os.environ.get("OCFIX_RAG_AUTO_INDEX_SOURCES", "reports,web-cache")
RAG_AUTO_INDEX_LIMIT = int(os.environ.get("OCFIX_RAG_AUTO_INDEX_LIMIT", "0"))
RAG_VECTOR_BACKEND = os.environ.get("OCFIX_RAG_VECTOR_BACKEND", "sqlite").strip().lower()
RAG_FAISS_INDEX_NAME = os.environ.get("OCFIX_RAG_FAISS_INDEX_NAME", "index")
RAG_FAISS_REBUILD_ON_INDEX = os.environ.get("OCFIX_RAG_FAISS_REBUILD_ON_INDEX", "1") == "1"
RAG_FAISS_FETCH_K = int(os.environ.get("OCFIX_RAG_FAISS_FETCH_K", "120"))

ENABLE_WEB_DEFAULT = os.environ.get("OCFIX_ENABLE_WEB", "0") == "1"
WEB_MODE_DEFAULT = os.environ.get("OCFIX_WEB_MODE", "live").strip().lower()
WEB_TIMEOUT_SECONDS = int(os.environ.get("OCFIX_WEB_TIMEOUT_SECONDS", "20"))
WEB_MAX_RELEASES = int(os.environ.get("OCFIX_WEB_MAX_RELEASES", "8"))
WEB_MAX_ISSUES = int(os.environ.get("OCFIX_WEB_MAX_ISSUES", "6"))
WEB_MAX_ISSUE_QUERIES = int(os.environ.get("OCFIX_WEB_MAX_ISSUE_QUERIES", "5"))
WEB_MAX_PRS = int(os.environ.get("OCFIX_WEB_MAX_PRS", "6"))
WEB_MAX_PR_QUERIES = int(os.environ.get("OCFIX_WEB_MAX_PR_QUERIES", "5"))
WEB_MAX_COMMENT_ISSUES = int(os.environ.get("OCFIX_WEB_MAX_COMMENT_ISSUES", "3"))
WEB_MAX_COMMENTS_PER_ISSUE = int(os.environ.get("OCFIX_WEB_MAX_COMMENTS_PER_ISSUE", "5"))
WEB_MAX_DOCS_QUERIES = int(os.environ.get("OCFIX_WEB_MAX_DOCS_QUERIES", "5"))
WEB_MAX_DOCS_PAGES = int(os.environ.get("OCFIX_WEB_MAX_DOCS_PAGES", "5"))
WEB_MAX_DOCS_PAGE_CHARS = int(os.environ.get("OCFIX_WEB_MAX_DOCS_PAGE_CHARS", "12000"))
WEB_MAX_CHANGELOG_CHARS = int(os.environ.get("OCFIX_WEB_MAX_CHANGELOG_CHARS", "20000"))
WEB_MAX_CHANGELOG_RELEVANT_LINES = int(os.environ.get("OCFIX_WEB_MAX_CHANGELOG_RELEVANT_LINES", "80"))
WEB_MAX_PR_DETAILS = int(os.environ.get("OCFIX_WEB_MAX_PR_DETAILS", "3"))
WEB_MAX_PR_FILES = int(os.environ.get("OCFIX_WEB_MAX_PR_FILES", "8"))
WEB_MAX_PATCH_CHARS = int(os.environ.get("OCFIX_WEB_MAX_PATCH_CHARS", "3500"))
WEB_UPSTREAM_EVAL_MAX_CHARS = int(os.environ.get("OCFIX_WEB_UPSTREAM_EVAL_MAX_CHARS", "70000"))
WEB_CACHE_TTL_SECONDS = int(os.environ.get("OCFIX_WEB_CACHE_TTL_SECONDS", str(6 * 60 * 60)))
WEB_ISSUES_CACHE_TTL_SECONDS = int(os.environ.get("OCFIX_WEB_ISSUES_CACHE_TTL_SECONDS", str(60 * 60)))
WEB_DOCS_CACHE_TTL_SECONDS = int(os.environ.get("OCFIX_WEB_DOCS_CACHE_TTL_SECONDS", str(24 * 60 * 60)))
GITHUB_TOKEN = os.environ.get("OCFIX_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")
OPENCLAW_GITHUB_REPO = os.environ.get("OCFIX_OPENCLAW_GITHUB_REPO", "openclaw/openclaw")
OPENCLAW_NPM_PACKAGE = os.environ.get("OCFIX_OPENCLAW_NPM_PACKAGE", "openclaw")
ALLOWED_WEB_HOSTS = parse_allowed_web_hosts(os.environ.get("OCFIX_ALLOWED_WEB_HOSTS"))
