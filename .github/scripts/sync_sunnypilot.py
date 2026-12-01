#!/usr/bin/env python3
"""Compare sunnypilot release-tizi with origin/release and describe the sync.

origin/release is a root snapshot commit ("sunnypilot vX.Y.Z") plus local
patches. A newer release-tizi snapshot is a new root commit, so the patches
to keep are every commit on origin/release except that oldest root.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

VERSION_RE = re.compile(r"^sunnypilot Version (\d+\.\d+\.\d+)\b")
MARKER_RE = re.compile(
    r"<!-- sync-base: upstream=([0-9a-f]{40}) release=([0-9a-f]{40}) publish=([0-9a-f]{40}) -->"
)
BACKUP_RE = re.compile(r"^v\d+\.\d+\.\d+$")


def parse_version(text: str) -> str:
    if text.startswith("\ufeff"):
        text = text[1:]
    first = text.splitlines()[0].strip() if text.strip() else ""
    match = VERSION_RE.match(first)
    if not match:
        raise SystemExit(f"Could not parse sunnypilot version from {first!r}")
    return match.group(1)


def version_key(version: str) -> tuple[int, int, int]:
    parts = version.split(".")
    if len(parts) != 3:
        raise SystemExit(f"Expected a three-part version, got {version!r}")
    return tuple(int(part) for part in parts)  # type: ignore[return-value]


def backup_branch(version: str) -> str:
    name = f"v{version}"
    if not BACKUP_RE.match(name):
        raise SystemExit(f"Refusing backup branch name {name!r}")
    return name


def sync_marker(upstream: str, release: str, publish: str) -> str:
    for label, sha in ("upstream", upstream), ("release", release), ("publish", publish):
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise SystemExit(f"Invalid {label} sha {sha!r}")
    return f"<!-- sync-base: upstream={upstream} release={release} publish={publish} -->"


def parse_marker(body: str) -> tuple[str, str, str] | None:
    match = MARKER_RE.search(body or "")
    if not match:
        return None
    return match.group(1), match.group(2), match.group(3)


def write_output(key: str, value: str) -> None:
    # Callers append this stdout to GITHUB_OUTPUT when they need step outputs.
    print(f"{key}={value}")


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True, encoding="utf-8").strip()


def release_patch_shas(ref: str = "origin/release") -> list[str]:
    listing = git("rev-list", "--reverse", ref)
    shas = [line.strip() for line in listing.splitlines() if line.strip()]
    if not shas:
        raise SystemExit(f"{ref} has no commits")
    root = shas[0]
    parents = [line for line in git("rev-parse", f"{root}^@").splitlines() if line.strip()]
    if parents:
        raise SystemExit(
            f"Refusing to cherry-pick: the oldest commit on {ref} ({root}) is not a root commit. "
            "Expected release to be the sunnypilot snapshot plus local patches."
        )
    return shas[1:]


def patch_list(shas: list[str]) -> str:
    if not shas:
        return "- (no local patches)"
    lines = []
    for sha in shas:
        short, subject = git("log", "-1", "--format=%h%x09%s", sha).split("\t", 1)
        lines.append(f"- `{short}` {subject}")
    return "\n".join(lines)


def render_pr_body(
    local_version: str,
    upstream_version: str,
    upstream_sha: str,
    release_sha: str,
    publish_sha: str,
    shas: list[str],
) -> str:
    backup = backup_branch(local_version)
    marker = sync_marker(upstream_sha, release_sha, publish_sha)
    return f"""## sunnypilot {upstream_version}

