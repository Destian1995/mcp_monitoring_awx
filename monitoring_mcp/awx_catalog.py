"""Read-only AWX resource discovery and relationships."""

from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit, urlunsplit

from .api import awx_page, positive_id, request_json


# Only these fields and relationships are exposed to the language model.
RESOURCE_FIELDS = {
    "job_templates": ("id", "name", "job_type", "playbook", "limit", "ask_limit_on_launch", "ask_inventory_on_launch", "ask_credential_on_launch"),
    "inventories": ("id", "name", "kind", "total_hosts", "total_groups", "has_inventory_sources"),
    "inventory_sources": ("id", "name", "source", "source_path", "status", "last_updated", "last_update_failed", "update_on_launch"),
    "projects": ("id", "name", "scm_type", "scm_branch", "scm_revision", "scm_url", "status", "last_job_failed"),
    "credentials": ("id", "name", "kind", "managed"),
    "credential_types": ("id", "name", "kind", "managed"),
    "users": ("id", "username", "first_name", "last_name", "is_superuser", "is_system_auditor"),
    "workflow_job_templates": ("id", "name", "ask_inventory_on_launch", "ask_limit_on_launch"),
    "workflow_nodes": ("id", "identifier", "success_nodes", "failure_nodes", "always_nodes", "all_parents_must_converge"),
    "hosts": ("id", "name", "enabled"),
    "groups": ("id", "name"),
    "organizations": ("id", "name"),
    "teams": ("id", "name"),
    "jobs": ("id", "name", "status", "created", "finished", "elapsed", "job_type"),
    "execution_environments": ("id", "name", "image"),
}

RESOURCE_FOREIGN_KEYS = {
    "job_templates": ("inventory", "project", "organization", "execution_environment"),
    "inventories": ("organization",),
    "inventory_sources": ("inventory", "source_project", "credential", "execution_environment"),
    "projects": ("organization", "credential"),
    "credentials": ("organization", "credential_type"),
    "workflow_job_templates": ("organization", "inventory"),
    "workflow_nodes": ("workflow_job_template", "unified_job_template", "inventory", "execution_environment"),
    "hosts": ("inventory",),
    "groups": ("inventory",),
    "teams": ("organization",),
    "jobs": ("job_template", "inventory", "project"),
    "execution_environments": ("organization", "credential"),
}

FOREIGN_KEY_RESOURCES = {
    "inventory": "inventories", "project": "projects", "source_project": "projects",
    "organization": "organizations", "credential": "credentials", "credential_type": "credential_types",
    "execution_environment": "execution_environments", "workflow_job_template": "workflow_job_templates",
    "job_template": "job_templates", "unified_job_template": "unified_job_templates",
}

RESOURCE_ALIASES = {
    "job_templates": ("job template", "template", "templates", "шаблон", "шаблоны", "шаблон задания", "шаблоны заданий"),
    "inventories": ("inventory", "инвентарь", "инвентари"),
    "inventory_sources": ("inventory source", "source", "sources", "источник", "источники", "источник инвентаря", "источники инвентаря"),
    "projects": ("project", "проект", "проекты"),
    "credentials": ("credential", "creds", "cred", "account", "accounts", "креды", "кред", "креденшиалы", "учетка", "учётка", "учетки", "учётки", "учетные данные", "учётные данные", "учетная запись", "учётная запись"),
    "credential_types": ("credential type", "тип кредов", "тип учетных данных", "типы учетных данных"),
    "users": ("user", "пользователь", "пользователи", "учетка awx", "учетная запись awx", "учётная запись awx"),
    "workflow_job_templates": ("workflow", "workflows", "workflow template", "сценарий", "сценарии", "шаблон сценария", "воркфлоу", "workflow job template", "цепочка", "процесс"),
    "workflow_nodes": ("workflow node", "nodes", "node", "узел", "узлы", "шаг", "шаги", "шаги сценария"),
    "hosts": ("host", "хост", "хосты", "сервер", "серверы"),
    "groups": ("group", "группа", "группы"),
    "organizations": ("organization", "организация", "организации"),
    "teams": ("team", "команда", "команды"),
    "jobs": ("job", "задание", "задания", "запуск", "запуски"),
    "execution_environments": ("execution environment", "среда выполнения", "среды выполнения"),
    "playbooks": ("playbook", "плейбук", "плейбуки", "сценарий ansible"),
}


