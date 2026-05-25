import shutil

from src.agent.sandbox import AgentSandbox


def test_get_path_returns_existing_tracked_sandbox(tmp_path):
    sandbox = AgentSandbox(base_path=str(tmp_path))

    created_path = sandbox.create("agent-1")

    assert sandbox.get_path("agent-1") == created_path.resolve()


def test_get_path_returns_none_for_removed_tracked_sandbox(tmp_path):
    sandbox = AgentSandbox(base_path=str(tmp_path))
    created_path = sandbox.create("agent-1")
    shutil.rmtree(created_path)

    assert sandbox.get_path("agent-1") is None
    assert sandbox.get_path("agent-1") is None


def test_get_path_returns_none_for_out_of_root_tracked_path(tmp_path):
    sandbox = AgentSandbox(base_path=str(tmp_path / "root"))
    outside_path = tmp_path / "outside"
    outside_path.mkdir()
    sandbox._sandboxes["agent-1"] = outside_path

    assert sandbox.get_path("agent-1") is None
    assert "agent-1" not in sandbox._sandboxes
