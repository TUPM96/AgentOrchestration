from src.agent import runtime as runtime_module
from src.agent import sandbox as sandbox_module
from src.agent.runtime import AgentRuntime
from src.agent.sandbox import AgentSandbox, ResourceLimits


class FakeResource:
    RLIMIT_CPU = "cpu"
    RLIMIT_AS = "as"
    error = OSError

    def __init__(self):
        self.calls = []

    def setrlimit(self, name, value):
        self.calls.append((name, value))


def test_apply_limits_records_limits_without_touching_parent_process(
    monkeypatch,
):
    fake_resource = FakeResource()
    monkeypatch.setattr(sandbox_module, "resource", fake_resource)
    sandbox = AgentSandbox()
    limits = ResourceLimits(cpu_time=5, memory_mb=64)

    sandbox.apply_limits("agent-1", limits)

    assert sandbox.get_limits("agent-1") is limits
    assert fake_resource.calls == []


def test_preexec_applies_recorded_limits_at_child_boundary(monkeypatch):
    fake_resource = FakeResource()
    monkeypatch.setattr(sandbox_module, "resource", fake_resource)
    sandbox = AgentSandbox()
    sandbox.apply_limits("agent-1", ResourceLimits(cpu_time=7, memory_mb=128))

    preexec_fn = sandbox.build_preexec_fn("agent-1")
    assert preexec_fn is not None
    preexec_fn()

    assert fake_resource.calls == [
        ("cpu", (7, 7)),
        ("as", (128 * 1024 * 1024, 128 * 1024 * 1024)),
    ]


def test_runtime_attaches_limits_to_child_process_only(monkeypatch):
    fake_resource = FakeResource()
    monkeypatch.setattr(sandbox_module, "resource", fake_resource)
    captured_kwargs = {}

    class FakePopen:
        pid = 123

        def __init__(self, command, **kwargs):
            captured_kwargs.update(kwargs)

        def poll(self):
            return None

    monkeypatch.setattr(runtime_module.subprocess, "Popen", FakePopen)

    runtime = AgentRuntime()
    started = runtime.start(
        "agent-1",
        ["python", "-c", "print('ok')"],
        limits=ResourceLimits(cpu_time=9, memory_mb=256),
    )

    assert started
    assert fake_resource.calls == []
    captured_kwargs["preexec_fn"]()
    assert fake_resource.calls == [
        ("cpu", (9, 9)),
        ("as", (256 * 1024 * 1024, 256 * 1024 * 1024)),
    ]
