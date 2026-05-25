"""CLI entrypoint for release image digest smoke verification."""

import argparse

from src.release.digest_smoke import (
    DigestSmokeError,
    load_release_metadata,
    parse_smoke_command,
    verify_release_digest_smoke,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run release smoke tests against a registry image digest.",
    )
    parser.add_argument("--image", required=True, help="Registry image name")
    parser.add_argument(
        "--digest",
        required=True,
        help="Published sha256 digest",
    )
    parser.add_argument(
        "--metadata",
        required=True,
        help="Path to release metadata JSON containing the recorded digest",
    )
    parser.add_argument(
        "--metadata-digest-key",
        help="Optional dotted key for the recorded digest in metadata JSON",
    )
    parser.add_argument(
        "--smoke-command",
        action="append",
        required=True,
        help="Command to run inside the pulled digest image; repeat as needed",
    )
    args = parser.parse_args()

    try:
        metadata = load_release_metadata(args.metadata)
        verify_release_digest_smoke(
            args.image,
            args.digest,
            metadata,
            [parse_smoke_command(command) for command in args.smoke_command],
            digest_key=args.metadata_digest_key,
        )
    except DigestSmokeError as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
