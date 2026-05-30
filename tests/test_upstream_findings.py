from graph import collect_web_context_node
from upstream_findings import findings_from_rag_context, findings_from_upstream_observation


def test_docs_pages_extract_config_key_findings():
    obs = {
        "name": "openclaw_docs_pages",
        "pages": [
            {
                "source": "https://docs.openclaw.ai/config/media",
                "title": "Media config",
                "content_excerpt": "Configure tools.media.image.timeoutSeconds and agents.defaults.imageModel for vision.",
                "relevant_excerpts": [],
            }
        ],
    }

    findings = findings_from_upstream_observation(obs)

    assert [finding["claim_type"] for finding in findings].count("config_key") >= 2
    assert any("tools.media.image.timeoutSeconds" in finding["claim"] for finding in findings)
    assert any(finding["recommended_next_probe_names"] == ["openclaw_media_image_config"] for finding in findings)


def test_changelog_extracts_version_signal_and_config_key():
    obs = {
        "name": "openclaw_changelog_slice",
        "source": "https://raw.githubusercontent.com/openclaw/openclaw/main/CHANGELOG.md",
        "relevant_lines": [
            {
                "matched_terms": ["media-understanding"],
                "context": "12: - Fix media-understanding timeout handling and add tools.media.image.timeoutSeconds support.",
            }
        ],
    }

    findings = findings_from_upstream_observation(obs)

    assert any(finding["claim_type"] == "version_signal" for finding in findings)
    assert any(finding["claim_type"] == "config_key" for finding in findings)


def test_github_issue_and_pr_findings_are_classified():
    issue_obs = {
        "name": "openclaw_github_issues",
        "searches": [
            {
                "items": [
                    {
                        "number": 123,
                        "title": "Media image timeout",
                        "state": "open",
                        "html_url": "https://github.com/openclaw/openclaw/issues/123",
                        "body_excerpt": "Current workaround: configure tools.media.image.",
                    }
                ]
            }
        ],
    }
    pr_obs = {
        "name": "openclaw_github_pr_details",
        "prs": [
            {
                "details": {
                    "title": "fix media timeout",
                    "merged": True,
                    "html_url": "https://github.com/openclaw/openclaw/pull/124",
                },
                "files": [
                    {
                        "filename": "docs/config.md",
                        "patch_excerpt": "+ tools.media.image.timeoutSeconds",
                    }
                ],
            }
        ],
    }

    issue_findings = findings_from_upstream_observation(issue_obs)
    pr_findings = findings_from_upstream_observation(pr_obs)

    assert any(finding["claim_type"] == "known_issue" for finding in issue_findings)
    assert any(finding["claim_type"] == "workaround" for finding in issue_findings)
    assert any(finding["claim_type"] == "fixed_upstream" for finding in pr_findings)
    assert any(finding["claim_type"] == "config_key" for finding in pr_findings)


def test_findings_from_rag_context_are_marked_as_historical_rag():
    obs = {
        "name": "rag_context",
        "search": {
            "results": [
                {
                    "title": "old report",
                    "text_excerpt": "Historical report says configure tools.media.image.timeoutSeconds as workaround.",
                }
            ]
        },
    }

    findings = findings_from_rag_context(obs)

    assert findings[0]["source_type"] == "rag"
    assert findings[0]["source_name"] == "rag_context"
    assert findings[0]["claim_type"] == "config_key"
    assert findings[0]["recommended_next_probe_names"] == ["openclaw_media_image_config"]
    assert any(finding["claim_type"] == "workaround" for finding in findings)


def test_collect_web_context_adds_findings(monkeypatch):
    observations_by_name = {
        "openclaw_github_releases": {"name": "openclaw_github_releases", "enabled": True, "releases": []},
        "openclaw_registry_versions": {
            "name": "openclaw_registry_versions",
            "installed_versions": ["2026.5.7"],
            "dist_tags": {"latest": "2026.5.8"},
        },
        "openclaw_changelog_slice": {"name": "openclaw_changelog_slice", "relevant_lines": []},
        "openclaw_github_issues": {"name": "openclaw_github_issues", "searches": []},
        "openclaw_github_issue_comments": {"name": "openclaw_github_issue_comments", "comments_by_issue": []},
        "openclaw_github_prs": {"name": "openclaw_github_prs", "searches": []},
        "openclaw_github_pr_details": {"name": "openclaw_github_pr_details", "prs": []},
        "openclaw_docs_search": {"name": "openclaw_docs_search", "searches": []},
        "openclaw_docs_pages": {
            "name": "openclaw_docs_pages",
            "pages": [
                {
                    "source": "https://docs.openclaw.ai/config/media",
                    "content_excerpt": "Set tools.media.image.timeoutSeconds for slow image models.",
                }
            ],
        },
        "openclaw_upstream_relevance": {"name": "openclaw_upstream_relevance", "evaluation": {}},
    }

    def fake_run_registered_probe(name, state):
        return observations_by_name[name]

    monkeypatch.setattr("graph.run_registered_probe", fake_run_registered_probe)

    state = {
        "enable_web": True,
        "facts": {},
        "observations": [],
        "ran_probes": [],
    }

    result = collect_web_context_node(state)

    findings = result["facts"]["findings"]
    assert any(finding["source_name"] == "openclaw_registry_versions" for finding in findings)
    assert any("tools.media.image.timeoutSeconds" in finding["claim"] for finding in findings)
