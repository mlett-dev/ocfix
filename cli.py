from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from pathlib import Path
from typing import Any, Optional

import typer
import yaml
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from actions import evaluate_plan_application, fix_plan_id, load_fix_plan, read_audit_events, write_audit_event
from common import (
    default_openclaw_profiles,
    latest_report_path,
    parse_csv,
    read_report_file,
    redact,
    slugify,
    trace_event,
)
from config import (
    APP_ROOT,
    DB_PATH,
    DEFAULT_MODEL,
    EMBEDDING_MODEL,
    ENABLE_RAG_DEFAULT,
    ENABLE_WEB_DEFAULT,
    OCFIX_FIXTURE_DIR,
    RAG_AUTO_INDEX_DEFAULT,
    RAG_AUTO_INDEX_SOURCES,
    RAG_DB_PATH,
    RAG_DEFAULT_SOURCES,
    RAG_FAISS_DIR,
    RAG_SEARCH_MODE,
    RAG_TOP_K,
    RAG_VECTOR_BACKEND,
    REPORT_DIR,
    RULE_CANDIDATES_DIR,
    RULES_DIR,
    OCFIX_SCAN_ROOTS,
    TRACE_DIR,
    VERIFY_DIR,
    WEB_CACHE_DIR,
)
from doctor import build_doctor_report
from fix_plan import build_fix_plan
from graph import build_graph
from init_config import DEFAULT_TARGETS, initialize_env
from llm import make_llm, response_text
from ocfix_probes import append_probe_result, probe_descriptions, probe_names
from ocfix_types import OCFixState
from probes.registry import PROBES, run_registered_probe
from rag.index import normalize_rag_vector_backend, rag_index_sources, rag_rebuild_faiss_from_sqlite, rag_stats
from rag.search import rag_search
from reports import (
    build_diagnosis_result,
    build_evidence_items,
    build_evidence_summary,
    build_report_json,
    compact_observation,
)
from rules import load_rules, run_rule_tests, validate_rule_candidate, validate_rule_schema, validate_rules
from status import build_status_report
from targets import all_target_summaries, get_target, probe_catalog_for_target, target_names
from web_cache import normalize_web_mode, set_web_mode_override

app = typer.Typer(no_args_is_help=True)
console = Console()
PROJECT_ROOT = Path(__file__).resolve().parent
OPENCLAW_NPM_MISSING_FIXTURE = PROJECT_ROOT / "examples" / "fixtures" / "openclaw-npm-missing"
OPENCLAW_MEDIA_IMAGE_MISSING_CONFIG_FIXTURE = (
    PROJECT_ROOT / "examples" / "fixtures" / "openclaw-media-image-missing-config"
)
OPENCLAW_NEW_UPSTREAM_CONFIG_KEY_FIXTURE = PROJECT_ROOT / "examples" / "fixtures" / "openclaw-new-upstream-config-key"
OPENCLAW_UPSTREAM_ISSUE_ONLY_FIXTURE = PROJECT_ROOT / "examples" / "fixtures" / "openclaw-upstream-issue-only"
OPENCLAW_FIXED_IN_NEWER_VERSION_FIXTURE = PROJECT_ROOT / "examples" / "fixtures" / "openclaw-fixed-in-newer-version"
DEMO_FIXTURES = {
    "npm-missing-dependency": OPENCLAW_NPM_MISSING_FIXTURE,
    "openclaw-npm-missing": OPENCLAW_NPM_MISSING_FIXTURE,
    "openclaw-media-image-missing-config": OPENCLAW_MEDIA_IMAGE_MISSING_CONFIG_FIXTURE,
    "openclaw-new-upstream-config-key": OPENCLAW_NEW_UPSTREAM_CONFIG_KEY_FIXTURE,
    "openclaw-upstream-issue-only": OPENCLAW_UPSTREAM_ISSUE_ONLY_FIXTURE,
    "openclaw-fixed-in-newer-version": OPENCLAW_FIXED_IN_NEWER_VERSION_FIXTURE,
}
PURGE_SOURCE_NAMES = {"reports", "traces", "web-cache", "rag"}


def ensure_runtime_dirs() -> None:
    APP_ROOT.mkdir(parents=True, exist_ok=True)
    (APP_ROOT / "state").mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    RULES_DIR.mkdir(parents=True, exist_ok=True)
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    WEB_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def purge_targets(sources: str) -> list[dict[str, Any]]:
    selected = parse_csv(sources) or sorted(PURGE_SOURCE_NAMES)
    unknown = [source for source in selected if source not in PURGE_SOURCE_NAMES]
    if unknown:
        allowed = ", ".join(sorted(PURGE_SOURCE_NAMES))
        raise typer.BadParameter(f"Unbekannte purge source: {', '.join(unknown)}. Erlaubt: {allowed}")

    mapping: dict[str, list[Path]] = {
        "reports": [REPORT_DIR],
        "traces": [TRACE_DIR],
        "web-cache": [WEB_CACHE_DIR],
        "rag": [RAG_DB_PATH, RAG_FAISS_DIR],
    }
    return [
        {
            "source": source,
            "path": str(path),
            "exists": path.exists(),
            "kind": "dir" if path.is_dir() else "file" if path.is_file() else "missing",
        }
        for source in selected
        for path in mapping[source]
    ]


def delete_purge_target(path: Path) -> bool:
    if path.is_dir():
        shutil.rmtree(path)
        return True
    if path.is_file():
        path.unlink()
        return True
    return False


def resolve_fixture_dir(fixture_dir: Optional[Path], demo_name: Optional[str] = None) -> Optional[Path]:
    selected = fixture_dir
    if selected is None and OCFIX_FIXTURE_DIR:
        selected = Path(OCFIX_FIXTURE_DIR)
    if selected is None and demo_name:
        selected = DEMO_FIXTURES.get(demo_name)
        if selected is None:
            available = ", ".join(sorted(DEMO_FIXTURES))
            raise typer.BadParameter(f"Unbekannte Demo-Fixture: {demo_name}. Verfügbar: {available}")
    if selected is None:
        return None

    resolved = selected.expanduser().resolve()
    if not resolved.is_dir():
        raise typer.BadParameter(f"Fixture-Verzeichnis nicht gefunden: {resolved}")
    if not (resolved / "fixture.json").is_file():
        raise typer.BadParameter(f"Fixture metadata fehlt: {resolved / 'fixture.json'}")
    return resolved


