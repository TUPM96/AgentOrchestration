import json
import subprocess

import pytest

from src.release.digest_smoke import (
    DigestSmokeError,
    build_digest_ref,
    extract_metadata_digest,
    parse_smoke_command,
    verify_release_digest_smoke,
)


DIGEST = "sha256:" + ("a" * 64)
OTHER_DIGEST = "sha256:" + ("b" * 64)


class RecordingRunner:
    def __init__(self, fail_on=None, inspect_stdout=None):
        self.commands = []
        self.fail_on = fail_on or []
        self.inspect_stdout = inspect_stdout

    def __call__(self, command, **kwargs):
        self.commands.append((command, kwargs))
        if any(command[: len(prefix)] == prefix for prefix in self.fail_on):
            raise subprocess.CalledProcessError(1, command)
        stdout = ""
        if command[:3] == ["docker", "image", "inspect"]:
            stdout = self.inspect_stdout or "[]"
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=stdout,
            stderr="",
        )


def test_build_digest_ref_requires_immutable_sha256_digest():
    assert build_digest_ref("ghcr.io/acme/agent", DIGEST) == (
        f"ghcr.io/acme/agent@{DIGEST}"
    )

    with pytest.raises(DigestSmokeError):
        build_digest_ref("ghcr.io/acme/agent:latest", "latest")

    with pytest.raises(DigestSmokeError):
        build_digest_ref(f"ghcr.io/acme/agent@{DIGEST}", DIGEST)


def test_extract_metadata_digest_supports_nested_release_metadata():
    metadata = {"release": {"image": {"digest": DIGEST}}}

    assert extract_metadata_digest(metadata) == DIGEST
    assert extract_metadata_digest(metadata, "release.image.digest") == DIGEST


def test_digest_smoke_pulls_and_runs_only_the_recorded_digest():
    image = "ghcr.io/acme/agent-orchestrator"
    image_ref = f"{image}@{DIGEST}"
    runner = RecordingRunner(inspect_stdout=json.dumps([image_ref]))

    result = verify_release_digest_smoke(
        image,
        DIGEST,
        {"image": {"digest": DIGEST}},
        [["ao", "--help"], ["python", "-m", "src.api.server", "--help"]],
        runner=runner,
    )

    assert result.image_ref == f"ghcr.io/acme/agent-orchestrator@{DIGEST}"
    commands = [command for command, _ in runner.commands]
    assert commands[0] == ["docker", "pull", result.image_ref]
    assert commands[1][:4] == ["docker", "image", "inspect", result.image_ref]
    assert commands[2] == [
        "docker",
        "run",
        "--rm",
        result.image_ref,
        "ao",
        "--help",
    ]
    assert commands[3] == [
        "docker",
        "run",
        "--rm",
        result.image_ref,
        "python",
        "-m",
        "src.api.server",
        "--help",
    ]
    assert all(":latest" not in " ".join(command) for command in commands)


def test_digest_smoke_rejects_metadata_mismatch_before_pull():
    runner = RecordingRunner()

    with pytest.raises(DigestSmokeError, match="does not match"):
        verify_release_digest_smoke(
            "ghcr.io/acme/agent-orchestrator",
            DIGEST,
            {"digest": OTHER_DIGEST},
            [["ao", "--help"]],
            runner=runner,
        )

    assert runner.commands == []


def test_digest_smoke_failure_propagates_to_publication():
    image_ref = f"ghcr.io/acme/agent-orchestrator@{DIGEST}"
    runner = RecordingRunner(
        fail_on=[["docker", "run"]],
        inspect_stdout=json.dumps([image_ref]),
    )

    with pytest.raises(subprocess.CalledProcessError):
        verify_release_digest_smoke(
            "ghcr.io/acme/agent-orchestrator",
            DIGEST,
            {"digest": DIGEST},
            [["ao", "--help"]],
            runner=runner,
        )


def test_inspected_digest_must_match_expected_digest():
    unexpected_ref = f"ghcr.io/acme/agent-orchestrator@{OTHER_DIGEST}"
    runner = RecordingRunner(
        inspect_stdout=json.dumps([unexpected_ref])
    )

    with pytest.raises(DigestSmokeError, match="docker inspect"):
        verify_release_digest_smoke(
            "ghcr.io/acme/agent-orchestrator",
            DIGEST,
            {"digest": DIGEST},
            [["ao", "--help"]],
            runner=runner,
        )


def test_parse_smoke_command_rejects_empty_command():
    assert parse_smoke_command("python --version") == ["python", "--version"]
    assert parse_smoke_command("python -c 'print(1)'") == [
        "python",
        "-c",
        "print(1)",
    ]

    with pytest.raises(DigestSmokeError):
        parse_smoke_command("   ")
