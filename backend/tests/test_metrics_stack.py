"""The Grafana dashboard file and the compose services around it (D54): every metric
the dashboard asks for must exist, and nothing may be published beyond this machine."""

import json
import re
from typing import Any

import yaml
from mcp_server.access import PROJECT_ROOT
from test_metrics import a_proposal, add_calls, scrape, seed_incident

METRICS = PROJECT_ROOT / "infra" / "metrics"
DASHBOARD = METRICS / "grafana" / "dashboards" / "pipelinemedic-ops.json"
COMPOSE = PROJECT_ROOT / "docker-compose.yml"
SUFFIXES = ("_bucket", "_sum", "_count", "_total")


def dashboard() -> dict[str, Any]:
    return json.loads(DASHBOARD.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def used_names(board: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for panel in board["panels"]:
        for target in panel["targets"]:
            names |= set(re.findall(r"pipelinemedic_[a-z_]+", target["expr"]))
    return names


def base(name: str) -> str:
    for suffix in SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def test_every_metric_the_dashboard_uses_is_really_exported(database_url: str) -> None:
    # One resolved incident and a call of each kind, so that every family has data
    seed_incident(
        database_url, "resolved", proposal_after=1, decision_after=2, resolved_after=3
    )
    incident = seed_incident(database_url, "proposed", proposal_after=1)
    add_calls(database_url, incident, a_proposal(database_url, incident))
    exported = {
        line.split()[2]
        for line in scrape(database_url).splitlines()
        if line.startswith("# TYPE")
    }
    # A counter is announced without its _total suffix
    missing = {
        n
        for n in used_names(dashboard())
        if base(n) not in exported and n not in exported
    }
    assert missing == set()
    assert len(used_names(dashboard())) >= 10


def test_the_dashboard_file_is_well_formed() -> None:
    board = dashboard()
    ids = [p["id"] for p in board["panels"]]
    assert len(ids) == len(set(ids)) and board["uid"] == "pipelinemedic-ops"
    provisioned = yaml.safe_load(
        (METRICS / "grafana/provisioning/datasources/prometheus.yml").read_text()
    )["datasources"][0]
    for panel in board["panels"]:
        assert panel["datasource"]["uid"] == provisioned["uid"]
        assert panel["targets"] and panel["title"]
        # Not draggable into a different shape by someone who opens it
    assert board["editable"] is False


def test_the_dashboard_covers_every_number_the_ops_page_shows() -> None:
    text = " ".join(t["expr"] for p in dashboard()["panels"] for t in p["targets"])
    for needed in (
        "pipelinemedic_incidents",
        "pipelinemedic_mttr_seconds",
        "pipelinemedic_approval_wait_seconds",
        "pipelinemedic_approval_to_resolved_seconds",
        "pipelinemedic_fix_rate",
        "pipelinemedic_escalation_rate",
        "pipelinemedic_model_calls_today",
        "pipelinemedic_model_calls_daily_cap",
        "pipelinemedic_model_tokens_total",
        "pipelinemedic_model_cost_usd_total",
    ):
        assert needed in text, needed


def services() -> dict[str, Any]:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]  # type: ignore[no-any-return]


def test_every_published_port_is_on_this_machine_only() -> None:
    for name, service in services().items():
        for port in service.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name}: {port}"


def test_prometheus_is_not_published_and_the_stack_is_opt_in() -> None:
    found = services()
    assert "ports" not in found["prometheus"]
    for name in ("prometheus", "grafana", "phoenix"):
        assert found[name]["profiles"], name  # so tests and CI never start them
    assert "profiles" not in found["db"]


def test_images_are_pinned_by_digest() -> None:
    for name, service in services().items():
        assert re.search(r"@sha256:[0-9a-f]{64}$", service["image"]), name


def test_grafana_calls_nothing_outside() -> None:
    env = services()["grafana"]["environment"]
    for key in (
        "GF_ANALYTICS_REPORTING_ENABLED",
        "GF_ANALYTICS_CHECK_FOR_UPDATES",
        "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES",
        "GF_NEWS_NEWS_FEED_ENABLED",
        "GF_PLUGINS_PREINSTALL_DISABLED",
    ):
        assert str(env[key]).lower() in ("false", "true"), key
    off = {k for k in env if "ENABLED" in k and str(env[k]).lower() == "false"}
    assert (
        "GF_ANALYTICS_REPORTING_ENABLED" in off and "GF_NEWS_NEWS_FEED_ENABLED" in off
    )
    assert str(env["GF_PLUGINS_PREINSTALL_DISABLED"]).lower() == "true"


def test_prometheus_scrapes_only_the_local_api() -> None:
    config = yaml.safe_load((METRICS / "prometheus.yml").read_text())
    targets = [
        t
        for job in config["scrape_configs"]
        for c in job["static_configs"]
        for t in c["targets"]
    ]
    assert targets == ["host.docker.internal:8000"]
    assert "remote_write" not in config


def test_dashboard_queries_never_show_a_series_twice() -> None:
    # A duplicate scrape target must not draw a metric twice: every plain gauge or
    # counter is wrapped in an aggregate, and the cost panel shows 0 when free
    board = dashboard()
    exprs = {t["expr"] for p in board["panels"] for t in p["targets"]}
    for expr in exprs:
        assert re.match(r"\s*(sum|max|histogram_quantile)", expr), expr
    assert "sum(pipelinemedic_model_cost_usd_total) or vector(0)" in exprs
