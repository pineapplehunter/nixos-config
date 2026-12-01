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
from urllib.parse import unquote, urlsplit


DEFAULT_REPOSITORY = "https://github.com/pineapplehunter/pi-customizations"
PACKAGE = "pi-customizations"
CHECKOUT_SOURCE = "./pi-update/checkout"
NPM_FLAGS = (
    "--legacy-peer-deps", "--ignore-scripts", "--no-audit", "--no-fund",
)


def read_json(path: Path, default=None):
    if not path.exists():
        if default is not None:
            return default
        raise ValueError(f"missing required file: {path}")
    return json.loads(path.read_text())


def write_file(path: Path, text: str) -> None:
    """Replace files instead of following Home Manager instruction links."""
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


def legacy_package(entry) -> bool:
    """Retire only this module's two old Nix-store resource packages."""
    value = source(entry)
    return value.startswith("/nix/store/") and Path(value).name.endswith(
        ("-pineapplehunter", "-anthropic-skills")
    )


def reconcile(
    settings: dict, desired: list, previous: list,
) -> tuple[dict, list]:
    existing = settings.get("packages", [])
    if not isinstance(existing, list):
        raise ValueError("settings packages must be a list")
    # The old activation replaced the entire package list. Its resource
    # paths identify that migration; adopt matching declarations only then.
    migrating = any(legacy_package(entry) for entry in existing)
    # Otherwise keep pre-existing packages and manual filters/version edits.
    retained = [
        entry for entry in existing
        if entry not in previous and not legacy_package(entry)
        and not (migrating and entry in desired)
    ]
    owned = []
    for entry in desired:
        match = next(
            (old for old in retained
             if package_key(old) == package_key(entry)),
            None,
        )
        if match is None:
            retained.append(entry)
            owned.append(entry)
    return {**settings, "packages": retained}, owned


def local_path(value: str, base: Path) -> Path:
    return Path(os.path.abspath(base / Path(value).expanduser()))


def managed_archive(value: str, archives: Path, npm_root: Path) -> bool:
    if not value.startswith("file:"):
        return False
    url = urlsplit(value)
    path = local_path(unquote(url.path), npm_root)
    return (
        not url.netloc and path.parent.parent == archives
        and path.parent.name.startswith("build-")
        and path.name.startswith(f"{PACKAGE}-") and path.suffix == ".tgz"
    )


def register_checkout(settings: dict, root: Path, legacy: Path) -> None:
    agent = root.parent
    archive_prefix = f"npm:{PACKAGE}@"
    archives = root / "archives"
    registered = any(
        local_path(source(entry), agent) == agent / CHECKOUT_SOURCE
        for entry in settings["packages"]
    )
    packages = []
    for entry in settings["packages"]:
        value = source(entry)
        if local_path(value, agent) == legacy / "package":
            continue
        if value.startswith(archive_prefix) and managed_archive(
            value.removeprefix(archive_prefix), archives, agent / "npm",
        ):
            if not registered:
                packages.append(
                    {**entry, "source": CHECKOUT_SOURCE}
                    if isinstance(entry, dict) else CHECKOUT_SOURCE
                )
                registered = True
        else:
            packages.append(entry)
    if not registered:
        packages.append(CHECKOUT_SOURCE)
    settings["packages"] = packages


def uninstall_archive(root: Path) -> None:
    npm_root = root.parent / "npm"
    manifest = read_json(npm_root / "package.json", {})
    version = manifest.get("dependencies", {}).get(PACKAGE, "")
    if managed_archive(version, root / "archives", npm_root):
        if npm_root.is_symlink():
            raise ValueError(f"unexpected npm directory symlink: {npm_root}")
        subprocess.run(
            ["npm", "uninstall", PACKAGE, *NPM_FLAGS,
             "--prefix", str(npm_root)],
            cwd=root, check=True,
        )


def install(checkout: Path, home: Path, root: Path, pi: str) -> None:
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
    legacy = home / ".pi/customizations"
    state_path = root / "managed-packages.json"
    state = read_json(state_path, {})
    if not state_path.exists() and not legacy.is_symlink():
        state = read_json(legacy / "managed-packages.json", {})
    settings, state["agent"] = reconcile(
        read_json(settings_path, {}), declared["packages"],
        state.get("agent", []),
    )
    register_checkout(settings, root, legacy)
    active = agent / CHECKOUT_SOURCE
    if active.is_symlink() or (active.exists() and not active.is_dir()):
        raise ValueError(f"expected a real checkout directory: {active}")

    subprocess.run(
        ["npm", "ci", "--omit=dev", *NPM_FLAGS], cwd=checkout, check=True,
    )
    uninstall_archive(root)
    previous = checkout.with_name("previous")
    if active.exists():
        active.rename(previous)
    try:
        checkout.rename(active)
    except OSError:
        if previous.exists():
            previous.rename(active)
        raise

    write_json(settings_path, settings)
    write_json(state_path, state)
    write_file(agent / "AGENTS.md", instructions)
    subprocess.run(
        [pi, "update", "--extensions", "--no-approve"], cwd=root,
        env={**os.environ, "PI_CODING_AGENT_DIR": str(agent)}, check=True,
    )

    # Only delete old snapshots and archives after the update succeeds.
    if not legacy.is_symlink():
        for path in (legacy / "package", legacy / "previous"):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
    archives = root / "archives"
    if not archives.is_symlink():
        for path in archives.glob("build-*"):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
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
    with (root / "update.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with tempfile.TemporaryDirectory(
                prefix=".stage-", dir=root,
            ) as tmp:
                checkout = Path(tmp) / "checkout"
                if args.local is not None:
                    local = args.local.expanduser().resolve(strict=True)
                    if root.resolve().is_relative_to(local) or any(
                        local.is_relative_to(path.resolve()) for path in (
                            root.parent, home / ".pi/customizations",
                        )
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
                install(checkout, home, root, pi)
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
