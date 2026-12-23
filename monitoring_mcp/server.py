"""MCP tools for AWX job templates and VMAgent target checks."""

import os
import re
from concurrent.futures import ThreadPoolExecutor

from mcp.server.fastmcp import FastMCP

from .api import awx_page, positive_id, request_json


mcp = FastMCP(
    "Monitoring AWX",
    instructions="Use AWX and VMAgent target status for infrastructure diagnosis. Launch a job when the user requests a deployment or diagnostic task, using an approved template and the specified target. Check the returned job ID and status. After deploying an exporter, search for its host and exporter in the target list and report availability only for a matching target with health up. Report missing targets and any monitoring sources that could not be checked.",
    host=os.environ.get("MCP_HOST", "127.0.0.1"),
    port=8000,
    stateless_http=True,
    json_response=True,
)


@mcp.tool()
def awx_list_inventories(search: str = "", page: int = 1) -> dict:
    """List AWX inventories with their identifiers, optionally searching by name."""
    return awx_page("/api/v2/inventories/", ("id", "name", "total_hosts"), page, search=search)


@mcp.tool()
def awx_list_hosts(inventory_id: int, search: str = "", page: int = 1) -> dict:
    """List hosts in one AWX inventory."""
    return awx_page(
        f"/api/v2/inventories/{positive_id(inventory_id)}/hosts/",
        ("id", "name", "enabled"), page, search=search,
    )


@mcp.tool()
def awx_list_job_templates(search: str = "", page: int = 1) -> dict:
    """Find existing AWX deployment or diagnostics job templates."""
    return awx_page(
        "/api/v2/job_templates/", ("id", "name", "job_type", "ask_limit_on_launch"),
        page, search=search,
    )


@mcp.tool()
def awx_list_jobs(template_id: int = 0, page: int = 1) -> dict:
    """List recent AWX jobs, optionally for one job template."""
    path = f"/api/v2/job_templates/{positive_id(template_id)}/jobs/" if template_id else "/api/v2/jobs/"
    return awx_page(path, ("id", "name", "status", "created", "finished"), page, order_by="-id")


@mcp.tool()
def awx_job_status(job_id: int) -> dict:
    """Get current status and timing of an AWX job by ID."""
    job = request_json("AWX", f"/api/v2/jobs/{positive_id(job_id)}/")
    fields = ("id", "name", "status", "failed", "started", "finished", "elapsed", "job_template")
    return {key: job.get(key) for key in fields}


@mcp.tool()
def awx_job_events(job_id: int, page: int = 1, failures_only: bool = True) -> dict:
    """Read a bounded page of AWX job events for server diagnostics."""
    filters = {"failed": "true"} if failures_only else {}
    data = awx_page(
        f"/api/v2/jobs/{positive_id(job_id)}/job_events/",
        ("id", "event", "host_name", "failed", "stdout"), page, **filters,
    )
    for event in data["results"]:
        if isinstance(event["stdout"], str) and len(event["stdout"]) > 600:
            event["stdout"] = event["stdout"][:600] + " [truncated]"
    return data


@mcp.tool()
def prometheus_targets(job: str = "", unhealthy_only: bool = False, search: str = "") -> dict:
    """Check VMAgent exporter targets by job, unhealthy status, or a search in the instance and scrape URL."""
    agent_urls = list(dict.fromkeys(
        url.strip().rstrip("/") for url in os.environ.get("VMAGENT_URLS", "").split(",") if url.strip()
    ))
    if not agent_urls:
        raise ValueError("Set VMAGENT_URLS to the VMAgent server URLs")
    targets = []
    errors = []
    search = search.strip().casefold()
    with ThreadPoolExecutor(max_workers=min(len(agent_urls), 4)) as executor:
        requests = [
            (url, executor.submit(
                request_json, "VMAGENT", "/api/v1/targets",
                base_url=url, params={"state": "active"},
            )) for url in agent_urls
        ]
        for url, request in requests:
            try:
                active_targets = request.result()["data"]["activeTargets"]
                if not isinstance(active_targets, list):
                    raise ValueError("Invalid activeTargets response")
            except (RuntimeError, ValueError, KeyError, TypeError) as exc:
                errors.append({"source": url, "error": str(exc)})
                continue
            for target in active_targets:
                labels = target.get("labels", {})
                if (job and labels.get("job") != job) or (unhealthy_only and target.get("health") == "up"):
                    continue
                if search and not any(search in str(value).casefold() for value in (
                    labels.get("instance", ""), labels.get("job", ""), target.get("scrapeUrl", ""),
                )):
                    continue
                item = {
                    "job": labels.get("job"),
                    "instance": labels.get("instance"),
                    "health": target.get("health"),
                    "last_error": target.get("lastError", ""),
                    "source": url,
                }
                if target.get("scrapeUrl"):
                    item["scrape_url"] = target["scrapeUrl"]
                targets.append(item)
    if len(errors) == len(agent_urls):
        raise RuntimeError("All VMAgent requests failed: " + ", ".join(
            f"{error['source']}: {error['error']}" for error in errors
        ))
    targets.sort(key=lambda target: target.get("health") == "up")
    return {
        "total": len(targets),
        "targets": targets[:30],
        "truncated": len(targets) > 30,
        "sources": agent_urls,
        "errors": errors,
    }


def awx_launch_job_template(template_id: int, limit: str) -> dict:
    """Launch an approved existing AWX template on a named inventory host or group."""
    allowed = {
        int(item.strip()) for item in os.environ.get("AWX_ALLOWED_TEMPLATE_IDS", "").split(",")
        if item.strip()
    }
    if positive_id(template_id) not in allowed:
        raise ValueError("Job template is not in AWX_ALLOWED_TEMPLATE_IDS")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", limit) or limit.lower() == "all":
        raise ValueError("Specify a single explicit inventory host or group, without wildcards")

    path = f"/api/v2/job_templates/{template_id}/"
    template = request_json("AWX", path)
    if not template.get("ask_limit_on_launch"):
        raise ValueError("AWX template must have Prompt on launch enabled for Limit")

    job = request_json("AWX", f"{path}launch/", method="POST", payload={"limit": limit})
    return {
        "job_id": job.get("job") or job.get("id"),
        "status": job.get("status"),
        "ignored_fields": job.get("ignored_fields", {}),
    }


if os.environ.get("AWX_LAUNCH_ENABLED", "false").lower() == "true":
    mcp.tool()(awx_launch_job_template)


if __name__ == "__main__":
    mcp.run(transport=os.environ.get("MCP_TRANSPORT", "stdio"))
