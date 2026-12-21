"""MCP tools for AWX job templates and Prometheus diagnostics."""

import os
import re

from mcp.server.fastmcp import FastMCP

from .api import awx_page, positive_id, request_json


mcp = FastMCP(
    "Monitoring AWX",
    instructions="Use AWX and Prometheus tools for infrastructure diagnosis. Launch a job when the user requests a deployment or diagnostic task, using an approved template and the specified target. Check the returned job ID and status before reporting success.",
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
def prometheus_query(query: str) -> dict:
    """Evaluate an instant PromQL query, returning up to 20 series."""
    if not query.strip() or len(query) > 4000:
        raise ValueError("Provide a non-empty PromQL query, at most 4000 characters")
    payload = request_json("PROMETHEUS", "/api/v1/query", params={"query": query, "timeout": "15s"})
    if payload.get("status") != "success":
        raise RuntimeError("Prometheus query failed")
    data = payload["data"]
    result = data["result"]
    if isinstance(result, list) and data["resultType"] in {"vector", "matrix"}:
        truncated = len(result) > 20
        series = result[:20]
        if data["resultType"] == "matrix":
            for item in series:
                values = item.get("values", [])
                truncated |= len(values) > 60
                item["values"] = values[-60:]
        return {"resultType": data["resultType"], "result": series, "truncated": truncated}
    return data


@mcp.tool()
def prometheus_targets(job: str = "", unhealthy_only: bool = False) -> dict:
    """Check exporter targets, optionally filtered by job and unhealthy status."""
    data = request_json("PROMETHEUS", "/api/v1/targets", params={"state": "active"})
    targets = [target for target in data["data"]["activeTargets"]
               if (not job or target.get("labels", {}).get("job") == job)
               and (not unhealthy_only or target.get("health") != "up")]
    targets.sort(key=lambda target: target.get("health") == "up")
    return {
        "total": len(targets),
        "targets": [
            {
                "job": target.get("labels", {}).get("job"),
                "instance": target.get("labels", {}).get("instance"),
                "health": target.get("health"),
                "last_error": target.get("lastError", ""),
            }
            for target in targets[:30]
        ],
        "truncated": len(targets) > 30,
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