def load_fixture_context(fixture_dir: Optional[Path], demo_name: Optional[str] = None) -> dict[str, Any]:
    resolved = resolve_fixture_dir(fixture_dir, demo_name=demo_name)
    if resolved is None:
        return {}

    metadata = json.loads((resolved / "fixture.json").read_text(encoding="utf-8"))
    problem_file = resolved / str(metadata.get("problem_file", "problem.txt"))
    if not problem_file.is_file():
        raise typer.BadParameter(f"Fixture problem file fehlt: {problem_file}")

    state_dirs = [(resolved / str(path)).resolve() for path in metadata.get("state_dirs", [])]
    npm_root = (resolved / str(metadata["npm_root"])).resolve() if metadata.get("npm_root") else None
    openclaw_package_dir = (
        (resolved / str(metadata["openclaw_package_dir"])).resolve() if metadata.get("openclaw_package_dir") else None
    )

    return {
        "dir": resolved,
        "metadata": metadata,
        "problem": problem_file.read_text(encoding="utf-8"),
        "state_dirs": state_dirs,
        "npm_root": npm_root,
        "openclaw_package_dir": openclaw_package_dir,
    }


def build_initial_state(
    problem: str,
    *,
    max_rounds: int,
    thread_id: Optional[str],
    profiles: Optional[str],
    state_dirs: Optional[str],
    web: bool,
    rag: bool,
    rag_auto_index: Optional[bool],
    target: str = "openclaw",
    web_mode: Optional[str] = None,
    scan_roots: Optional[str] = None,
    fixture_context: Optional[dict[str, Any]] = None,
    use_env_defaults: bool = True,
) -> OCFixState:
    try:
        target_info = get_target(target)
    except ValueError as e:
        raise typer.BadParameter(str(e))

    fixture_context = fixture_context or {}
    tid = thread_id or slugify(problem)[:40] + "-" + dt.datetime.now().strftime("%Y%m%d%H%M%S")
    parsed_state_dirs = parse_csv(state_dirs)
    parsed_scan_roots = parse_csv(scan_roots) or parse_csv(OCFIX_SCAN_ROOTS)
    fixture_state_dirs = [str(path) for path in fixture_context.get("state_dirs", [])]
    facts: dict[str, Any] = {}
    enable_web_default = ENABLE_WEB_DEFAULT if use_env_defaults else False
    enable_rag_default = ENABLE_RAG_DEFAULT if use_env_defaults else False
    rag_auto_index_default = RAG_AUTO_INDEX_DEFAULT if use_env_defaults else False

    if fixture_context:
        metadata = fixture_context.get("metadata", {})
        facts["fixture"] = {
            "id": metadata.get("id"),
            "title": metadata.get("title"),
            "dir": str(fixture_context.get("dir")),
            "expected_category": metadata.get("expected_category"),
            "expected_package": metadata.get("expected_package"),
            "contains_private_data": metadata.get("contains_private_data"),
        }

    initial: OCFixState = {
        "user_problem": problem,
        "thread_id": tid,
        "target": target_info.name,
        "max_rounds": max_rounds,
        "round": 0,
        "openclaw_profiles": parse_csv(profiles) or default_openclaw_profiles(),
        "openclaw_state_dirs": parsed_state_dirs or fixture_state_dirs,
        "scan_roots": parsed_scan_roots,
        "enable_web": bool(web or enable_web_default),
        "web_mode": normalize_web_mode(web_mode or ("live" if web else None)),
        "enable_rag": bool(rag or enable_rag_default),
        "rag_auto_index": bool(
            (rag_auto_index_default if rag_auto_index is None else rag_auto_index)
            and (rag or web or enable_rag_default or enable_web_default or rag_auto_index is True)
        ),
        "rag_auto_index_sources": parse_csv(RAG_AUTO_INDEX_SOURCES),
        "facts": facts,
        "observations": [],
        "ran_probes": [],
    }

    if fixture_context:
        initial["fixture_dir"] = str(fixture_context.get("dir"))
    if fixture_context.get("npm_root"):
        initial["npm_root"] = str(fixture_context["npm_root"])
    if fixture_context.get("openclaw_package_dir"):
        initial["openclaw_package_dir"] = str(fixture_context["openclaw_package_dir"])

    return initial


def run_diagnosis_state(initial: OCFixState) -> OCFixState:
    ensure_runtime_dirs()
    set_web_mode_override(str(initial.get("web_mode") or "live"))
    config = {
        "configurable": {
            "thread_id": initial["thread_id"],
        }
    }

    try:
        with SqliteSaver.from_conn_string(str(DB_PATH)) as checkpointer:
            graph = build_graph().compile(checkpointer=checkpointer)
            return graph.invoke(initial, config=config)
    finally:
        set_web_mode_override(None)


def print_diagnosis_result(result: OCFixState) -> None:
    console.print(f"\n[green]Report gespeichert:[/green] {result.get('report_path')}\n")
    if result.get("report_json_path"):
        console.print(f"[green]JSON-Report gespeichert:[/green] {result.get('report_json_path')}\n")
    if result.get("fix_plan_path"):
        console.print(f"[green]Fix-Plan gespeichert:[/green] {result.get('fix_plan_path')}\n")
    auto_index_result = (result.get("facts", {}) or {}).get("rag_auto_index_result")
    if auto_index_result:
        console.print("[green]RAG Auto-Index:[/green]")
        console.print_json(json.dumps(auto_index_result, ensure_ascii=False, indent=2, default=str))
        console.print()

    console.print(Markdown(result.get("report", "")))


