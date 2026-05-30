#!/usr/bin/env python3
from __future__ import annotations

from cli import app
from graph import build_graph as build_graph
from probes.registry import PROBES as PROBES
from probes.registry import run_registered_probe as run_registered_probe
from rag.index import rag_index_sources as rag_index_sources
from rag.index import rag_rebuild_faiss_from_sqlite as rag_rebuild_faiss_from_sqlite
from rag.index import rag_stats as rag_stats
from rag.search import rag_search as rag_search

__all__ = [
    "PROBES",
    "app",
    "build_graph",
    "rag_index_sources",
    "rag_rebuild_faiss_from_sqlite",
    "rag_search",
    "rag_stats",
    "run_registered_probe",
]

if __name__ == "__main__":
    app()
