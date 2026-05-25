"""Verify release image smoke tests against immutable registry digests."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence


SHA256_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
DEFAULT_DIGEST_KEYS = (
    "digest",
    "image_digest",
    "container.digest",
    "image.digest",
    "release.image_digest",
    "release.image.digest",
)

CommandRunner = Callable[..., subprocess.CompletedProcess]


@dataclass(frozen=True)
class DigestSmokeResult:
    image_ref: str
    metadata_digest: str
    smoke_commands: Sequence[Sequence[str]]


class DigestSmokeError(ValueError):
    """Raised when release digest metadata is invalid."""


def build_digest_ref(image: str, digest: str) -> str:
    _validate_digest(digest)
    if "@" in image:
        raise DigestSmokeError(
            "image must be a registry image name, not a digest ref"
        )
    return f"{image}@{digest}"


def load_release_metadata(path: str | Path) -> Mapping[str, Any]:
    with open(path, encoding="utf-8") as metadata_file:
        metadata = json.load(metadata_file)
    if not isinstance(metadata, Mapping):
        raise DigestSmokeError("release metadata must be a JSON object")
    return metadata


def extract_metadata_digest(
    metadata: Mapping[str, Any],
    digest_key: Optional[str] = None,
) -> str:
    keys = (digest_key,) if digest_key else DEFAULT_DIGEST_KEYS
    for key in keys:
        value = _get_nested(metadata, key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise DigestSmokeError(
                f"metadata digest at {key!r} must be a string"
            )
        _validate_digest(value)
        return value
    raise DigestSmokeError(
        "release metadata does not contain an image digest; expected one of "
        f"{', '.join(keys)}"
    )


def verify_release_digest_smoke(
    image: str,
    digest: str,
    metadata: Mapping[str, Any],
    smoke_commands: Iterable[Sequence[str]],
    *,
    digest_key: Optional[str] = None,
    runner: CommandRunner = subprocess.run,
) -> DigestSmokeResult:
    """Pull an immutable image digest and run smoke commands against it."""

    metadata_digest = extract_metadata_digest(metadata, digest_key)
    _validate_digest(digest)
    if digest != metadata_digest:
        raise DigestSmokeError(
            "pushed image digest does not match release metadata: "
            f"{digest} != {metadata_digest}"
        )

    image_ref = build_digest_ref(image, digest)
    commands = [tuple(command) for command in smoke_commands]
    if not commands:
        raise DigestSmokeError("at least one smoke command is required")

    runner(["docker", "pull", image_ref], check=True)
    inspect_result = runner(
        [
            "docker",
            "image",
            "inspect",
            image_ref,
            "--format",
            "{{json .RepoDigests}}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    _verify_inspected_digest(image_ref, digest, inspect_result.stdout)
    for command in commands:
        runner(["docker", "run", "--rm", image_ref, *command], check=True)

    return DigestSmokeResult(
        image_ref=image_ref,
        metadata_digest=metadata_digest,
        smoke_commands=commands,
    )


def parse_smoke_command(command: str) -> Sequence[str]:
    parts = shlex.split(command)
    if not parts:
        raise DigestSmokeError("smoke command cannot be empty")
    return parts


def _validate_digest(digest: str) -> None:
    if not SHA256_DIGEST_RE.match(digest):
        raise DigestSmokeError(
            "image digest must be a sha256 digest such as "
            "sha256:<64 hex chars>"
        )


def _get_nested(metadata: Mapping[str, Any], dotted_key: str) -> Any:
    current: Any = metadata
    for part in dotted_key.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def _verify_inspected_digest(
    image_ref: str,
    digest: str,
    repo_digests_output: str,
) -> None:
    try:
        repo_digests = json.loads(repo_digests_output or "[]")
    except json.JSONDecodeError as exc:
        raise DigestSmokeError(
            "docker inspect returned invalid RepoDigests"
        ) from exc

    if not isinstance(repo_digests, list) or not all(
        isinstance(item, str) for item in repo_digests
    ):
        raise DigestSmokeError(
            "docker inspect RepoDigests must be a string list"
        )

    if image_ref not in repo_digests and not any(
        item.endswith(f"@{digest}") for item in repo_digests
    ):
        raise DigestSmokeError(
            "registry-pulled image digest was not found in docker "
            "inspect output"
        )