def latest_fix_plan_path() -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    plans = sorted(REPORT_DIR.glob("*.fix-plan.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not plans:
        raise typer.BadParameter(f"Keine Fix-Plans gefunden in {REPORT_DIR}")
    return plans[0]


def resolve_fix_plan_reference(reference: Optional[str]) -> Path:
    if not reference:
        return latest_fix_plan_path()

    path = Path(reference).expanduser()
    if path.is_file():
        if path.suffix == ".md":
            sibling = path.with_suffix("").with_suffix(".fix-plan.json")
            if sibling.is_file():
                return sibling
        return path

    matches = sorted(REPORT_DIR.glob(f"*{reference}*.fix-plan.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if matches:
        return matches[0]

    raise typer.BadParameter(f"Fix-Plan nicht gefunden: {reference}")


def report_json_path_for(report_path: Path) -> Path:
    if report_path.name.endswith(".report.json"):
        return report_path
    if report_path.suffix == ".md":
        return report_path.with_suffix("").with_suffix(".report.json")
    return report_path.with_suffix(".report.json")


def markdown_report_path_for(report_path: Path) -> Path:
    if report_path.name.endswith(".report.json"):
        return report_path.with_name(report_path.name.removesuffix(".report.json") + ".md")
    return report_path


def load_report_json_for(report_path: Path) -> dict[str, Any]:
    json_path = report_json_path_for(report_path)
    if not json_path.is_file():
        return {
            "available": False,
            "path": str(json_path),
            "note": "No sibling .report.json found for this Markdown report.",
        }

    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return {
            "available": False,
            "path": str(json_path),
            "error": str(e),
        }

    if not isinstance(data, dict):
        return {
            "available": False,
            "path": str(json_path),
            "error": "JSON report is not an object.",
        }

    return {
        "available": True,
        "path": str(json_path),
        "data": data,
    }


def resolve_rule_candidate_reference(reference: Optional[str]) -> Path:
    RULE_CANDIDATES_DIR.mkdir(parents=True, exist_ok=True)
    if reference:
        path = Path(reference).expanduser()
        if path.is_file():
            return path
        matches = sorted(
            RULE_CANDIDATES_DIR.glob(f"*{reference}*.candidate.y*ml"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if matches:
            return matches[0]
        raise typer.BadParameter(f"Regelkandidat nicht gefunden: {reference}")

    candidates = sorted(RULE_CANDIDATES_DIR.glob("*.candidate.y*ml"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise typer.BadParameter(f"Keine Regelkandidaten gefunden in {RULE_CANDIDATES_DIR}")
    return candidates[0]


def load_rule_candidate(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as e:
        raise typer.BadParameter(f"Regelkandidat konnte nicht gelesen werden: {e}")
    if not isinstance(data, dict):
        raise typer.BadParameter("Regelkandidat ist kein YAML-Mapping.")
    data["id"] = slugify(str(data.get("id") or path.stem.removesuffix(".candidate")))
    return data


def rule_path_for_id(rule_id: str) -> Path:
    return RULES_DIR / f"{slugify(rule_id)}.yaml"


def build_rule_promotion(candidate_path: Path, *, force: bool = False) -> dict[str, Any]:
    candidate = load_rule_candidate(candidate_path)
    candidate_errors = validate_rule_candidate(candidate)
    schema_errors = validate_rule_schema(candidate)
    test_result = run_rule_tests(candidate) if not schema_errors else {"ok": False, "cases": [], "failures": []}
    output_path = rule_path_for_id(str(candidate["id"]))
    exists = output_path.exists()
    errors = list(candidate_errors)
    if exists and not force:
        errors.append(f"{candidate['id']}: active rule already exists at {output_path}; use --force to overwrite")
    return {
        "schema_version": "ocfix.rule_promotion.v1",
        "ok": not errors and bool(test_result.get("ok")),
        "candidate_path": str(candidate_path),
        "output_path": str(output_path),
        "rule_id": candidate["id"],
        "candidate_errors": candidate_errors,
        "schema_errors": schema_errors,
        "test_result": test_result,
        "would_overwrite": exists,
        "errors": errors,
    }


def run_fixture_probe_sequence(state: OCFixState, probe_sequence: list[str]) -> OCFixState:
    working_state = state
    for probe_name in probe_sequence:
        if probe_name not in PROBES:
            continue
        result = run_registered_probe(probe_name, working_state)
        working_state = append_probe_result(working_state, probe_name, result)
    return working_state


def build_demo_report(state: OCFixState) -> OCFixState:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    fix_plan = state.get("fix_plan") or build_fix_plan(state)
    evidence_items = state.get("evidence_items") or build_evidence_items(state)
    diagnosis_result = state.get("diagnosis_result") or build_diagnosis_result(state, evidence_items, fix_plan)
    state_with_plan: OCFixState = {
        **state,
        "fix_plan": fix_plan,
        "evidence_items": evidence_items,
        "diagnosis_result": diagnosis_result,
    }
    facts = state.get("facts", {}) or {}
    fixture = facts.get("fixture", {}) if isinstance(facts.get("fixture"), dict) else {}
    observations = [compact_observation(obs) for obs in state.get("observations", []) if isinstance(obs, dict)]
    now = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    fixture_id = str(fixture.get("id") or "demo")
    report = f"""# OCFix Demo Report: {fixture.get("title", fixture_id)}

## Demo Fixture

```json
{json.dumps(fixture, ensure_ascii=False, indent=2, default=str)}
```

## Problem

{state.get("user_problem", "").strip()}

## Deterministische Diagnose

OCFix hat die synthetische Fixture offline und read-only ausgewertet. Es wurden keine privaten OpenClaw-Daten und keine Web-Quellen benötigt.

## Ausgeführte Probes

```json
{json.dumps(state.get("ran_probes", []), ensure_ascii=False, indent=2)}
```

## Kompakte Evidenz

```json
{json.dumps(observations, ensure_ascii=False, indent=2, default=str)}
```

## Evidence Items

```json
{json.dumps(evidence_items, ensure_ascii=False, indent=2, default=str)}
```

## Strukturierte Diagnose

```json
{json.dumps(diagnosis_result, ensure_ascii=False, indent=2, default=str)}
```

## Strukturierter Fix-Plan

```json
{json.dumps(fix_plan, ensure_ascii=False, indent=2, default=str)}
```

## Erwarteter Befund

- Fehlerklasse: `{fixture.get("expected_category", "unknown")}`
- Betroffenes Paket: `{fixture.get("expected_package", "unknown")}`
- Riskante Änderungen: nicht ausgeführt
- Nächster sicherer Schritt: Fix-Plan strukturieren und vor Ausführung über Safety/Approval freigeben
"""
    path = REPORT_DIR / f"{now}-demo-{slugify(fixture_id)}.md"
    report_json_path = REPORT_DIR / f"{now}-demo-{slugify(fixture_id)}.report.json"
    fix_plan_path = REPORT_DIR / f"{now}-demo-{slugify(fixture_id)}.fix-plan.json"
    evidence_summary = build_evidence_summary(state_with_plan)
    report_json = build_report_json(
        state_with_plan,
        evidence_summary=evidence_summary,
        evidence_items=evidence_items,
        diagnosis_result=diagnosis_result,
        fix_plan=fix_plan,
    )
    path.write_text(report, encoding="utf-8")
    report_json_path.write_text(
        json.dumps(report_json, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    fix_plan_path.write_text(json.dumps(fix_plan, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    return {
        **state_with_plan,
        "report": report,
        "report_path": str(path),
        "report_json_path": str(report_json_path),
        "fix_plan_path": str(fix_plan_path),
    }


@app.command()
def diagnose(
    problem: str = typer.Argument(..., help="Fehlerbeschreibung, Logauszug oder konkrete Frage"),
    max_rounds: int = typer.Option(2, help="Maximale Ermittlungsrunden nach dem Basiskontext"),
    thread_id: Optional[str] = typer.Option(None, help="Stabile ID zum Fortsetzen/Checkpointing"),
    target: str = typer.Option("openclaw", "--target", help="Zielsystem: openclaw, ollama, nextcloud, matrix, anytype."),
    profiles: Optional[str] = typer.Option(
        None,
        "--profiles",
        help="Kommagetrennte OpenClaw-Profile, z. B. default,public",
    ),
    state_dirs: Optional[str] = typer.Option(
        None,
        "--state-dirs",
        help="Kommagetrennte OpenClaw-State-Dirs, z. B. /home/user/.openclaw,/home/user/.openclaw-public",
    ),
    scan_roots: Optional[str] = typer.Option(
        None,
        "--scan-roots",
        help="Optionale Allowlist fuer lokale Suchwurzeln; local_search durchsucht nur diese Pfade/Unterpfade.",
    ),
    fixture_dir: Optional[Path] = typer.Option(
        None,
        "--fixture-dir",
        help="Synthetisches Fixture-Verzeichnis mit fixture.json; setzt State-/NPM-Pfade für reproduzierbare Diagnose.",
    ),
    web: bool = typer.Option(
        False,
        "--web",
        help="OpenClaw Upstream-Recherche aktivieren: Releases + npm Registry + Changelog + Issues/Kommentare + PRs/Details + Docs/Pages + Relevanzbewertung. Alternativ OCFIX_ENABLE_WEB=1.",
    ),
    web_mode: str = typer.Option(
        "live",
        "--web-mode",
        help="Web-Policy fuer Web-Cache: offline, cached-only oder live.",
    ),
    rag: bool = typer.Option(
        False,
        "--rag",
        help="Lokale RAG-Suche über indexierte Reports/Rules/Web-Cache aktivieren. Alternativ OCFIX_ENABLE_RAG=1.",
    ),
    rag_auto_index: Optional[bool] = typer.Option(
        None,
        "--rag-auto-index/--no-rag-auto-index",
        help="Nach der Diagnose Reports/Web-Cache automatisch in den RAG-Index schreiben. Default: aktiv, wenn --rag oder --web aktiv ist.",
    ),
):
    """Read-only OpenClaw Diagnose ausführen."""

    fixture_context = load_fixture_context(fixture_dir)
    initial = build_initial_state(
        problem,
        max_rounds=max_rounds,
        thread_id=thread_id,
        target=target,
        profiles=profiles,
        state_dirs=state_dirs,
        scan_roots=scan_roots,
        web=web,
        web_mode=web_mode,
        rag=rag,
        rag_auto_index=rag_auto_index,
        fixture_context=fixture_context,
    )

    console.print(
        f"[bold]ocfix diagnose[/bold] thread_id={initial['thread_id']} target={initial['target']} model={DEFAULT_MODEL}"
    )
    if fixture_context:
        console.print(f"[cyan]Fixture:[/cyan] {fixture_context['dir']}")

    result = run_diagnosis_state(initial)
    print_diagnosis_result(result)


@app.command("demo")
def demo(
    name: str = typer.Argument(
        "npm-missing-dependency",
        help="Demo-Name. Aktuell verfügbar: npm-missing-dependency, openclaw-npm-missing.",
    ),
    fixture_dir: Optional[Path] = typer.Option(
        None,
        "--fixture-dir",
        help="Optionales Fixture-Verzeichnis. Ohne Angabe wird die eingebaute Demo-Fixture genutzt.",
    ),
    thread_id: Optional[str] = typer.Option(None, help="Stabile ID für den Demo-Lauf."),
    show_report: bool = typer.Option(True, "--show-report/--no-show-report", help="Demo-Report im Terminal anzeigen."),
):
    """Reproduzierbare Offline-Demo gegen synthetische Fixture-Daten ausführen."""

    ensure_runtime_dirs()
    fixture_context = load_fixture_context(fixture_dir, demo_name=name)
    metadata = fixture_context["metadata"]
    demo_thread_id = thread_id or f"demo-{metadata.get('id', name)}-" + dt.datetime.now().strftime("%Y%m%d%H%M%S")
    initial = build_initial_state(
        fixture_context["problem"],
        max_rounds=0,
        thread_id=demo_thread_id,
        target=str(metadata.get("target") or "openclaw"),
        profiles="fixture",
        state_dirs=None,
        scan_roots=None,
        web=False,
        rag=False,
        rag_auto_index=False,
        fixture_context=fixture_context,
        use_env_defaults=False,
    )
    probe_sequence = metadata.get("recommended_probe_sequence", [])
    if not isinstance(probe_sequence, list) or not probe_sequence:
        probe_sequence = [
            "recent_sessions",
            "configs",
            "local_search",
            "npm_package",
            "package_dependency_check",
            "rules",
        ]

    result = run_fixture_probe_sequence(initial, [str(probe) for probe in probe_sequence])
    result = build_demo_report(result)

    console.print(f"[bold]ocfix demo[/bold] name={name} thread_id={demo_thread_id}")
    console.print(f"[cyan]Fixture:[/cyan] {fixture_context['dir']}")
    console.print(f"[green]Demo-Report gespeichert:[/green] {result.get('report_path')}")
    console.print_json(
        json.dumps(
            {
                "expected_category": metadata.get("expected_category"),
                "expected_package": metadata.get("expected_package"),
                "ran_probes": result.get("ran_probes", []),
                "report_path": result.get("report_path"),
                "report_json_path": result.get("report_json_path"),
                "fix_plan_path": result.get("fix_plan_path"),
                "fix_plan_risk": (result.get("fix_plan", {}) or {}).get("risk_level"),
                "fix_plan_requires_approval": (result.get("fix_plan", {}) or {}).get("requires_approval"),
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )
    if show_report:
        console.print(Markdown(result.get("report", "")))


@app.command("plan")
def show_plan(
    reference: Optional[str] = typer.Argument(
        None,
        help="Fix-Plan JSON, Markdown-Report mit gleichnamigem Fix-Plan, Thread-/Datei-Suchbegriff oder leer fuer neuesten Plan.",
    ),
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbares Ergebnis ausgeben."),
):
    """Strukturierten Fix-Plan und daraus abgeleitete Action-Bewertung anzeigen."""

    path = resolve_fix_plan_reference(reference)
    plan_data = load_fix_plan(path)
    evaluation = evaluate_plan_application(plan_data)
    payload = {
        "fix_plan_path": str(path),
        "plan_id": fix_plan_id(plan_data),
        "fix_plan": plan_data,
        "action_evaluation": evaluation,
    }
    if json_output:
        console.print_json(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return

    console.print(f"[green]Fix-Plan:[/green] {path}")
    console.print(f"[cyan]Plan-ID:[/cyan] {fix_plan_id(plan_data)}")
    console.print_json(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )


@app.command("apply")
def apply_fix_plan(
    plan_file: Path = typer.Argument(..., help="Pfad zu einem .fix-plan.json"),
    approve: Optional[str] = typer.Option(
        None,
        "--approve",
        help="Explizite Plan-ID-Freigabe. Ohne passende ID werden approval-pflichtige Aktionen blockiert.",
    ),
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbares Ergebnis ausgeben."),
):
    """Fix-Plan gegen die Safety-Policy pruefen und auditieren; fuehrt noch keine Befehle aus."""

    plan_data = load_fix_plan(plan_file.expanduser())
    evaluation = evaluate_plan_application(plan_data, approve=approve)
    audit_file = write_audit_event(
        {
            "kind": "apply_plan",
            "plan_path": str(plan_file.expanduser()),
            "evaluation": evaluation,
        }
    )
    payload = {
        "audit_file": str(audit_file),
        "action_evaluation": evaluation,
    }
    if json_output:
        console.print_json(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    else:
        console.print(f"[green]Audit-Log:[/green] {audit_file}")
        console.print_json(json.dumps(evaluation, ensure_ascii=False, indent=2, default=str))
    if evaluation["status"] == "blocked":
        raise typer.Exit(code=2)


@app.command("actions-log")
def actions_log(
    limit: int = typer.Option(20, "--limit", min=1, max=200, help="Maximale Anzahl Audit-Events."),
):
    """Letzte Action-/Approval-Audit-Events anzeigen."""

    console.print_json(json.dumps(read_audit_events(limit=limit), ensure_ascii=False, indent=2, default=str))


@app.command("purge")
def purge_command(
    sources: str = typer.Option(
        "reports,traces,web-cache,rag",
        "--sources",
        help="Kommagetrennte Quellen: reports,traces,web-cache,rag.",
    ),
    confirm: bool = typer.Option(False, "--confirm", help="Ausgewaehlte Artefakte wirklich loeschen."),
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbares Ergebnis ausgeben."),
):
    """Lokale Runtime-Artefakte kontrolliert loeschen; ohne --confirm nur Dry-run."""

    targets = purge_targets(sources)
    items = []
    for target in targets:
        path = Path(str(target["path"]))
        deleted = delete_purge_target(path) if confirm else False
        items.append({**target, "deleted": deleted})

    result = {
        "schema_version": "ocfix.purge.v1",
        "dry_run": not confirm,
        "sources": parse_csv(sources) or sorted(PURGE_SOURCE_NAMES),
        "targets": items,
    }
    if json_output:
        console.print_json(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return

    table = Table(title="OCFix Purge")
    table.add_column("Source")
    table.add_column("Path")
    table.add_column("Exists")
    table.add_column("Deleted")
    for item in items:
        table.add_row(str(item["source"]), str(item["path"]), str(item["exists"]), str(item["deleted"]))
    console.print(table)
    if not confirm:
        console.print("[yellow]Dry-run:[/yellow] erneut mit --confirm ausfuehren, um diese Artefakte zu loeschen.")


def print_doctor_table(report: dict[str, Any]) -> None:
    summary = Table(title="OCFix Doctor")
    summary.add_column("Section")
    summary.add_column("Status")
    summary.add_column("Details")
    summary.add_row("overall", str(report.get("status")), ", ".join(report.get("warnings", [])[:6]))
    summary.add_row("python", report["python"]["status"], f"{report['python']['version']} ({report['python']['executable']})")
    summary.add_row("privacy", report["privacy"]["status"], f"web_default={report['privacy']['web_enabled_by_default']}")
    summary.add_row("models", report["models"]["status"], f"chat_model={report['models']['chat_model']}")
    console.print(summary)

    modules = Table(title="Required Python Modules")
    modules.add_column("Package")
    modules.add_column("Status")
    modules.add_column("Hint")
    for module in report.get("modules", []):
        modules.add_row(str(module.get("name")), str(module.get("status")), str(module.get("hint") or ""))
    console.print(modules)

    commands = Table(title="Optional Commands")
    commands.add_column("Command")
    commands.add_column("Status")
    commands.add_column("Path")
    for command in report.get("commands", []):
        commands.add_row(str(command.get("name")), str(command.get("status")), str(command.get("path") or "not found"))
    console.print(commands)


@app.command("doctor")
def doctor_command(
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbaren Doctor-Report ausgeben."),
):
    """Read-only Umgebung, Dependencies, Pfade und Privacy-Defaults prüfen."""

    report = build_doctor_report()
    if json_output:
        console.print_json(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        print_doctor_table(report)
    if report.get("status") == "fail":
        raise typer.Exit(code=1)


def print_status_table(status: dict[str, Any]) -> None:
    overview = Table(title="OCFix Status")
    overview.add_column("Item")
    overview.add_column("Value")
    overview.add_row("reports", str(len(status.get("recent_reports", []))))
    overview.add_row("report_json", str(len(status.get("recent_report_json", []))))
    overview.add_row("fix_plans", str(len(status.get("recent_fix_plans", []))))
    overview.add_row("rules", str(status.get("rules", {}).get("active_count", 0)))
    overview.add_row("rag_docs", str(status.get("rag", {}).get("documents", 0)))
    overview.add_row("rag_chunks", str(status.get("rag", {}).get("chunks", 0)))
    overview.add_row("actions", str(len(status.get("recent_actions", []))))
    console.print(overview)

    reports_table = Table(title="Recent Reports")
    reports_table.add_column("Modified")
    reports_table.add_column("Path")
    for item in status.get("recent_reports", []):
        reports_table.add_row(str(item.get("modified_at")), str(item.get("path")))
    console.print(reports_table)

    actions_table = Table(title="Recent Actions")
    actions_table.add_column("Timestamp")
    actions_table.add_column("Kind")
    actions_table.add_column("Status")
    for event in status.get("recent_actions", []):
        evaluation = event.get("evaluation", {}) if isinstance(event.get("evaluation"), dict) else {}
        actions_table.add_row(str(event.get("ts")), str(event.get("kind")), str(evaluation.get("status", "")))
    console.print(actions_table)


@app.command("status")
def status_command(
    limit: int = typer.Option(5, "--limit", min=1, max=50, help="Anzahl der neuesten Reports/Actions."),
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbaren Status ausgeben."),
):
    """Letzte Reports, RAG-Stats, Rules und Action-Audits anzeigen."""

    report = build_status_report(limit=limit)
    if json_output:
        console.print_json(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        print_status_table(report)


@app.command("test-rules")
def test_rules_command(
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbares Ergebnis ausgeben."),
):
    """Aktive YAML-Regeln gegen Schema und eingebettete Testfaelle pruefen."""

    result = validate_rules(load_rules())
    if json_output:
        console.print_json(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        table = Table(title="OCFix Rule Tests")
        table.add_column("Rule")
        table.add_column("Schema")
        table.add_column("Tests")
        table.add_column("Problems")
        for item in result.get("results", []):
            problems = list(item.get("schema_errors", []))
            problems.extend(f"{failure.get('name')} expected={failure.get('expected')}" for failure in item.get("test_failures", []))
            table.add_row(
                str(item.get("rule_id")),
                "ok" if item.get("schema_ok") else "fail",
                "ok" if item.get("tests_ok") else "fail",
                "; ".join(problems),
            )
        console.print(table)
    if not result.get("ok"):
        raise typer.Exit(code=1)


@app.command("init")
def init_command(
    env_path: Path = typer.Option(Path(".env"), "--env-path", help="Zielpfad fuer die lokale .env-Datei."),
    force: bool = typer.Option(False, "--force", help="Bestehende .env ueberschreiben."),
    home: str = typer.Option("~/ai/ocfix", "--home", help="OCFIX_HOME fuer lokale Runtime-Artefakte."),
    target: str = typer.Option("openclaw", "--target", help="Zielsystem: openclaw, ollama, nextcloud, matrix, anytype."),
    profiles: str = typer.Option("default,public", "--profiles", help="Kommagetrennte OpenClaw-Profile."),
    state_dirs: str = typer.Option("", "--state-dirs", help="Kommagetrennte OpenClaw-State-Dirs."),
    fixture_dir: str = typer.Option("", "--fixture-dir", help="Optionales Fixture-Verzeichnis."),
    enable_web: bool = typer.Option(False, "--enable-web", help="Web-/Upstream-Probes per Default aktivieren."),
    enable_rag: bool = typer.Option(False, "--enable-rag", help="RAG per Default aktivieren."),
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbares Ergebnis ausgeben."),
):
    """Lokale .env und Runtime-Verzeichnisse initialisieren."""

    if target not in DEFAULT_TARGETS:
        allowed = ", ".join(sorted(DEFAULT_TARGETS))
        raise typer.BadParameter(f"Unbekanntes Target: {target}. Erlaubt: {allowed}")
    result = initialize_env(
        env_path=env_path.expanduser(),
        template_path=PROJECT_ROOT / ".env.example",
        force=force,
        home=home,
        target=target,
        profiles=profiles,
        state_dirs=state_dirs,
        fixture_dir=fixture_dir,
        enable_web=enable_web,
        enable_rag=enable_rag,
    )
    if json_output:
        console.print_json(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return

    if result["status"] == "skipped":
        console.print(f"[yellow]Init übersprungen:[/yellow] {result['reason']}")
        console.print(f"Pfad: {result['env_path']}")
        return

    console.print(f"[green]Env geschrieben:[/green] {result['env_path']}")
    console.print(f"[green]Runtime-Verzeichnisse:[/green] {len(result['created_runtime_dirs'])}")
    console.print("Nächste Checks:")
    console.print("  .venv/bin/python ocfix.py doctor")
    console.print("  .venv/bin/python ocfix.py demo npm-missing-dependency --no-show-report")


@app.command()
def list_probes(
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbaren Probe-Katalog ausgeben."),
    target: Optional[str] = typer.Option(None, "--target", help="Probe-Katalog auf ein Target begrenzen."),
):
    """Verfügbare read-only Probes anzeigen."""

    selected_probes = PROBES
    target_info = None
    if target:
        try:
            target_info = get_target(target)
            selected_probes = probe_catalog_for_target(target, PROBES)
        except ValueError as e:
            raise typer.BadParameter(str(e))

    if json_output:
        payload = {
            "target": target_info.name if target_info else None,
            "available_targets": target_names(),
            "probes": probe_descriptions(selected_probes),
        }
        console.print_json(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return

    title = f"OCFix Probe Catalog: {target_info.title}" if target_info else "OCFix Probe Catalog"
    table = Table(title=title)
    table.add_column("Probe")
    table.add_column("Kind")
    table.add_column("Risk")
    table.add_column("Web")
    table.add_column("RAG")
    table.add_column("Description")
    for name, spec in selected_probes.items():
        table.add_row(
            name,
            spec.kind,
            spec.risk_level,
            "yes" if spec.requires_web else "no",
            "yes" if spec.requires_rag else "no",
            spec.description,
        )
    console.print(table)


@app.command("targets")
def targets_command(
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbare Target-Definitionen ausgeben."),
):
    """Target-Packs, Probe-Sets, Docs-Provider und Rule-Kategorien anzeigen."""

    payload = {
        "schema_version": "ocfix.targets.v1",
        "targets": all_target_summaries(),
    }
    if json_output:
        console.print_json(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return

    table = Table(title="OCFix Targets")
    table.add_column("Target")
    table.add_column("Title")
    table.add_column("Baseline Probes")
    table.add_column("Docs")
    table.add_column("Rule Categories")
    for name, item in payload["targets"].items():
        table.add_row(
            name,
            str(item.get("title", "")),
            str(len(item.get("probe_set", {}).get("baseline", []))),
            str(len(item.get("docs_provider", {}).get("docs_urls", []))),
            ", ".join(item.get("rule_pack", {}).get("categories", [])),
        )
    console.print(table)


@app.command("upstream-check")
def upstream_check(
    profiles: Optional[str] = typer.Option(
        None,
        "--profiles",
        help="Kommagetrennte OpenClaw-Profile, z. B. default,public",
    ),
    state_dirs: Optional[str] = typer.Option(
        None,
        "--state-dirs",
        help="Kommagetrennte OpenClaw-State-Dirs.",
    ),
):
    """Nur v0.4.5 Upstream-Intel prüfen: Releases + npm Registry + Changelog + Issues/Kommentare + PRs/Details + Docs/Pages + Relevanzbewertung."""

    APP_ROOT.mkdir(parents=True, exist_ok=True)
    WEB_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    state: OCFixState = {
        "user_problem": "OpenClaw upstream check",
        "thread_id": "upstream-check-" + dt.datetime.now().strftime("%Y%m%d%H%M%S"),
        "round": 0,
        "max_rounds": 0,
        "openclaw_profiles": parse_csv(profiles) or default_openclaw_profiles(),
        "openclaw_state_dirs": parse_csv(state_dirs),
        "enable_web": True,
        "enable_rag": False,
        "rag_auto_index": False,
        "rag_auto_index_sources": [],
        "facts": {},
        "observations": [],
        "ran_probes": [],
    }

    upstream_probe_names = [
        "versions",
        "openclaw_github_releases",
        "openclaw_registry_versions",
        "openclaw_changelog_slice",
        "openclaw_github_issues",
        "openclaw_github_issue_comments",
        "openclaw_github_prs",
        "openclaw_github_pr_details",
        "openclaw_docs_search",
        "openclaw_docs_pages",
        "openclaw_upstream_relevance",
    ]

    for probe_name in upstream_probe_names:
        result = run_registered_probe(probe_name, state)
        state = append_probe_result(state, probe_name, result)

    observations_by_name = {obs.get("name"): obs for obs in state.get("observations", []) if isinstance(obs, dict)}
    result = {
        name: compact_observation(observations_by_name.get(name, {"name": name, "error": "missing observation"}))
        for name in upstream_probe_names
    }

    console.print_json(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("rag-index")
def rag_index_command(
    sources: Optional[str] = typer.Option(
        None,
        "--sources",
        help="Kommagetrennte Quellen: reports,verifications,rules,rule-candidates,web-cache,sessions,configs",
    ),
    reset: bool = typer.Option(False, "--reset", help="Bestehenden RAG-Index vorher löschen."),
    limit: int = typer.Option(0, "--limit", help="Maximale Anzahl Dokumente zum Testen, 0 = kein Limit."),
    profiles: Optional[str] = typer.Option(
        None, "--profiles", help="OpenClaw-Profile für sessions/configs, z. B. default,public"
    ),
    state_dirs: Optional[str] = typer.Option(
        None, "--state-dirs", help="Explizite OpenClaw-State-Dirs für sessions/configs."
    ),
):
    """Lokalen RAG-Index mit Ollama-Embeddings aufbauen/aktualisieren."""

    APP_ROOT.mkdir(parents=True, exist_ok=True)
    (APP_ROOT / "state").mkdir(parents=True, exist_ok=True)

    selected_sources = parse_csv(sources) or parse_csv(RAG_DEFAULT_SOURCES)
    state: OCFixState = {
        "user_problem": "rag-index",
        "thread_id": "rag-index-" + dt.datetime.now().strftime("%Y%m%d%H%M%S"),
        "openclaw_profiles": parse_csv(profiles) or default_openclaw_profiles(),
        "openclaw_state_dirs": parse_csv(state_dirs),
        "enable_web": False,
        "enable_rag": True,
        "rag_auto_index": False,
        "rag_auto_index_sources": [],
        "facts": {},
        "observations": [],
        "ran_probes": [],
    }

    console.print(
        f"[bold]RAG index[/bold] model={EMBEDDING_MODEL} db={RAG_DB_PATH} backend={normalize_rag_vector_backend()}"
    )
    console.print(f"Sources: {', '.join(selected_sources)}")
    result = rag_index_sources(selected_sources, state=state, reset=reset, limit=limit)
    console.print_json(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("rag-search")
def rag_search_command(
    query: str = typer.Argument(..., help="Suchfrage für den lokalen RAG-Index."),
    top_k: int = typer.Option(RAG_TOP_K, "--top-k", help="Anzahl Treffer."),
    mode: str = typer.Option(RAG_SEARCH_MODE, "--mode", help="Suchmodus: hybrid, semantic oder keyword."),
    backend: str = typer.Option(RAG_VECTOR_BACKEND, "--backend", help="Vector-Backend: sqlite oder faiss."),
):
    """Hybrid im lokalen RAG-Index suchen: Embedding + Keyword/Fehlermeldungen."""

    result = rag_search(query, top_k=top_k, mode=mode, vector_backend=backend)
    console.print_json(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("rag-rebuild-faiss")
def rag_rebuild_faiss_command():
    """FAISS-Index aus der bestehenden SQLite-RAG-Datenbank neu bauen."""

    result = rag_rebuild_faiss_from_sqlite()
    console.print_json(json.dumps(result, ensure_ascii=False, indent=2, default=str))


@app.command("rag-stats")
def rag_stats_command():
    """Status des lokalen RAG-Index anzeigen."""

    console.print_json(json.dumps(rag_stats(), ensure_ascii=False, indent=2, default=str))


@app.command("verify-report")
def verify_report(
    report_path: Optional[Path] = typer.Argument(
        None,
        help="Pfad zu einem ocfix Markdown-Report oder .report.json. Wenn leer, wird der neueste Markdown-Report verwendet.",
    ),
):
    """Einen fertigen Diagnose-Report kritisch prüfen."""

    VERIFY_DIR.mkdir(parents=True, exist_ok=True)

    requested_path = report_path or latest_report_path()
    json_context = load_report_json_for(requested_path)
    path = markdown_report_path_for(requested_path)
    report = read_report_file(path) if path.is_file() else ""

    system = """
Du bist ein strenger SRE-Reviewer für Diagnoseberichte.
Du prüfst, ob ein Report durch Evidenz gedeckt ist.
Du führst keine Fixes aus.
Du erfindest keine neuen Fakten.
Bewerte ausschließlich anhand des Reporttexts, seiner OCFix Debug Summary und des strukturierten JSON-Reports.
Antworte als praktischer Markdown-Review auf Deutsch.
"""

    user = f"""
Prüfe diesen OCFix-Report kritisch:

Strukturierter JSON-Report-Kontext:
{json.dumps(json_context, ensure_ascii=False, indent=2, default=str)[:50000]}

Markdown-Report:
{report[:70000]}

Erstelle Markdown mit diesen Abschnitten:

# Report Verification

## Urteil
Eine der Optionen:
- Akzeptieren
- Akzeptieren mit Warnungen
- Nicht akzeptieren

## Score
Zahl von 0.0 bis 1.0

## Kritische Probleme
Liste. Falls keine: "Keine."

## Warnungen
Liste. Falls keine: "Keine."

## Widersprüche
Prüfe besonders:
- Stimmen "Tatsächlich ausgeführte Probes" und Reporttext überein?
- Behauptet der Report ausgeführte Checks, die nicht in der Debug Summary stehen?
- Verschweigt der Report wichtige ausgeführte Probes?
- Stimmen DiagnosisResult, Evidence IDs und Fix-Plan im JSON mit dem Markdown überein?

## Fehlende Evidenz
Welche read-only Checks fehlen noch, bevor der Fix-Plan belastbar ist?

## Fix-Risiko-Bewertung
Bewerte, ob der Fix-Plan zu riskant, passend oder zu früh ist.

## Regelkandidat-Bewertung
Bewerte:
- Ist die vorgeschlagene Regel sinnvoll?
- Ist sie zu spezifisch?
- Ist sie zu allgemein?
- Welche Trigger und Probes sollte sie enthalten?

## Empfohlener nächster Schritt
Eine klare Handlungsempfehlung.
"""

    llm = make_llm()

    trace_event(
        None,
        "llm_request",
        {
            "label": "verify_report",
            "system": system,
            "user": user,
            "report_path": str(path),
            "report_json_path": json_context.get("path"),
            "report_json_available": json_context.get("available"),
        },
    )

    review = response_text(
        llm.invoke(
            [
                SystemMessage(content=system),
                HumanMessage(content=user),
            ]
        )
    )

    trace_event(
        None,
        "llm_response",
        {
            "label": "verify_report",
            "raw_response": review,
            "report_path": str(path),
            "report_json_path": json_context.get("path"),
            "report_json_available": json_context.get("available"),
        },
    )

    review = redact(review)

    out = VERIFY_DIR / f"{path.stem}.verification.md"
    out.write_text(review, encoding="utf-8")

    console.print(f"[green]Verification gespeichert:[/green] {out}\n")
    console.print(Markdown(review))


@app.command("propose-rule")
def propose_rule(
    report_path: Optional[Path] = typer.Argument(
        None,
        help="Pfad zu einem ocfix Report. Wenn leer, wird der neueste Report verwendet.",
    ),
):
    """Aus einem Report eine nicht aktive YAML-Regelkandidatin erzeugen."""

    RULE_CANDIDATES_DIR.mkdir(parents=True, exist_ok=True)

    requested_path = report_path or latest_report_path()
    json_context = load_report_json_for(requested_path)
    path = markdown_report_path_for(requested_path)
    report = read_report_file(path) if path.is_file() else ""

    system = """
Du erzeugst aus einem Diagnosebericht eine konservative YAML-Regelkandidatin.
Die Regel darf NICHT automatisch Fixes ausführen.
Sie darf nur Diagnose-Probes priorisieren und einen manuellen Fix-Hinweis geben.
Antworte ausschließlich als valides YAML, ohne Markdown-Codeblock.
"""

    user = f"""
Erzeuge aus diesem OCFix-Report eine konservative .candidate.yaml Diagnose-Regel:

Strukturierter JSON-Report-Kontext:
{json.dumps(json_context, ensure_ascii=False, indent=2, default=str)[:50000]}

Markdown-Report:
{report[:70000]}

Schema:

id: kurze-stabile-id
title: kurzer Titel
category: technische Kategorie
priority: high|medium|low

triggers:
  any:
    - "mindestens ein eindeutiger Fehlertext"
  all:
    - "optional"
  context:
    - "openclaw"

probes:
  - eine_probe_aus_dem_ocfix_probe_katalog

recommended_fix:
  type: manual-review
  summary: kurzer manueller Fix-Hinweis, noch nicht ausführen

risk: low|medium|high

false_positive_risks:
  - "Konkretes Risiko, wann diese Regel faelschlich matchen koennte"

tests:
  positive:
    - name: kurzer-name
      text: "Minimaler synthetischer Text, der matchen MUSS"
  negative:
    - name: kurzer-name
      text: "Minimaler synthetischer Text, der NICHT matchen darf"

notes:
  - "Warum diese Regel sinnvoll ist"
  - "Welche Evidenz im Report die Regel stuetzt"

Erlaubte probes:
{json.dumps(probe_names(PROBES), ensure_ascii=False)}

Regeln:
- Keine aktiven Fixes.
- Kein npm install als automatische Aktion.
- Trigger nicht zu breit wählen.
- Wenn ein Paketname wie matrix-js-sdk vorkommt, spezifisch auf diesen Fall matchen.
- Tests muessen mit dem angegebenen Trigger-Schema funktionieren.
- false_positive_risks muss mindestens ein konkretes Risiko enthalten.
- YAML muss von yaml.safe_load lesbar sein.
"""

    llm = make_llm()

    trace_event(
        None,
        "llm_request",
        {
            "label": "propose_rule",
            "system": system,
            "user": user,
            "report_path": str(path),
            "report_json_path": json_context.get("path"),
            "report_json_available": json_context.get("available"),
        },
    )

    raw = response_text(
        llm.invoke(
            [
                SystemMessage(content=system),
                HumanMessage(content=user),
            ]
        )
    )

    trace_event(
        None,
        "llm_response",
        {
            "label": "propose_rule",
            "raw_response": raw,
            "report_path": str(path),
            "report_json_path": json_context.get("path"),
            "report_json_available": json_context.get("available"),
        },
    )

    text = raw.strip()

    # Falls das Modell trotzdem einen Codeblock macht.
    fenced = re.search(r"```(?:yaml|yml)?\s*(.*?)\s*```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()

    try:
        data = yaml.safe_load(text)
    except Exception as e:
        raise typer.BadParameter(f"YAML konnte nicht geparst werden: {e}")

    if not isinstance(data, dict):
        raise typer.BadParameter("YAML ist kein Mapping/Object.")

    rule_id = str(data.get("id") or path.stem)
    rule_id = slugify(rule_id)
    data["id"] = rule_id

    candidate_errors = validate_rule_candidate(data)
    if candidate_errors:
        raise typer.BadParameter("Regelkandidat ist unvollstaendig: " + "; ".join(candidate_errors))

    out = RULE_CANDIDATES_DIR / f"{rule_id}.candidate.yaml"
    out.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")

    console.print(f"[green]Regelkandidat gespeichert:[/green] {out}\n")
    console.print(out.read_text(encoding="utf-8"))


@app.command("promote-rule")
def promote_rule(
    reference: Optional[str] = typer.Argument(
        None,
        help="Pfad, ID-Fragment oder leer fuer neuesten .candidate.yaml Regelkandidaten.",
    ),
    confirm: bool = typer.Option(False, "--confirm", help="Kandidat wirklich nach rules/ kopieren."),
    force: bool = typer.Option(False, "--force", help="Bestehende aktive Regel mit gleicher ID ueberschreiben."),
    json_output: bool = typer.Option(False, "--json", help="Maschinenlesbares Ergebnis ausgeben."),
):
    """Inaktiven Rule-Candidate validieren und kontrolliert als aktive Regel promoten."""

    candidate_path = resolve_rule_candidate_reference(reference)
    promotion = build_rule_promotion(candidate_path, force=force)
    candidate = load_rule_candidate(candidate_path)

    promoted = False
    if confirm and promotion["ok"]:
        RULES_DIR.mkdir(parents=True, exist_ok=True)
        output_path = Path(str(promotion["output_path"]))
        output_path.write_text(yaml.safe_dump(candidate, sort_keys=False, allow_unicode=True), encoding="utf-8")
        active_validation = validate_rules(load_rules())
        promotion = {
            **promotion,
            "promoted": True,
            "active_validation_ok": active_validation["ok"],
            "active_validation": active_validation,
        }
        promoted = True
    else:
        promotion = {**promotion, "promoted": False, "dry_run": not confirm}

    if json_output:
        console.print_json(json.dumps(promotion, ensure_ascii=False, indent=2, default=str))
    else:
        console.print_json(json.dumps(promotion, ensure_ascii=False, indent=2, default=str))

    if not promotion.get("ok"):
        raise typer.Exit(code=1)
    if confirm and not promoted:
        raise typer.Exit(code=1)
