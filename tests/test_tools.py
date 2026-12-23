import os
import unittest
from unittest.mock import patch

from monitoring_mcp import server


class LaunchTests(unittest.TestCase):
    @patch.dict(os.environ, {"AWX_ALLOWED_TEMPLATE_IDS": "10"})
    @patch("monitoring_mcp.server.request_json")
    def test_disallowed_template_or_broad_limit_never_launches(self, request):
        for template_id, limit in ((11, "host01"), (10, "all"), (10, "*")):
            with self.assertRaises(ValueError):
                server.awx_launch_job_template(template_id, limit)
        request.assert_not_called()

    @patch.dict(os.environ, {"AWX_ALLOWED_TEMPLATE_IDS": "10"})
    @patch("monitoring_mcp.server.request_json", return_value={"ask_limit_on_launch": False})
    def test_template_must_accept_limit(self, request):
        with self.assertRaises(ValueError):
            server.awx_launch_job_template(10, "host01")
        request.assert_called_once_with("AWX", "/api/v2/job_templates/10/")

    @patch.dict(os.environ, {"AWX_ALLOWED_TEMPLATE_IDS": "10"})
    @patch("monitoring_mcp.server.request_json", side_effect=[
        {"ask_limit_on_launch": True}, {"job": 40, "status": "pending"},
    ])
    def test_approved_job_passes_inventory_limit(self, request):
        self.assertEqual(server.awx_launch_job_template(10, "host01")["job_id"], 40)
        request.assert_called_with("AWX", "/api/v2/job_templates/10/launch/", method="POST", payload={"limit": "host01"})


class DiagnosticsTests(unittest.TestCase):
    @patch("monitoring_mcp.api.request_json", return_value={"count": 1, "next": None, "results": [
        {"id": 7, "name": "Deploy Windows", "inventory": 42, "ask_inventory_on_launch": False,
         "summary_fields": {"inventory": {"id": 42, "name": "Production Windows"},
                            "organization": {"name": "Operations"}}},
    ]})
    def test_inventory_lookup_by_job_template_name_uses_attached_inventory(self, request):
        result = server.awx_job_template_inventory("Deploy Windows")["results"][0]
        self.assertEqual(result["template_id"], 7)
        self.assertEqual(result["inventory_id"], 42)
        self.assertEqual(result["inventory_name"], "Production Windows")
        request.assert_called_once_with("AWX", "/api/v2/job_templates/", params={
            "page": 1, "page_size": 20, "name": "Deploy Windows",
        })

    @patch("monitoring_mcp.api.request_json", return_value={"count": 1, "next": None, "results": [
        {"id": 7, "name": "Deploy Windows", "inventory": 42,
         "summary_fields": {"inventory": {"id": 42, "name": "Production Windows"},
                            "credentials": [{"id": 31, "name": "Example credential"}]}},
    ]})
    def test_template_list_includes_inventory_without_other_summary_fields(self, request):
        result = server.awx_list_job_templates(search="Windows")["results"][0]
        self.assertEqual(result["name"], "Deploy Windows")
        self.assertEqual(result["inventory_name"], "Production Windows")
        self.assertNotIn("summary_fields", result)

    @patch("monitoring_mcp.server.request_json", return_value={"id": 42, "name": "Production Windows"})
    @patch("monitoring_mcp.api.request_json", return_value={"count": 2, "next": None, "results": [
        {"id": 7, "name": "Duplicate name", "inventory": 42},
        {"id": 8, "name": "Duplicate name", "inventory": None, "ask_inventory_on_launch": True},
    ]})
    def test_template_inventory_resolves_missing_summary_and_handles_unconfigured_inventory(self, page, detail):
        results = server.awx_job_template_inventory("Duplicate name")["results"]
        self.assertEqual(results[0]["inventory_name"], "Production Windows")
        self.assertIsNone(results[1]["inventory_id"])
        self.assertIsNone(results[1]["inventory_name"])
        self.assertTrue(results[1]["ask_inventory_on_launch"])
        detail.assert_called_once_with("AWX", "/api/v2/inventories/42/")

    @patch.dict(os.environ, {"VMAGENT_URLS": "https://agent.example"})
    @patch("monitoring_mcp.server.request_json", return_value={"data": {"activeTargets": [
        {"labels": {"job": "node", "instance": "host01"}, "health": "up"},
        {"labels": {"job": "node", "instance": "host02"}, "health": "down", "lastError": "timeout"},
    ]}})
    def test_unhealthy_targets_are_easy_to_find(self, request):
        result = server.prometheus_targets(job="node", unhealthy_only=True)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["targets"][0]["instance"], "host02")

    @patch.dict(os.environ, {"VMAGENT_URLS": "https://agent.example"})
    @patch("monitoring_mcp.server.request_json", return_value={"data": {"activeTargets": [
        {"labels": {"job": "node", "instance": "host01:9100"}, "health": "up"},
        {"labels": {"job": "node", "instance": "host02:9100"}, "health": "down"},
    ]}})
    def test_search_finds_specific_exporter(self, request):
        result = server.prometheus_targets(job="node", search="HOST01")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["targets"][0]["health"], "up")
        self.assertEqual(server.prometheus_targets(search="absent")["total"], 0)

    @patch.dict(os.environ, {"VMAGENT_URLS": "https://agent1.example,https://agent2.example,https://agent3.example"})
    @patch("monitoring_mcp.server.request_json")
    def test_targets_include_sources_and_report_unreachable_agents(self, request):
        def fetch(service, path, *, base_url, params):
            self.assertEqual(service, "VMAGENT")
            self.assertEqual(path, "/api/v1/targets")
            self.assertEqual(params, {"state": "active"})
            if base_url == "https://agent2.example":
                raise RuntimeError("Connection failed")
            return {"data": {"activeTargets": [
                {"labels": {"job": "node", "instance": "host"}, "health": "down"},
                {"labels": {"job": "node", "instance": "healthy"}, "health": "up"},
            ]}}

        request.side_effect = fetch
        result = server.prometheus_targets(job="node", unhealthy_only=True)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(result["total"], 2)
        self.assertEqual([target["source"] for target in result["targets"]], [
            "https://agent1.example", "https://agent3.example",
        ])
        self.assertEqual(result["errors"], [{"source": "https://agent2.example", "error": "Connection failed"}])


if __name__ == "__main__":
    unittest.main()
