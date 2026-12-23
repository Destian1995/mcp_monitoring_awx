import json
import unittest
from unittest.mock import patch

from monitoring_mcp import awx_catalog as catalog


def collection(*items):
    return {"count": len(items), "next": None, "results": list(items)}


class CatalogTests(unittest.TestCase):
    @patch("monitoring_mcp.awx_catalog.request_json", return_value={
        "id": 7, "name": "Windows deployment", "inventory": 42, "project": 3,
        "playbook": "deploy.yml",
        "summary_fields": {"inventory": {"id": 42, "name": "Windows servers"},
                           "project": {"id": 3, "name": "Deployment project"}},
    })
    @patch("monitoring_mcp.api.request_json")
    def test_wrong_resource_type_finds_template_and_its_inventory_by_exact_name(self, request, detail):
        def fetch(service, path, *, params):
            if path == "/api/v2/job_templates/" and params.get("name") == "Windows deployment":
                return collection({"id": 7, "name": "Windows deployment", "inventory": 42})
            if path == "/api/v2/job_templates/7/credentials/":
                return collection({"id": 11, "name": "Machine credential"})
            return collection()

        request.side_effect = fetch
        result = catalog.awx_find_resources("inventories", "Windows deployment")
        self.assertEqual(result["requested_resource"], "inventories")
        self.assertEqual(result["requested_resource_count"], 0)
        self.assertEqual(result["resource"], "job_templates")
        self.assertEqual(result["count"], 1)
        template = result["results"][0]
        self.assertEqual(template["inventory_name"], "Windows servers")
        self.assertEqual(template["project_name"], "Deployment project")
        self.assertEqual(template["credentials"][0]["name"], "Machine credential")
        detail.assert_called_once_with("AWX", "/api/v2/job_templates/7/")

    @patch("monitoring_mcp.api.request_json")
    def test_auto_lookup_returns_actual_types_when_exact_name_is_ambiguous(self, request):
        def fetch(service, path, *, params):
            if path == "/api/v2/inventories/":
                return collection({"id": 42, "name": "Common name"})
            if path == "/api/v2/projects/":
                return collection({"id": 3, "name": "Common name"})
            if path == "/api/v2/credentials/":
                raise RuntimeError("AWX returned HTTP 403")
            return collection()

        request.side_effect = fetch
        result = catalog.awx_find_resources(search="Common name")
        self.assertEqual(result["count"], 2)
        self.assertEqual({item["resource"] for item in result["results"]}, {"inventories", "projects"})
        self.assertEqual(result["lookup_errors"][0]["resource"], "credentials")

    @patch("monitoring_mcp.api.request_json", return_value=collection({
        "id": 4, "name": "Windows credential", "credential_type": 1,
        "summary_fields": {"credential_type": {"id": 1, "name": "Machine"}},
        "inputs": {"username": "example_service", "password": "hidden-password", "ssh_key_data": "hidden-key"},
    }))
    def test_credentials_search_understands_russian_alias_and_excludes_secrets(self, request):
        result = catalog.awx_find_resources("учётка", "Windows")["results"][0]
        self.assertEqual(result["username"], "example_service")
        self.assertEqual(result["credential_type_name"], "Machine")
        self.assertNotIn("inputs", result)
        self.assertNotIn("hidden-password", json.dumps(result))
        self.assertNotIn("hidden-key", json.dumps(result))
        request.assert_called_once_with("AWX", "/api/v2/credentials/", params={"page": 1, "page_size": 20, "search": "Windows"})

    @patch("monitoring_mcp.awx_catalog.request_json", return_value={
        "id": 7, "name": "Windows setup", "inventory": 42, "project": 3, "playbook": "windows.yml",
        "summary_fields": {"inventory": {"id": 42, "name": "Windows prod"},
                           "project": {"id": 3, "name": "Windows project"}},
    })
    @patch("monitoring_mcp.api.request_json", side_effect=[
        collection({"id": 7, "name": "Windows setup"}),
        collection({"id": 11, "name": "Windows machine", "inputs": {"username": "svc-example", "password": "secret"}}),
    ])
    def test_template_details_include_project_playbook_inventory_and_credential_metadata(self, page, detail):
        result = catalog.awx_job_template_details("Windows setup")["results"][0]
        self.assertEqual(result["playbook"], "windows.yml")
        self.assertEqual(result["project_name"], "Windows project")
        self.assertEqual(result["inventory_name"], "Windows prod")
        self.assertEqual(result["credentials"][0]["username"], "svc-example")
        self.assertNotIn("secret", json.dumps(result))
        detail.assert_called_once_with("AWX", "/api/v2/job_templates/7/")
        page.assert_called_with("AWX", "/api/v2/job_templates/7/credentials/", params={"page": 1, "page_size": 20})

    @patch("monitoring_mcp.api.request_json", side_effect=[
        collection({"id": 42, "name": "Windows prod"}),
        collection({"id": 9, "name": "Consul import", "source": "scm", "inventory": 42,
                    "source_project": 3, "summary_fields": {"source_project": {"id": 3, "name": "Git project"}}}),
    ])
    def test_inventory_sources_are_resolved_by_inventory_name(self, request):
        result = catalog.awx_related_resources("инвентарь", "источники", name="Windows prod")
        self.assertEqual(result["parent_id"], 42)
        self.assertEqual(result["results"][0]["source_project_name"], "Git project")
        request.assert_called_with("AWX", "/api/v2/inventories/42/inventory_sources/", params={"page": 1, "page_size": 20, "search": ""})

    @patch("monitoring_mcp.awx_catalog.request_json", return_value=["linux.yml", "windows.yml", "roles/windows_setup.yml"])
    def test_project_playbooks_are_returned_as_filenames(self, request):
        result = catalog.awx_related_resources("проект", "плейбуки", resource_id=3, search="WINDOWS")
        self.assertEqual(result["results"], ["windows.yml", "roles/windows_setup.yml"])
        self.assertEqual(result["count"], 2)
        request.assert_called_once_with("AWX", "/api/v2/projects/3/playbooks/")

    @patch("monitoring_mcp.api.request_json", return_value=collection({
        "id": 11, "identifier": "step1", "unified_job_template": 5, "success_nodes": [12], "failure_nodes": [13],
        "summary_fields": {"unified_job_template": {"id": 5, "name": "Deploy", "unified_job_type": "job"}},
    }))
    def test_workflow_nodes_include_job_template_and_edges(self, request):
        result = catalog.awx_related_resources("сценарий", "узлы", resource_id=2)["results"][0]
        self.assertEqual(result["unified_job_template_name"], "Deploy")
        self.assertEqual(result["success_nodes"], [12])
        self.assertEqual(result["failure_nodes"], [13])
        request.assert_called_once_with("AWX", "/api/v2/workflow_job_templates/2/workflow_nodes/", params={"page": 1, "page_size": 20, "search": ""})

    @patch("monitoring_mcp.api.request_json", return_value=collection({"id": 7, "name": "First", "playbook": "setup.yml"}))
    def test_credential_reverse_lookup_uses_awx_relation_filter(self, request):
        result = catalog.awx_related_resources("credentials", "job_templates", resource_id=11)
        self.assertEqual(result["results"][0]["playbook"], "setup.yml")
        request.assert_called_once_with("AWX", "/api/v2/job_templates/", params={"page": 1, "page_size": 20, "search": "", "credentials__id": 11})

    @patch("monitoring_mcp.api.request_json", return_value=collection({
        "id": 8, "name": "Project", "scm_url": "https://user:secret@example.com/repo.git?token=hidden",
    }))
    def test_project_scm_urls_exclude_credentials_and_query(self, request):
        result = catalog.awx_find_resources("проект")["results"][0]
        self.assertEqual(result["scm_url"], "https://example.com/repo.git")

    @patch("monitoring_mcp.api.request_json", return_value=collection({"id": 1, "name": "Duplicate"}, {"id": 2, "name": "Duplicate"}))
    def test_related_objects_do_not_assume_a_parent_for_duplicate_names(self, request):
        result = catalog.awx_related_resources("inventory", "sources", name="Duplicate")
        self.assertEqual(result["parent_matches"]["count"], 2)
        self.assertEqual(request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