`release` is on **{local_version}**. [`sunnypilot/release-tizi`](https://github.com/sunnypilot/sunnypilot/commits/release-tizi) is on **{upstream_version}** (`{upstream_sha}`).

`staging` contains that snapshot plus every local commit on `release` except the original snapshot:

{patch_list(shas)}

The pull request also has a review merge so GitHub can diff this branch against `release`. Publishing does not keep that merge. It points `release` at `{publish_sha}`, which is the snapshot plus the cherry-picks above.

Comment `/merge` to publish. A repository owner or collaborator has to post that comment. The command will:

1. Back up the current `release` branch to `{backup}`
2. Force-update `release` to `{publish_sha}`

Do not use the GitHub merge button. That would keep the review merge on `release`.

{marker}
"""


def cmd_compare(args: argparse.Namespace) -> None:
    local = parse_version(Path(args.local).read_text(encoding="utf-8"))
    upstream = parse_version(Path(args.upstream).read_text(encoding="utf-8"))
    newer = version_key(upstream) > version_key(local)
    write_output("newer", "true" if newer else "false")
    write_output("local_version", local)
    write_output("upstream_version", upstream)


def cmd_patches(_: argparse.Namespace) -> None:
    for sha in release_patch_shas():
        print(sha)


def cmd_backup_name(args: argparse.Namespace) -> None:
    version = parse_version(Path(args.changelog).read_text(encoding="utf-8"))
    print(backup_branch(version))


def cmd_pr_body(args: argparse.Namespace) -> None:
    shas = [line.strip() for line in Path(args.patches).read_text(encoding="utf-8").splitlines() if line.strip()]
    Path(args.output).write_text(
        render_pr_body(
            args.local_version,
            args.upstream_version,
            args.upstream_sha,
            args.release_sha,
            args.publish_sha,
            shas,
        ),
        encoding="utf-8",
    )


def cmd_parse_marker(args: argparse.Namespace) -> None:
    parsed = parse_marker(Path(args.body).read_text(encoding="utf-8"))
    if parsed is None:
        raise SystemExit("Pull request body is missing the sync-base marker")
    write_output("upstream_sha", parsed[0])
    write_output("release_sha", parsed[1])
    write_output("publish_sha", parsed[2])


def cmd_self_test(_: argparse.Namespace) -> None:
    assert parse_version("sunnypilot Version 2026.002.004 (2026-11-29)\n") == "2026.002.004"
    assert version_key("2026.002.010") > version_key("2026.002.004")
    assert version_key("2026.003.000") > version_key("2026.002.999")
    assert not (version_key("2026.002.004") > version_key("2026.002.004"))
    assert backup_branch("2026.002.004") == "v2026.002.004"
    upstream = "a" * 40
    release = "b" * 40
    publish = "c" * 40
    body = render_pr_body("2026.002.004", "2026.002.005", upstream, release, publish, [])
    assert parse_marker(body) == (upstream, release, publish)
    assert "Do not use the GitHub merge button" in body

    changelog = Path("CHANGELOG.md")
    if changelog.is_file() and Path(".git").exists():
        assert parse_version(changelog.read_text(encoding="utf-8")) == "2026.002.004"
        patches = release_patch_shas()
        assert len(patches) == 5
        assert patches[-1].startswith("3826a6bef7")
    print("self-test ok")


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    compare = sub.add_parser("compare")
    compare.add_argument("local")
    compare.add_argument("upstream")
    compare.set_defaults(func=cmd_compare)

    patches = sub.add_parser("patches")
    patches.set_defaults(func=cmd_patches)

    backup = sub.add_parser("backup-name")
    backup.add_argument("changelog")
    backup.set_defaults(func=cmd_backup_name)

    body = sub.add_parser("pr-body")
    body.add_argument("--local-version", required=True)
    body.add_argument("--upstream-version", required=True)
    body.add_argument("--upstream-sha", required=True)
    body.add_argument("--release-sha", required=True)
    body.add_argument("--publish-sha", required=True)
    body.add_argument("--patches", required=True)
    body.add_argument("--output", required=True)
    body.set_defaults(func=cmd_pr_body)

    marker = sub.add_parser("parse-marker")
    marker.add_argument("body")
    marker.set_defaults(func=cmd_parse_marker)

    test = sub.add_parser("self-test")
    test.set_defaults(func=cmd_self_test)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main(sys.argv[1:])
