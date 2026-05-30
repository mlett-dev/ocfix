from __future__ import annotations

from typing import Dict

from common import redact, trace_event
from ocfix_probes import ProbeSpec, register_probe, run_probe
from ocfix_types import OCFixState, ProbeObservation
from probes.local import (
    probe_configs,
    probe_local_search,
    probe_node_module_resolution,
    probe_npm_package,
    probe_openclaw_media_image_config,
    probe_package_dependency_check,
    probe_processes,
    probe_recent_sessions,
    probe_services,
    probe_versions,
)
from probes.ollama import probe_ollama_model_check, probe_ollama_status, probe_ollama_tags, probe_ollama_versions
from probes.selfhosted import (
    probe_anytype_configs,
    probe_anytype_logs,
    probe_anytype_processes,
    probe_matrix_config,
    probe_matrix_logs,
    probe_matrix_service_status,
    probe_nextcloud_config,
    probe_nextcloud_logs,
    probe_nextcloud_occ_status,
)
from probes.web import (
    probe_openclaw_changelog_slice,
    probe_openclaw_docs_pages,
    probe_openclaw_docs_search,
    probe_openclaw_github_issue_comments,
    probe_openclaw_github_issues,
    probe_openclaw_github_pr_details,
    probe_openclaw_github_prs,
    probe_openclaw_github_releases,
    probe_openclaw_registry_versions,
    probe_openclaw_upstream_relevance,
)
from rag.search import probe_rag_context
from rules import probe_rules

