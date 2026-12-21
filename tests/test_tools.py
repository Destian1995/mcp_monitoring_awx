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
    @patch("monitoring_mcp.server.request_json", return_value={"data": {"activeTargets": [
        {"labels": {"job": "node", "instance": "host01"}, "health": "up"},
        {"labels": {"job": "node", "instance": "host02"}, "health": "down", "lastError": "timeout"},
    ]}})
    def test_unhealthy_targets_are_easy_to_find(self, request):
        result = server.prometheus_targets(job="node", unhealthy_only=True)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["targets"][0]["instance"], "host02")


if __name__ == "__main__":
    unittest.main()
