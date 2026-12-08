"""Install Pi customizations from Git or a local checkout."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


DEFAULT_REPOSITORY = "https://github.com/pineapplehunter/pi-customizations"
PACKAGE = "pi-customizations"
CHECKOUT_SOURCE = "./pi-update/checkout"


def read_json(path: Path, default=None):
    if not path.exists():
        if default is not None:
            return default
        raise ValueError(f"missing required file: {path}")
    return json.loads(path.read_text())


def write_file(path: Path, text: str) -> None:
    """Replace the destination atomically without writing through symlinks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent,
    )
    try:
        with os.fdopen(descriptor, "w") as output:
            output.write(text)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def write_json(path: Path, value) -> None:
    write_file(path, json.dumps(value, indent=2) + "\n")


def source(entry) -> str:
    value = entry.get("source") if isinstance(entry, dict) else entry
    if not isinstance(value, str) or not value:
        raise ValueError("package entries need a nonempty source string")
    return value


def package_key(entry) -> str:
    value = source(entry)
    if value.startswith("npm:"):
        return re.match(r"npm:(?:@[^/]+/)?[^@]+", value).group()
    if value.startswith(("https://", "git:")):
        return value.split("@", 1)[0].removesuffix(".git")
    return value


def reconcile(settings: dict, desired: list, previous: list) -> list:
    existing = settings.get("packages", [])
    if not isinstance(existing, list):
        raise ValueError("settings packages must be a list")
    # Only exact matches from the ownership record are managed. Manual
    # packages, including version pins and resource filters, take priority.
    packages = [entry for entry in existing if entry not in previous]
    keys = {package_key(entry) for entry in packages}
    owned = []
    for entry in desired:
        key = package_key(entry)
        if key not in keys:
            packages.append(entry)
            keys.add(key)
            owned.append(entry)
    settings["packages"] = packages
    return owned


def install(checkout: Path, root: Path, pi: str) -> None:
    manifest = read_json(checkout / "package.json")
    if manifest.get("name") != PACKAGE:
        raise ValueError("expected the pi-customizations package")
    declared = read_json(checkout / "settings.json")
    if set(declared) != {"packages"} or not isinstance(
        declared["packages"], list,
    ):
        raise ValueError("repository settings must contain only packages")
    for entry in declared["packages"]:
        if not source(entry).startswith(("npm:", "git:", "https://")):
            raise ValueError("repository packages must use npm or Git sources")
    instructions = (checkout / "AGENTS.md").read_text()
    agent = root.parent
    settings_path = agent / "settings.json"
    if settings_path.is_symlink():
        raise ValueError(f"unexpected settings symlink: {settings_path}")
    state_path = root / "managed-packages.json"
    if state_path.is_symlink():
        raise ValueError(f"unexpected ownership state symlink: {state_path}")
    state = read_json(state_path, {"agent": []})
    if not isinstance(state, dict) or not isinstance(state.get("agent"), list):
        raise ValueError("managed packages must be an agent list")
    settings = read_json(settings_path, {})
    owned = reconcile(settings, declared["packages"], state["agent"])
    active = agent / CHECKOUT_SOURCE
    if active.is_symlink() or (active.exists() and not active.is_dir()):
        raise ValueError(f"expected a real checkout directory: {active}")
    if not any(
        Path(os.path.abspath(agent / Path(source(entry)).expanduser()))
        == active for entry in settings["packages"]
    ):
        settings["packages"].append(CHECKOUT_SOURCE)

    # Pi supplies the peer dependencies; the lock only covers runtime deps.
    subprocess.run(
        ["npm", "ci", "--omit=dev", "--ignore-scripts", "--no-audit",
         "--no-fund"],
        cwd=checkout, check=True,
    )
    backup = checkout.with_name("backup")
    if active.exists():
        active.rename(backup)
    try:
        checkout.rename(active)
    except OSError:
        if backup.exists():
            backup.rename(active)
        raise

    write_json(settings_path, settings)
    write_json(state_path, {"agent": owned})
    write_file(agent / "AGENTS.md", instructions)
    subprocess.run(
        [pi, "update", "--extensions", "--no-approve"], cwd=root,
        env={**os.environ, "PI_CODING_AGENT_DIR": str(agent)}, check=True,
    )

    print("Pi packages updated. Reload or restart Pi to load new resources.")


def main() -> int:
    cli = argparse.ArgumentParser(prog="pi-update", description=__doc__)
    cli.add_argument(
        "--local", type=Path,
        help="copy this working tree instead of cloning from Git",
    )
    cli.add_argument(
        "--repo",
        default=os.environ.get("PI_CUSTOMIZATIONS_REPO", DEFAULT_REPOSITORY),
    )
    cli.add_argument(
        "--branch", default=os.environ.get("PI_CUSTOMIZATIONS_BRANCH", "main"),
    )
    args = cli.parse_args()
    home = Path.home()
    root = home / ".pi/agent/pi-update"
    if root.is_symlink():
        cli.error(f"expected a real installation directory: {root}")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    pi = os.environ.get("PI_UPDATE_PI", "pi")
    with (root / "update.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with tempfile.TemporaryDirectory(
                prefix=".stage-", dir=root,
            ) as tmp:
                checkout = Path(tmp) / "checkout"
                if args.local is not None:
                    local = args.local.expanduser().resolve(strict=True)
                    if (
                        root.resolve().is_relative_to(local)
                        or local.is_relative_to(root.parent.resolve())
                    ):
                        raise ValueError("--local must be a source checkout")
                    ignored = shutil.ignore_patterns(
                        ".git", "node_modules", ".direnv",
                        "result", "result-*",
                    )
                    shutil.copytree(
                        local, checkout, symlinks=True, ignore=ignored,
                    )
                else:
                    subprocess.run(
                        ["git", "clone", "--depth", "1", "--single-branch",
                         "--branch", args.branch, "--", args.repo,
                         str(checkout)], check=True,
                    )
                install(checkout, root, pi)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            print(f"pi-update: {error}", file=sys.stderr)
            print(
                "External updates are not transactional; "
                "fix the error and retry pi-update.", file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
