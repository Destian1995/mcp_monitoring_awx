"""Verify the running MCP endpoint without loading a language model."""

import argparse
import json

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backends", action="store_true", help="Also perform read-only AWX and VictoriaMetrics checks")
    args = parser.parse_args()

    with httpx.Client(timeout=40, trust_env=False) as client:
        url = "http://127.0.0.1:8000/mcp"
        headers = {"Accept": "application/json, text/event-stream"}

        def call(method: str, request_id: int, params: dict) -> dict:
            response = client.post(url, headers=headers, json={
                "jsonrpc": "2.0", "id": request_id, "method": method, "params": params,
            })
            response.raise_for_status()
            body = response.json()
            if "error" in body:
                raise RuntimeError(f"MCP {method}: {body['error']}")
            return body["result"]

        init = call("initialize", 1, {
            "protocolVersion": "2025-11-25", "capabilities": {},
            "clientInfo": {"name": "monitoring-healthcheck", "version": "1.0"},
        })
        headers["MCP-Protocol-Version"] = init["protocolVersion"]
        response = client.post(url, headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        response.raise_for_status()

        tools = call("tools/list", 2, {})["tools"]
        print("MCP endpoint is ready. Tools:")
        for tool in tools:
            print(f"  {tool['name']}")
        if args.backends:
            checks = [
                ("awx_list_inventories", {}),
                ("prometheus_targets", {"unhealthy_only": True}),
            ]
            failures = []
            for request_id, (name, arguments) in enumerate(checks, start=3):
                try:
                    result = call("tools/call", request_id, {"name": name, "arguments": arguments})
                    if result.get("isError"):
                        raise RuntimeError(str(result.get("content")))
                    if name == "prometheus_targets":
                        targets = result.get("structuredContent")
                        if targets is None:
                            targets = json.loads(result["content"][0]["text"])
                        if targets.get("errors"):
                            raise RuntimeError(f"Some VMAgents failed: {targets['errors']}")
                except (RuntimeError, httpx.HTTPError, ValueError, KeyError) as exc:
                    failures.append(f"{name}: {exc}")
                else:
                    print(f"{name}: OK")
            if failures:
                raise RuntimeError("Backend checks failed: " + "\n".join(failures))


if __name__ == "__main__":
    main()
