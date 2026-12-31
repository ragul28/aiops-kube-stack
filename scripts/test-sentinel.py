#!/usr/bin/env python3
"""Run synthetic SentinelOps investigations and write the evidence as JSON."""

import argparse
import base64
import os
from pathlib import Path
import json
import math
import statistics
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


SCENARIOS = ("batch", "api", "latency", "infra", "cost")
POLL_TIMEOUT = 300
REQUEST_TIMEOUT = 10
REQUIRED_STEPS = (
    "S3 Vectors retrieval",
    "Nemotron tool decision",
    "WebAssembly analysis",
    "Nemotron report",
    "S3 evidence archive",
)


class SmokeFailure(Exception):
    """The deployed service did not satisfy a smoke check."""


def require(condition, message):
    if not condition:
        raise SmokeFailure(message)


def has_text(value):
    return isinstance(value, str) and bool(value.strip())


def request(base_url, path, payload=None, timeout=REQUEST_TIMEOUT):
    method = "GET" if payload is None else "POST"
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {} if payload is None else {"Content-Type": "application/json"}
    if urlsplit(base_url).hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise SmokeFailure("Use a local review tunnel for authenticated checks")
    credential = Path(os.getenv("STATE_DIR", Path.home()/".local/state/sentinelops")) / "reviewer-password"
    headers["Authorization"] = "Basic " + base64.b64encode(b"reviewer:" + credential.read_bytes()).decode()
    http_request = Request(base_url + path, data=body, headers={}, method=method)
    for key, value in headers.items():
        http_request.add_unredirected_header(key, value)
    try:
        with urlopen(http_request, timeout=timeout) as response:
            return response.headers.get_content_type(), response.read()
    except HTTPError as error:
        with error:
            detail = error.read(1024).decode("utf-8", errors="replace")
        raise SmokeFailure(f"{method} {path} returned HTTP {error.code} {detail}") from error
    except (URLError, OSError) as error:
        raise SmokeFailure(f"{method} {path} failed ({error})") from error


def request_json(base_url, path, payload=None, timeout=REQUEST_TIMEOUT):
    content_type, body = request(base_url, path, payload, timeout)
    require(content_type == "application/json", f"Expected JSON from {path}, received {content_type}")
    try:
        return json.loads(body)
    except ValueError as error:
        raise SmokeFailure(f"{path} returned invalid JSON") from error


def investigate(base_url, scenario_id):
    investigation = request_json(base_url, "/api/investigations", {"scenario": scenario_id})
    report_id = investigation["id"]
    require(has_text(report_id), "The investigation API did not return a report ID")
    path = f"/api/investigations/{quote(report_id, safe='')}"
    deadline = time.monotonic() + POLL_TIMEOUT
    while (remaining := deadline - time.monotonic()) > 0:
        report = request_json(base_url, path, timeout=min(REQUEST_TIMEOUT, remaining))
        require(report["id"] == report_id, f"The investigation API returned a different report for {report_id}")
        if report["status"] in ("complete", "failed"):
            return report
        require(report["status"] == "running", f"Report {report_id} has an unknown status")
        time.sleep(max(0, min(2, deadline - time.monotonic())))
    raise SmokeFailure(f"Report {report_id} did not finish within {POLL_TIMEOUT} seconds")


def verify_report(report, scenario, model):
    require(report["status"] == "complete", report.get("error") or "Investigation failed")
    require(report["scenario"] == scenario["id"], "Report refers to a different scenario")
    require(report["model"] == model, "Report model differs from the model announced by the status API")

    series = scenario["series"]
    analysis = report["analysis"]
    expected = {
        "peak": max(series),
        "mean": statistics.mean(series),
        "breaches": sum(reading > scenario["threshold"] for reading in series),
    }
    for field, value in expected.items():
        actual = analysis[field]
        require(type(actual) in (int, float), f"Analysis {field} is missing a number")
        matches = actual == value if field == "breaches" else math.isclose(actual, value, rel_tol=0, abs_tol=0.005001)
        require(matches, f"Analysis {field} expected {value}, received {actual}")

    citations = report["citations"]
    require(isinstance(citations, list) and citations, "Report has no runbook citations")
    for citation in citations:
        require(all(has_text(citation[key]) for key in ("id", "title", "text")), "Incomplete runbook citation")
        require(
            type(citation["score"]) in (int, float) and math.isfinite(citation["score"]),
            "Runbook citation lacks a finite score",
        )
    expected_runbook = scenario["id"]
    ranked = [citation["id"] for citation in citations[:3]]
    require(expected_runbook in ranked, f"Expected runbook {expected_runbook} in the top three, received {ranked}")

    evidence = report["evidence"]
    require(isinstance(evidence, list) and evidence, "Report has no synthetic evidence")
    for item in evidence:
        require(all(has_text(item[key]) for key in ("id", "source", "text")), "Incomplete synthetic evidence")
    require(has_text(report["conclusion"]), "The model conclusion is empty")
    actions = report["actions"]
    require(isinstance(actions, list) and actions and all(map(has_text, actions)), "The model suggested no actions")
    steps = {step["label"]: step["detail"] for step in report["steps"]}
    for step in REQUIRED_STEPS:
        require(has_text(steps.get(step)), f"Report is missing the {step} step")
    require("grounded" in steps["Nemotron report"], "Report does not record model grounding")
    require(
        f'reports/{report["id"]}.json' in steps["S3 evidence archive"],
        "Report does not record its S3 archive key",
    )


def verify(base_url, evidence, selected):
    content_type, html = request(base_url, "/")
    require(content_type == "text/html" and b"sentinelops" in html.lower(), "SentinelOps dashboard is missing")
    evidence["dashboard"] = base_url + "/"
    status = evidence["status"] = request_json(base_url, "/api/status")
    require(status["ready"] is True, "The SentinelOps model is not ready")
    require(has_text(status["model"]) and "nemotron" in status["model"].lower(), "The active model is not Nemotron")
    scenarios = request_json(base_url, "/api/scenarios")
    by_id = {scenario["id"]: scenario for scenario in scenarios}
    require(len(scenarios) == len(SCENARIOS) and set(by_id) == set(SCENARIOS), "Expected all five synthetic scenarios")
    evidence["scenarios"] = scenarios

    for scenario_id in selected:
        try:
            report = investigate(base_url, scenario_id)
            evidence["reports"].append(report)
            verify_report(report, by_id[scenario_id], status["model"])
        except (SmokeFailure, KeyError, TypeError, ValueError) as error:
            evidence["errors"].append(f"{scenario_id} investigation failed ({error})")

    if evidence["reports"]:
        history = request_json(base_url, "/api/investigations")
        by_report_id = {report["id"]: report for report in history}
        for report in evidence["reports"]:
            if by_report_id.get(report["id"]) != report:
                evidence["errors"].append(f'Report {report["id"]} does not match the persisted history')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080", help="dashboard base URL")
    parser.add_argument("--scenario", choices=SCENARIOS, help="run a single synthetic scenario")
    args = parser.parse_args()
    base_url = args.url.rstrip("/")
    parsed_url = urlsplit(base_url)
    if parsed_url.scheme not in ("http", "https") or not parsed_url.hostname or parsed_url.query or parsed_url.fragment:
        parser.error("--url must be an HTTP or HTTPS base URL")

    evidence = {"reports": [], "errors": []}
    selected = (args.scenario,) if args.scenario else SCENARIOS
    try:
        verify(base_url, evidence, selected)
    except (SmokeFailure, KeyError, TypeError, ValueError) as error:
        evidence["errors"].append(str(error))
    print(json.dumps(evidence, indent=2))
    return 1 if evidence["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
