import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import routes
from src.agent.registry import AgentRegistry


class NoLookupRegistry(AgentRegistry):
    def list(self, *args, **kwargs):
        raise AssertionError("protected registry lookup should not be called")


@pytest.fixture
def api_client():
    original_registry = routes.registry
    registry = AgentRegistry()
    routes.registry = registry
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v2")
    with TestClient(app) as client:
        yield client, registry
    routes.registry = original_registry


def test_list_agents_filters_by_workspace(api_client):
    client, registry = api_client
    registry.register(
        "alpha-agent",
        "worker.processor",
        {"workspace_id": " alpha "},
    )
    registry.register(
        "beta-agent",
        "worker.processor",
        {"workspace_id": "beta"},
    )

    response = client.get(
        "/api/v2/agents",
        headers={"X-Workspace-Id": "alpha", "X-Workspace-Role": "viewer"},
    )

    assert response.status_code == 200
    agents = response.json()["agents"]
    assert [agent["name"] for agent in agents] == ["alpha-agent"]
    assert agents[0]["config"]["workspace_id"] == "alpha"


def test_list_agents_rejects_unauthorized_role_before_lookup(api_client):
    client, _ = api_client
    routes.registry = NoLookupRegistry()

    response = client.get(
        "/api/v2/agents",
        headers={"X-Workspace-Id": "alpha", "X-Workspace-Role": "guest"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "workspace role is not allowed"


@pytest.mark.parametrize("workspace_id", [None, " "])
def test_list_agents_rejects_malformed_workspace_before_lookup(
    api_client,
    workspace_id,
):
    client, _ = api_client
    routes.registry = NoLookupRegistry()
    headers = {"X-Workspace-Role": "viewer"}
    if workspace_id is not None:
        headers["X-Workspace-Id"] = workspace_id

    response = client.get("/api/v2/agents", headers=headers)

    assert response.status_code == 400


def test_list_agents_rejects_invalid_status_before_lookup(api_client):
    client, _ = api_client
    routes.registry = NoLookupRegistry()

    response = client.get(
        "/api/v2/agents?status=missing",
        headers={"X-Workspace-Id": "alpha", "X-Workspace-Role": "operator"},
    )

    assert response.status_code == 400
