from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Mapping

from ocfix_probes import ProbeSpec


@dataclass(frozen=True)
class TargetProbeSet:
    baseline: tuple[str, ...]
    optional: tuple[str, ...] = ()
    web: tuple[str, ...] = ()
    rag: tuple[str, ...] = ("rag_context",)

    def all_probe_names(self) -> tuple[str, ...]:
        names: list[str] = []
        for group in (self.baseline, self.optional, self.web, self.rag):
            for name in group:
                if name not in names:
                    names.append(name)
        return tuple(names)


@dataclass(frozen=True)
class TargetDocsProvider:
    name: str
    docs_urls: tuple[str, ...] = ()
    github_repos: tuple[str, ...] = ()
    npm_packages: tuple[str, ...] = ()
    web_probe_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class TargetRulePack:
    categories: tuple[str, ...]


@dataclass(frozen=True)
class TargetSpec:
    name: str
    title: str
    probe_set: TargetProbeSet
    docs_provider: TargetDocsProvider
    rule_pack: TargetRulePack


TARGETS: dict[str, TargetSpec] = {
    "openclaw": TargetSpec(
        name="openclaw",
        title="OpenClaw",
        probe_set=TargetProbeSet(
            baseline=(
                "versions",
                "services",
                "recent_sessions",
                "configs",
                "openclaw_media_image_config",
                "npm_package",
                "local_search",
                "processes",
                "node_module_resolution",
                "package_dependency_check",
                "rules",
            ),
            web=(
                "openclaw_github_releases",
                "openclaw_registry_versions",
                "openclaw_github_issues",
                "openclaw_github_issue_comments",
                "openclaw_github_prs",
                "openclaw_github_pr_details",
                "openclaw_docs_search",
                "openclaw_docs_pages",
                "openclaw_changelog_slice",
                "openclaw_upstream_relevance",
            ),
        ),
        docs_provider=TargetDocsProvider(
            name="openclaw",
            docs_urls=("https://docs.openclaw.ai",),
            github_repos=("openclaw/openclaw",),
            npm_packages=("openclaw",),
            web_probe_names=(
                "openclaw_docs_search",
                "openclaw_docs_pages",
                "openclaw_github_issues",
                "openclaw_github_prs",
            ),
        ),
        rule_pack=TargetRulePack(categories=("npm-resolution", "node-runtime", "openclaw-matrix")),
    ),
    "ollama": TargetSpec(
        name="ollama",
        title="Ollama",
        probe_set=TargetProbeSet(
            baseline=("ollama_versions", "ollama_status", "ollama_tags", "ollama_model_check", "rules"),
            optional=("processes",),
        ),
        docs_provider=TargetDocsProvider(
            name="ollama",
            docs_urls=("https://github.com/ollama/ollama/tree/main/docs",),
            github_repos=("ollama/ollama",),
        ),
        rule_pack=TargetRulePack(categories=("ollama-model", "ollama-service")),
    ),
    "nextcloud": TargetSpec(
        name="nextcloud",
        title="Nextcloud",
        probe_set=TargetProbeSet(
            baseline=("nextcloud_occ_status", "nextcloud_config", "nextcloud_logs", "rules"),
        ),
        docs_provider=TargetDocsProvider(
            name="nextcloud",
            docs_urls=("https://docs.nextcloud.com/server/latest/admin_manual/",),
            github_repos=("nextcloud/server",),
        ),
        rule_pack=TargetRulePack(categories=("nextcloud-maintenance",)),
    ),
    "matrix": TargetSpec(
        name="matrix",
        title="Matrix",
        probe_set=TargetProbeSet(
            baseline=("matrix_service_status", "matrix_config", "matrix_logs", "rules"),
        ),
        docs_provider=TargetDocsProvider(
            name="matrix",
            docs_urls=("https://matrix-org.github.io/synapse/latest/", "https://spec.matrix.org/"),
            github_repos=("element-hq/synapse", "matrix-org/dendrite", "matrix-org/matrix-rust-sdk"),
        ),
        rule_pack=TargetRulePack(categories=("matrix-appservice",)),
    ),
    "anytype": TargetSpec(
        name="anytype",
        title="Anytype",
        probe_set=TargetProbeSet(
            baseline=("anytype_processes", "anytype_configs", "anytype_logs", "rules"),
        ),
        docs_provider=TargetDocsProvider(
            name="anytype",
            docs_urls=("https://tech.anytype.io/", "https://doc.anytype.io/any-sync/"),
            github_repos=("anyproto/anytype-heart", "anyproto/any-sync-node"),
        ),
        rule_pack=TargetRulePack(categories=("anytype-runtime",)),
    ),
}


def target_names() -> list[str]:
    return sorted(TARGETS)


def get_target(name: str) -> TargetSpec:
    try:
        return TARGETS[name]
    except KeyError as e:
        allowed = ", ".join(target_names())
        raise ValueError(f"unknown target: {name}. allowed: {allowed}") from e


def probe_catalog_for_target(target_name: str, registry: Mapping[str, ProbeSpec]) -> dict[str, ProbeSpec]:
    target = get_target(target_name)
    return {name: registry[name] for name in target.probe_set.all_probe_names() if name in registry}


def target_summary(target: TargetSpec) -> dict[str, object]:
    return asdict(target)


def all_target_summaries() -> dict[str, dict[str, object]]:
    return {name: target_summary(TARGETS[name]) for name in target_names()}
