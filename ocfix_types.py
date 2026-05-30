from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, TypedDict, Union

JSONScalar = Union[str, int, float, bool, None]
JSONValue = Union[JSONScalar, List["JSONValue"], Dict[str, "JSONValue"]]

Severity = Literal["low", "medium", "high"]
AffectedComponent = Literal["matrix", "browser", "gateway", "ollama", "npm", "node", "profile", "unknown"]
ProbeRisk = Literal["low", "medium", "high"]
FixPlanRisk = Literal["low", "medium", "high"]
FixPlanStatus = Literal["draft", "approved", "executed", "blocked"]
FixPlanStepStatus = Literal["proposed", "approved", "executed", "blocked", "skipped"]
ActionRisk = Literal["low", "medium", "high"]
ActionStatus = Literal["proposed", "approved", "blocked", "dry_run", "executed", "skipped"]
FindingSourceType = Literal["local", "rule", "rag", "web", "synthesis"]
FindingClaimType = Literal[
    "config_key",
    "known_issue",
    "fixed_upstream",
    "workaround",
    "version_signal",
    "local_mismatch",
    "missing_local_evidence",
    "unknown",
]
FindingLocalValidation = Literal["confirmed", "contradicted", "not_checked", "not_applicable"]


class CommandResult(TypedDict, total=False):
    cmd: List[str]
    cwd: Optional[str]
    returncode: int
    stdout: str
    stderr: str
    error: str


class EvidenceItem(TypedDict, total=False):
    id: str
    source: str
    probe: str
    excerpt: str
    timestamp: str
    confidence_impact: str


class Finding(TypedDict, total=False):
    id: str
    source_type: FindingSourceType
    source_name: str
    claim_type: FindingClaimType
    claim: str
    confidence: float
    evidence_refs: List[str]
    local_validation: FindingLocalValidation
    risk_level: FixPlanRisk
    recommended_next_probe_names: List[str]


class RootCauseCandidate(TypedDict, total=False):
    id: str
    title: str
    summary: str
    confidence: float
    source_finding_ids: List[str]
    evidence_ids: List[str]
    local_validation: FindingLocalValidation
    risk_level: FixPlanRisk


class FixCandidate(TypedDict, total=False):
    id: str
    title: str
    summary: str
    source_finding_ids: List[str]
    evidence_ids: List[str]
    preconditions: List[str]
    risk_level: FixPlanRisk
    requires_approval: bool
    action_type: str
    local_validation: FindingLocalValidation
    verification: List[str]


class SynthesisResult(TypedDict, total=False):
    schema_version: str
    diagnostic_hypotheses: List[Hypothesis]
    root_cause_candidates: List[RootCauseCandidate]
    fix_candidates: List[FixCandidate]
    missing_evidence: List[str]
    confidence: float


class DiagnosisResult(TypedDict, total=False):
    schema_version: str
    summary: str
    root_cause: str
    confidence: float
    evidence_ids: List[str]
    missing_evidence: List[str]
    fix_plan_id: str
    matched_rule_ids: List[str]


class Signature(TypedDict, total=False):
    summary: str
    affected_component: AffectedComponent
    error_terms: List[str]
    search_terms: List[str]
    likely_domains: List[str]
    severity: Severity
    parse_error: str
    raw: str


class Hypothesis(TypedDict, total=False):
    title: str
    confidence: float
    evidence_for: List[str]
    evidence_against: List[str]
    next_probe_names: List[str]


class RuleMatch(TypedDict, total=False):
    id: str
    title: str
    category: str
    priority: str
    risk: str
    probes: List[str]
    recommended_fix: Dict[str, Any]
    path: str


class FixPlanStep(TypedDict, total=False):
    id: str
    title: str
    source: str
    source_rule_id: str
    action_type: str
    summary: str
    package: str
    risk_level: FixPlanRisk
    requires_approval: bool
    status: FixPlanStepStatus
    evidence: List[str]
    commands: List[List[str]]


class FixPlan(TypedDict, total=False):
    schema_version: str
    status: FixPlanStatus
    title: str
    summary: str
    risk_level: FixPlanRisk
    requires_approval: bool
    source_rules: List[str]
    steps: List[FixPlanStep]
    verification: List[FixPlanStep]
    notes: List[str]


class ActionSpec(TypedDict, total=False):
    id: str
    kind: str
    title: str
    summary: str
    risk_level: ActionRisk
    status: ActionStatus
    requires_approval: bool
    approval_reason: str
    source_step_id: str
    evidence: List[str]
    rollback: str
    verification: List[str]


class CommandAction(ActionSpec, total=False):
    argv: List[str]
    cwd: str


class FileEditAction(ActionSpec, total=False):
    path: str
    operation: str


class ServiceAction(ActionSpec, total=False):
    service: str
    operation: str


class PackageAction(ActionSpec, total=False):
    manager: str
    package: str
    operation: str


class ProbeMetadata(TypedDict, total=False):
    name: str
    description: str
    duration_seconds: float
    read_only: bool
    requires_web: bool
    requires_rag: bool
    risk_level: ProbeRisk
    components: List[str]
    produces_claim_types: List[str]
    validates_claim_types: List[str]
    cost: str
    privacy_level: str
    ok: bool


class ProbeObservation(TypedDict, total=False):
    name: str
    ok: bool
    enabled: bool
    skipped: str
    error: str
    probe_error: bool
    exception_type: str
    description: str
    _probe: ProbeMetadata


class OCFixState(TypedDict, total=False):
    user_problem: str
    thread_id: str
    target: str
    max_rounds: int
    round: int
    fixture_dir: str
    openclaw_profiles: List[str]
    openclaw_state_dirs: List[str]
    scan_roots: List[str]
    npm_root: str
    openclaw_package_dir: str
    enable_web: bool
    web_mode: str
    enable_rag: bool
    rag_auto_index: bool
    rag_auto_index_sources: List[str]
    facts: Dict[str, Any]
    signature: Signature
    hypotheses: List[Hypothesis]
    proposed_probes: List[str]
    ran_probes: List[str]
    observations: List[ProbeObservation]
    fix_plan: FixPlan
    evidence_items: List[EvidenceItem]
    diagnosis_result: DiagnosisResult
    need_more: bool
    report_path: str
    report_json_path: str
    fix_plan_path: str
    report: str