PROBES: Dict[str, ProbeSpec] = {}
register_probe(PROBES, "versions", "OpenClaw/Node/NPM Versionen und Pfade prüfen.", probe_versions, kind="local", components=["openclaw", "node", "npm"], validates_claim_types=["version_signal"], produces_claim_types=["version_signal"])
register_probe(PROBES, "services", "systemd/journalctl Status und Gateway-Logs lesen. Read-only.", probe_services, kind="local")
register_probe(PROBES, "recent_sessions", "Letzte OpenClaw Session-jsonl Dateien tailen. Read-only.", probe_recent_sessions, kind="local")
register_probe(PROBES, "configs", "OpenClaw Configs suchen und mit Secret-Redaction lesen. Read-only.", probe_configs, kind="local", components=["openclaw", "config"], validates_claim_types=["config_key"], produces_claim_types=["local_mismatch"], privacy_level="medium")
register_probe(PROBES, "openclaw_media_image_config", "OpenClaw tools.media.image und agents.defaults.imageModel strukturiert prüfen. Read-only.", probe_openclaw_media_image_config, kind="local", components=["openclaw", "media", "config"], validates_claim_types=["config_key"], produces_claim_types=["local_mismatch"], privacy_level="medium")
register_probe(PROBES, "npm_package", "Globales OpenClaw npm package.json und npm ls prüfen. Read-only.", probe_npm_package, kind="local")
register_probe(PROBES, "local_search", "Fehlersignatur lokal in Logs, Sessions und dist suchen. Read-only.", probe_local_search, kind="local")
register_probe(PROBES, "rag_context", "Semantische Suche im lokalen RAG-Index (Reports, Rules, Web-Cache). Read-only.", probe_rag_context, kind="rag", requires_rag=True, produces_claim_types=["known_issue", "workaround", "config_key"], cost="medium", privacy_level="medium")
register_probe(PROBES, "processes", "Laufende OpenClaw/Node/Ollama-Prozesse und ausgewählte Environment-Werte prüfen. Read-only.", probe_processes, kind="local")
register_probe(PROBES, "node_module_resolution", "Aus Fehlersignatur npm-Paket ableiten und Node-Import aus globalem/OpenClaw-Kontext testen. Read-only.", probe_node_module_resolution, kind="local", components=["node", "npm"], validates_claim_types=["known_issue", "missing_local_evidence"], produces_claim_types=["local_mismatch"])
register_probe(PROBES, "package_dependency_check", "OpenClaw package.json gezielt auf das betroffene npm-Paket prüfen. Read-only.", probe_package_dependency_check, kind="local", components=["openclaw", "npm"], validates_claim_types=["known_issue", "missing_local_evidence"], produces_claim_types=["local_mismatch"])
register_probe(PROBES, "rules", "YAML-Diagnose-Regeln laden und gegen den aktuellen Fehler matchen. Read-only.", probe_rules, kind="rule")
register_probe(PROBES, "openclaw_github_releases", "OpenClaw GitHub Releases via allowlist/cached Web-Fetch prüfen. Read-only.", probe_openclaw_github_releases, kind="web", requires_web=True)
register_probe(PROBES, "openclaw_registry_versions", "OpenClaw npm Registry dist-tags, installierte/latest Versionen und Dependencies prüfen. Read-only.", probe_openclaw_registry_versions, kind="web", requires_web=True)
register_probe(PROBES, "openclaw_github_issues", "OpenClaw GitHub Issues mit aus Fehlersignatur abgeleiteten Queries suchen. Read-only.", probe_openclaw_github_issues, kind="web", requires_web=True)
register_probe(PROBES, "openclaw_github_issue_comments", "Kommentare zu den relevantesten gefundenen OpenClaw GitHub Issues laden. Read-only.", probe_openclaw_github_issue_comments, kind="web", requires_web=True)
register_probe(PROBES, "openclaw_github_prs", "OpenClaw GitHub Pull Requests mit aus Fehlersignatur abgeleiteten Queries suchen. Read-only.", probe_openclaw_github_prs, kind="web", requires_web=True)
register_probe(PROBES, "openclaw_github_pr_details", "Details und geänderte Dateien/Patch-Auszüge zu relevanten OpenClaw PRs laden. Read-only.", probe_openclaw_github_pr_details, kind="web", requires_web=True)
register_probe(PROBES, "openclaw_docs_search", "OpenClaw Docs-Trefferliste via `openclaw docs` durchsuchen. Read-only.", probe_openclaw_docs_search, kind="web", requires_web=True)
register_probe(PROBES, "openclaw_docs_pages", "Vollständige docs.openclaw.ai-Seiten aus OpenClaw-Docs-Treffern abrufen und extrahieren. Read-only.", probe_openclaw_docs_pages, kind="web", requires_web=True)
register_probe(PROBES, "openclaw_changelog_slice", "OpenClaw CHANGELOG.md laden und Einträge seit installierter Version plus relevante Treffer extrahieren. Read-only.", probe_openclaw_changelog_slice, kind="web", requires_web=True)
register_probe(PROBES, "openclaw_upstream_relevance", "Bereits geladene OpenClaw-Upstream-Quellen auf Relevanz für den lokalen Fehler bewerten. Read-only.", probe_openclaw_upstream_relevance, kind="web", requires_web=True)
register_probe(PROBES, "ollama_versions", "Ollama CLI-Version und Pfad prüfen. Read-only.", probe_ollama_versions, kind="local")
register_probe(PROBES, "ollama_status", "Ollama Service/API-Grundstatus und Modellliste prüfen. Read-only.", probe_ollama_status, kind="local")
register_probe(PROBES, "ollama_tags", "Ollama /api/tags lokal abrufen und verfügbare Modelle listen. Read-only.", probe_ollama_tags, kind="local", components=["ollama", "model"], validates_claim_types=["version_signal", "known_issue"], produces_claim_types=["missing_local_evidence"])
register_probe(PROBES, "ollama_model_check", "Erwartetes Ollama-Modell gegen /api/tags prüfen. Read-only.", probe_ollama_model_check, kind="local", components=["ollama", "model"], validates_claim_types=["known_issue", "missing_local_evidence"], produces_claim_types=["local_mismatch"])
register_probe(PROBES, "nextcloud_occ_status", "Nextcloud occ status via PHP ausfuehren. Read-only.", probe_nextcloud_occ_status, kind="local")
register_probe(PROBES, "nextcloud_config", "Nextcloud config.php unter scan_roots suchen und redacted lesen. Read-only.", probe_nextcloud_config, kind="local")
register_probe(PROBES, "nextcloud_logs", "Nextcloud Logs unter scan_roots finden und tailen. Read-only.", probe_nextcloud_logs, kind="local")
register_probe(PROBES, "matrix_service_status", "Matrix Synapse/Conduit/Dendrite systemd Status pruefen. Read-only.", probe_matrix_service_status, kind="local")
register_probe(PROBES, "matrix_config", "Matrix Homeserver-Konfiguration unter scan_roots suchen und redacted lesen. Read-only.", probe_matrix_config, kind="local")
register_probe(PROBES, "matrix_logs", "Matrix Logs unter scan_roots finden und tailen. Read-only.", probe_matrix_logs, kind="local")
register_probe(PROBES, "anytype_processes", "Anytype/any-sync Prozesse suchen. Read-only.", probe_anytype_processes, kind="local")
register_probe(PROBES, "anytype_configs", "Anytype Config-/Compose-Kandidaten unter scan_roots lesen. Read-only.", probe_anytype_configs, kind="local")
register_probe(PROBES, "anytype_logs", "Anytype Logs unter scan_roots finden und tailen. Read-only.", probe_anytype_logs, kind="local")


def run_registered_probe(name: str, state: OCFixState) -> ProbeObservation:
    return run_probe(PROBES, name, state, trace_event=trace_event, redact=redact)