def _normalize(value: str) -> str:
    return " ".join(value.casefold().replace("ё", "е").replace("_", " ").replace("-", " ").split())


def _resource(value: str) -> str:
    normalized = _normalize(value)
    for kind, aliases in RESOURCE_ALIASES.items():
        if any(normalized == _normalize(alias) for alias in (kind, *aliases)):
            return kind
    raise ValueError(f"Unknown AWX resource. Supported resources: {', '.join(RESOURCE_ALIASES)}")


def _endpoint(kind: str) -> str:
    return "workflow_job_template_nodes" if kind == "workflow_nodes" else kind


def _fields(kind: str) -> tuple[str, ...]:
    extra = ("inputs",) if kind == "credentials" else ()
    return (*RESOURCE_FIELDS[kind], *RESOURCE_FOREIGN_KEYS.get(kind, ()), "summary_fields", *extra)


def _safe_url(value: str) -> str:
    """Keep the SCM location without URL-embedded credentials or query tokens."""
    parsed = urlsplit(value)
    if parsed.scheme and parsed.netloc:
        return urlunsplit((parsed.scheme, parsed.netloc.rsplit("@", 1)[-1], parsed.path, "", ""))
    return value.split("?", 1)[0].split("#", 1)[0].rsplit("@", 1)[-1]


def _summary(kind: str, item: dict) -> dict:
    result = {key: item.get(key) for key in RESOURCE_FIELDS[kind]}
    summaries = item.get("summary_fields") or {}
    for relation in RESOURCE_FOREIGN_KEYS.get(kind, ()):
        related = summaries.get(relation) or {}
        identifier = item.get(relation)
        result[f"{relation}_id"] = identifier
        result[f"{relation}_name"] = related.get("name") if identifier and related.get("id") in (None, identifier) else None
        if relation == "unified_job_template":
            result["unified_job_template_type"] = related.get("unified_job_type") or related.get("type")

    if kind in {"job_templates", "inventory_sources", "workflow_nodes", "jobs"}:
        credentials = summaries.get("credentials")
        result["credentials"] = [
            {key: credential.get(key) for key in ("id", "name", "kind", "credential_type_id")}
            for credential in credentials
        ] if isinstance(credentials, list) else None
    if kind == "credentials":
        username = (item.get("inputs") or {}).get("username")
        if isinstance(username, str) and username and not username.startswith("$encrypted$"):
            result["username"] = username
    if kind == "projects" and result.get("scm_url"):
        result["scm_url"] = _safe_url(result["scm_url"])
    return result


def _page(kind: str, path: str, page: int, **filters) -> dict:
    data = awx_page(path, _fields(kind), page, **filters)
    data["resource"] = kind
    data["results"] = [_summary(kind, item) for item in data["results"]]
    return data


def search_resource(kind: str, search: str, page: int) -> dict:
    if kind == "playbooks":
        if not search.strip():
            raise ValueError("Playbooks belong to a project. Use awx_related_resources(resource='projects', relation='playbooks', name=...)")
        data = _page(
            "job_templates", "/api/v2/job_templates/", page,
            or__playbook__icontains=search, or__name__icontains=search,
        )
        data["resource"] = "playbook_usage"
        return data
    return _page(kind, f"/api/v2/{_endpoint(kind)}/", page, search=search)


def _exact_matches(kind: str, name: str, page: int) -> dict:
    field = "username" if kind == "users" else "name"
    if kind == "workflow_nodes":
        field = "identifier"
    return _page(kind, f"/api/v2/{_endpoint(kind)}/", page, **{field: name})


def _find_exact_name(name: str, page: int, exclude: str = "") -> dict:
    # Job runs and workflow nodes can share names with their parent templates.
    kinds = [kind for kind in RESOURCE_FIELDS if kind not in {exclude, "jobs", "workflow_nodes"}]
    matches = []
    errors = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        requests = [(kind, executor.submit(_exact_matches, kind, name, page)) for kind in kinds]
        for kind, request in requests:
            try:
                result = request.result()
            except RuntimeError as exc:
                errors.append({"resource": kind, "error": str(exc)})
                continue
            if result["count"]:
                matches.append(result)

    if len(errors) == len(kinds):
        raise RuntimeError("AWX name lookup failed in every searched resource")
    if len(matches) == 1:
        result = matches[0]
        if result["count"] == 1 and len(result["results"]) == 1:
            try:
                result = awx_resource_details(result["resource"], resource_id=result["results"][0]["id"])
            except RuntimeError as exc:
                errors.append({"resource": result["resource"], "error": str(exc)})
        result["message"] = f"Found exact name in AWX {result['resource']}. Read the returned object's relationship fields."
    else:
        result = {
            "resource": "auto",
            "count": sum(match["count"] for match in matches),
            "page": page,
            "has_more": any(match["has_more"] for match in matches),
            "results": [
                {"resource": match["resource"], **item}
                for match in matches for item in match["results"]
            ],
            "message": "Exact name exists in several AWX resource types; use the relevant object." if matches else
                       "No exact name matches in the accessible AWX resource types.",
        }
    if errors:
        result["lookup_errors"] = errors
    result["searched_name"] = name
    return result


def awx_find_resources(resource: str = "auto", search: str = "", page: int = 1) -> dict:
    """Find AWX objects by name. Use resource=auto to identify a named catalog object and read its relationships. Types include job_templates (шаблоны), inventories (инвентари), credentials (креды, учётки), projects (проекты), workflow_job_templates (сценарии), inventory_sources (источники), hosts, groups, users, organizations, teams, credential_types, execution_environments. For jobs, workflow_nodes or playbooks specify their type. If the selected type has no matches, search the exact name in other catalog types."""
    search = search.strip()
    if _normalize(resource) == "auto":
        if not search:
            raise ValueError("Provide the object name or a resource type")
        return _find_exact_name(search, page)
    kind = _resource(resource)
    result = search_resource(kind, search, page)
    if result["count"] == 0 and search and kind != "playbooks":
        result = _find_exact_name(search, page, exclude=kind)
        result["requested_resource"] = kind
        result["requested_resource_count"] = 0
    return result


def awx_resource_details(resource: str, name: str = "", resource_id: int = 0, page: int = 1) -> dict:
    """Read AWX object details by ID or exact name. For job_templates this shows the configured inventory, credentials, project, and playbook; credentials includes the username when available."""
    kind = _resource(resource)
    if kind == "playbooks":
        raise ValueError("Use awx_related_resources for the playbooks in a project, or awx_find_resources to search playbook usage")
    if resource_id:
        identifier = positive_id(resource_id)
    else:
        if not name.strip():
            raise ValueError("Provide the resource ID or exact name")
        data = _exact_matches(kind, name.strip(), page)
        if data["count"] != 1 or len(data["results"]) != 1:
            return data
        identifier = positive_id(data["results"][0]["id"])
    path = f"/api/v2/{_endpoint(kind)}/{identifier}/"
    item = request_json("AWX", path)
    result = _summary(kind, item)
    for relation in RESOURCE_FOREIGN_KEYS.get(kind, ()):
        identifier = result.get(f"{relation}_id")
        if identifier and not result.get(f"{relation}_name") and relation in FOREIGN_KEY_RESOURCES:
            try:
                related = request_json("AWX", f"/api/v2/{FOREIGN_KEY_RESOURCES[relation]}/{positive_id(identifier)}/")
                result[f"{relation}_name"] = related.get("name")
            except RuntimeError as exc:
                result[f"{relation}_lookup_error"] = str(exc)
    if kind in {"job_templates", "inventory_sources"}:
        try:
            credentials = _page("credentials", f"{path}credentials/", 1)
            result["credentials"] = credentials["results"]
            result["credentials_count"] = credentials["count"]
            result["credentials_has_more"] = credentials["has_more"]
        except RuntimeError as exc:
            result["credential_lookup_error"] = str(exc)
    return {"resource": kind, "count": 1, "page": 1, "has_more": False, "results": [result]}


def awx_job_template_details(template_name: str = "", template_id: int = 0, page: int = 1) -> dict:
    """Get all configured relationships of a named AWX Job Template: inventory, project, playbook, credentials (креды/учётки), and prompt options."""
    return awx_resource_details("job_templates", name=template_name, resource_id=template_id, page=page)


# Explicit AWX subresources and reverse filters. All operations are GET requests.
RELATED_PATHS = {
    ("job_templates", "credentials"): "credentials",
    ("inventories", "inventory_sources"): "inventory_sources",
    ("inventories", "hosts"): "hosts",
    ("inventories", "groups"): "groups",
    ("inventories", "job_templates"): "job_templates",
    ("projects", "playbooks"): "playbooks",
    ("projects", "inventory_sources"): "scm_inventory_sources",
    ("inventory_sources", "credentials"): "credentials",
    ("workflow_job_templates", "workflow_nodes"): "workflow_nodes",
    ("groups", "hosts"): "hosts",
}
RELATED_FILTERS = {
    ("projects", "job_templates"): "project",
    ("credentials", "job_templates"): "credentials__id",
    ("credential_types", "credentials"): "credential_type",
    ("organizations", "inventories"): "organization",
    ("organizations", "projects"): "organization",
    ("organizations", "credentials"): "organization",
    ("organizations", "teams"): "organization",
}


def awx_related_resources(resource: str, relation: str, resource_id: int = 0, name: str = "", search: str = "", page: int = 1) -> dict:
    """List related AWX objects by parent ID or exact name: job template→credentials, inventory→sources/hosts/groups/templates, project→playbooks/templates/sources, workflow→nodes, credential→templates, credential type→credentials, organization→projects/inventories/credentials/teams."""
    kind = _resource(resource)
    related = _resource(relation)
    pair = (kind, related)
    if pair not in RELATED_PATHS and pair not in RELATED_FILTERS:
        options = [target for parent, target in (*RELATED_PATHS, *RELATED_FILTERS) if parent == kind]
        raise ValueError(f"Supported relations for {kind}: {', '.join(options)}")
    if resource_id:
        identifier = positive_id(resource_id)
    else:
        if not name.strip():
            raise ValueError("Provide the parent resource ID or exact name")
        matches = _exact_matches(kind, name.strip(), 1)
        if matches["count"] != 1 or len(matches["results"]) != 1:
            message = "No matching parent found" if matches["count"] == 0 else "Select the parent by ID"
            return {"parent_matches": matches, "message": message}
        identifier = positive_id(matches["results"][0]["id"])
    if pair in RELATED_FILTERS:
        data = _page(related, f"/api/v2/{_endpoint(related)}/", page, search=search, **{RELATED_FILTERS[pair]: identifier})
    else:
        path = f"/api/v2/{_endpoint(kind)}/{identifier}/{RELATED_PATHS[pair]}/"
        if related == "playbooks":
            if page < 1:
                raise ValueError("page must be positive")
            playbooks = request_json("AWX", path)
            if not isinstance(playbooks, list):
                raise RuntimeError("Unexpected AWX project playbook response")
            matches = [filename for filename in playbooks if isinstance(filename, str) and search.casefold() in filename.casefold()]
            offset = (page - 1) * 20
            data = {"resource": "playbooks", "count": len(matches), "page": page, "has_more": offset + 20 < len(matches),
                    "results": matches[offset:offset + 20]}
        else:
            data = _page(related, path, page, search=search)
    data["parent_resource"] = kind
    data["parent_id"] = identifier
    return data
