"""Launch named Pi tasks with native sessions and supplied workspaces."""

import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import tomllib
import uuid

THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
STATE_DIR = ".subagent"
NIX_DAEMON_DIR = "/nix/var/nix/daemon-socket"
SHARED_DIRECTORY = "/run/pi-shared"
SUBAGENT_RUNNER = (
    "@SUBAGENT_RUNNER@"
    "/bin/pi-subagent-runner"
)
PINNED_EXTENSIONS = ("pueue-tool", "subagent-pueue")
CODEX_HOST = "codex-host"
CODEX_SOCKET_ENV = "PI_CODEX_HOST_SOCKET"
CODEX_FAST_ENV = "PI_CODEX_HOST_FAST"
CODEX_SOCKET = Path("/run/pi-codex-host/broker.sock")
CHILD_INSTRUCTIONS = """You are a subagent of the parent Pi agent.
Your working directory is a caller-prepared, possibly incomplete workspace
mounted at the original project path. The original project is not accessible.
The workspace can change between turns: reread relevant files before editing.
Launcher state is separate from the project files you are working on.
You inherit the parent's environment, authentication, and settings. Built-in
tool selection is unchanged. Your supplied project is trusted by default.
Your ~/.pi resources are writable tmpfs overlays: changes there are discarded
when this process exits and never propagate to the parent. Symlink targets in
the Nix store remain immutable; replace the link with a copy if you need edits.
The Nix store, untrusted Nix daemon proxy, and networking are available.
Your Pueue daemon is private to this sandbox. Every task completion starts
another turn, or queues a follow-up if you are busy. Do independent work, then
end your response naturally when only background tasks remain; do not wait or
poll. You remain alive until all tasks finish and you process their completion
notifications. Inspect task logs when needed, and continue the original task.
Your conversation is saved separately in /run/pi-subagent/sessions.
Write your final report to /run/pi-subagent/response.md after processing all
results, before ending your final response. Intermediate responses are not
final.
The parent reads that file, not your ordinary final message. Include concise
results, test outcomes, and changed files using project-relative paths.
If inputs are missing, report exactly what the parent should provide before
resuming you. Do not invoke or create other subagents.
"""


def extension_path(agent_source, name):
    extensions = agent_source / "pi-update/checkout/extensions"
    return extensions / name / "index.ts"


@contextlib.contextmanager
def lock(directory, name):
    with (directory / name).open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Session is busy") from None
        yield


def ensure_idle(directory, session_id):
    with lock(directory, "execution.lock"):
        result = subprocess.run(
            ["pueue", "status", "--json"],
            check=True,
            capture_output=True,
            text=True,
        )
        for task in json.loads(result.stdout)["tasks"].values():
            if not (task.get("label") or "").startswith(
                f"subagent:{session_id}:"
            ):
                continue
            status = task["status"]
            if not (isinstance(status, dict) and "Done" in status):
                raise ValueError(f"Session task is not finished: {status}")


def defaults(options, saved, agent_source):
    if options.run:
        _, model, thinking = options.run
    elif saved is not None and not options.profile:
        model, thinking = saved.get("model"), saved.get("thinking_level")
    else:
        config_path = agent_source / "subagents.json"
        try:
            config = json.loads(config_path.read_text())
        except FileNotFoundError:
            raise ValueError(
                "Configure named presets with /subagents first"
            ) from None
        if (
            not isinstance(config, dict)
            or not isinstance(config.get("profiles"), dict)
            or not isinstance(config.get("defaultProfile"), str)
        ):
            raise ValueError(
                f"{config_path}: expected named presets and a default"
            )
        profiles = config["profiles"]
        name = options.profile or config["defaultProfile"]
        if name not in profiles:
            raise ValueError(f"Unknown subagent profile: {name}")
        preset = profiles[name]
        if not isinstance(preset, dict):
            raise ValueError("Subagent preset must be an object")
        model, thinking = preset.get("model"), preset.get("thinkingLevel")
    if not isinstance(model, str) or not re.fullmatch(r"[^/\s]+/\S+", model):
        raise ValueError(
            "Configure model presets with /subagents; "
            "parent model environment is not inherited"
        )
    if thinking not in THINKING_LEVELS:
        raise ValueError("Invalid subagent thinkingLevel")
    options.model, options.thinking = model, thinking


def validate_codex_handoff(options, agent_source):
    provider = options.model.split("/", 1)[0]
    options.codex_host = provider == CODEX_HOST
    if options.run:
        if options.codex_handoff != options.codex_host or (
            options.codex_fast and not options.codex_host
        ):
            raise ValueError("Queued Codex handoff does not match the preset")
    else:
        # Pueue's daemon may have started before the parent toggled /fast.
        setting = os.environ.get(CODEX_FAST_ENV, "")
        if options.codex_host and re.fullmatch(
            r"on|\d{4}-\d{2}-\d{2}", setting
        ):
            options.codex_fast = setting
    if not options.codex_host:
        return
    # The stock parent wrapper exports this exact capability. Never resolve a
    # socket from XDG_RUNTIME_DIR, the profile, a preset, or a user CLI path.
    if (
        os.environ.get(CODEX_SOCKET_ENV) != str(CODEX_SOCKET)
        or CODEX_SOCKET.resolve() != CODEX_SOCKET
        or not CODEX_SOCKET.is_socket()
    ):
        raise ValueError(
            "codex-host requires the broker socket from the parent Pi wrapper"
        )
    if not extension_path(agent_source, CODEX_HOST).is_file():
        raise ValueError("Run pi-update: the codex-host extension is missing")
    project = Path(options.project_path)
    if agent_source.resolve(strict=True) != agent_source or any(
        project.is_relative_to(path) or path.is_relative_to(project)
        for path in (agent_source, Path.home() / ".pi")
    ):
        raise ValueError("Pi resources and the project mount must be separate")
    # The child will cover this file, never follow a link to another mount.
    default = agent_source / "codex-route-default"
    try:
        mode = default.lstat().st_mode
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(mode):
            raise ValueError("codex-route-default must be a regular file")


def nix_proxy_directory():
    # Reuse the parent's bind mount, never the host daemon at the same path.
    for entry in Path("/proc/self/mountinfo").read_text().splitlines():
        root, target, flags = entry.split()[3:6]
        if (target == NIX_DAEMON_DIR and root.endswith("/pi-nix-daemon")
                and "ro" in flags.split(",")):
            return Path(NIX_DAEMON_DIR)
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        raise ValueError("XDG_RUNTIME_DIR is not set")
    return Path(runtime) / "pi-nix-daemon"


def sandbox_command(options, state, agent_source):
    home = Path.home()
    pi_home = home / ".pi"
    nix_proxy_dir = nix_proxy_directory()
    nix_proxy_socket = nix_proxy_dir / "socket"
    if not nix_proxy_socket.is_socket():
        raise ValueError(f"Nix proxy socket not found: {nix_proxy_socket}")
    bwrap: list[str | list[str]] = [
        "--unshare-all",
        # Share the already-filtered network namespace of the parent Pi.
        "--share-net",
        "--die-with-parent",
        "--new-session",
        ["--dev", "/dev"],
        ["--proc", "/proc"],
        ["--tmpfs", "/nix"],
        ["--ro-bind", "/nix/store", "/nix/store"],
        ["--ro-bind", str(nix_proxy_dir), NIX_DAEMON_DIR],
        ["--remount-ro", "/nix"],
        ["--tmpfs", "/run"],
        ["--dir", "/run/pi-subagent"],
        ["--dir", str(home)],
    ]
    unset = {
        "PUEUE_CONFIG_PATH", "PI_PUEUE_NOTIFY_DIR", "PI_SESSION_ID",
        "PI_SESSION_FILE", "PI_PROVIDER", "PI_MODEL", "PI_REASONING_LEVEL",
        CODEX_SOCKET_ENV, CODEX_FAST_ENV, "DBUS_SESSION_BUS_ADDRESS",
    }
    unset.update(key for key in os.environ if key.startswith("PI_CODEX_"))
    if options.codex_host:
        unset.add("CODEX_HOME")
    for key in sorted(unset):
        bwrap.append(["--unsetenv", key])
    for entry in ("/etc", "/bin", "/usr"):
        bwrap.append(["--ro-bind", entry, entry])
    if pi_home.is_dir():
        bwrap.extend([
            ["--overlay-src", str(pi_home), "--tmp-overlay", str(pi_home)],
            ["--tmpfs", str(pi_home / "agent/sessions")],
        ])
    if not agent_source.is_relative_to(pi_home):
        bwrap.append([
            "--overlay-src", str(agent_source),
            "--tmp-overlay", str(agent_source),
        ])
    if agent_source != pi_home / "agent":
        bwrap.append(["--tmpfs", str(agent_source / "sessions")])
    bwrap.extend([
        ["--bind", options.directory, options.project_path],
        # Keep launcher metadata and lock files out of the writable project.
        ["--tmpfs", str(Path(options.project_path) / STATE_DIR)],
        ["--bind", str(state / "tmp"), "/tmp"],
        ["--bind", str(state / "sessions"), "/run/pi-subagent/sessions"],
        ["--ro-bind", str(state / "prompt.md"), "/run/pi-subagent/prompt.md"],
        ["--bind", str(state / "response.md"), "/run/pi-subagent/response.md"],
    ])
    if (not options.no_inherit_resources
            and Path(SHARED_DIRECTORY).is_dir()):
        bwrap.append(["--bind", SHARED_DIRECTORY, SHARED_DIRECTORY])
    # Match the parent's UPKI setup; the host remains the only cache writer.
    upki_config = Path("/etc/upki/config.toml")
    upki_cache = Path("/var/cache/upki")
    if upki_config.is_file():
        with upki_config.open("rb") as stream:
            upki_cache = Path(tomllib.load(stream)["cache-dir"])
    if upki_cache.is_dir():
        bwrap.append(["--ro-bind", str(upki_cache), str(upki_cache)])
    environment = {
        "HOME": str(home),
        "PWD": options.project_path,
        "TMPDIR": "/tmp",
        "PI_SUBAGENT_ROLE": "child",
        "PI_CODING_AGENT_DIR": str(agent_source),
        "PI_CODING_AGENT_SESSION_DIR": "/run/pi-subagent/sessions",
        "PI_SKIP_VERSION_CHECK": "1",
        "NIX_REMOTE": "daemon",
    }
    # The stock parent wrapper mounts a separate, issuance-only endpoint.
    # Do not use the parent session bus or a caller-supplied socket path.
    ticket = Path("/run/pi-subagent/ticket-bus")
    if ticket.is_socket() and ticket.resolve() == ticket:
        bwrap.append(["--ro-bind", str(ticket), str(ticket)])
        environment["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={ticket}"
    if options.codex_host:
        environment[CODEX_SOCKET_ENV] = str(CODEX_SOCKET)
        if options.codex_fast:
            environment[CODEX_FAST_ENV] = options.codex_fast
        bwrap.append(["--ro-bind", str(CODEX_SOCKET), str(CODEX_SOCKET)])
        # stdin is /dev/null in run_child: cover the global route with an
        # empty regular file without reading or modifying the parent default.
        bwrap.append([
            "--ro-bind-data", "0", str(agent_source / "codex-route-default"),
        ])
    for key, value in environment.items():
        bwrap.append(["--setenv", key, value])
    instructions = CHILD_INSTRUCTIONS
    if options.no_inherit_resources:
        instructions += (
            "\nAutomatic extension and skill loading "
            "is disabled for this run.\n"
            "Only the pinned Pueue core and subagent adapter"
            + (" and host Codex provider" if options.codex_host else "")
            + " are explicitly loaded.\n"
        )
    if options.codex_host:
        instructions += (
            "\nHost Codex uses the parent's broker socket, not its login or "
            "route. New sessions use the broker's default routing; resumed "
            "sessions can retain their own route choice.\n"
        )
    if options.context:
        instructions += "\n## Additional context\n\n" + options.context + "\n"
    bwrap.append(["--chdir", options.project_path])
    command = [
        SUBAGENT_RUNNER,
        "/run/pi-subagent/prompt.md",
        "--",
        "--session-dir", "/run/pi-subagent/sessions",
        "--session-id", options.session_id,
        "--name", options.name,
        "--approve",
        "--append-system-prompt", instructions,
    ]
    if options.no_inherit_resources:
        command.extend(["--no-extensions", "--no-skills"])
    # Pi deduplicates discovered and explicit extensions by canonical path.
    names = PINNED_EXTENSIONS + ((CODEX_HOST,) if options.codex_host else ())
    for name in names:
        path = extension_path(agent_source, name)
        command.extend(["--extension", str(path)])
    if options.codex_host:
        command.extend(["--provider", CODEX_HOST])
    command.extend(["--model", options.model, "--thinking", options.thinking])
    bwrap_args = [
        arg for group in bwrap
        for arg in ([group] if isinstance(group, str) else group)
    ]
    return ["bwrap", *bwrap_args, "--", *command]


def run_child(options, state, agent_source):
    os.set_blocking(sys.stdout.fileno(), True)
    with lock(state, "execution.lock"):
        # Pueue captures the runner's output directly for this task.
        returncode = subprocess.run(
            sandbox_command(options, state, agent_source),
            stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT,
        ).returncode
        print(f"Report: {state / 'response.md'}", flush=True)
        if returncode == 0:
            command = [
                "pi-subagent", options.name, options.directory,
                "/path/to/follow-up.md", "--resume",
            ]
            print(f"Resume: {shlex.join(command)}", flush=True)
        return returncode


def parser():
    cli = argparse.ArgumentParser(prog="pi-subagent", description=__doc__)
    cli.add_argument("name", help="Human-readable task label")
    cli.add_argument("directory", metavar="workspace", help="Workspace path")
    cli.add_argument("prompt_file", help="Initial or follow-up prompt file")
    cli.add_argument(
        "--resume", action="store_true",
        help="Read .subagent/resume.json in the workspace",
    )
    cli.add_argument(
        "--profile", help="Named preset configured with /subagents"
    )
    cli.add_argument(
        "-c",
        "--context",
        help="Additional system context, such as a worker role",
    )
    resources = cli.add_mutually_exclusive_group()
    resources.add_argument(
        "--no-inherit-resources", action="store_true", default=None,
        help="Skip extension/skill discovery and the shared workspace mount; "
             "keep Pueue and preset Codex",
    )
    resources.add_argument(
        "--inherit-resources", dest="no_inherit_resources",
        action="store_false",
        help="Override a saved --no-inherit-resources setting",
    )
    internal = cli.add_argument_group("internal arguments")
    internal.add_argument(
        "--run", nargs=3, metavar=("SESSION_ID", "MODEL", "THINKING"),
        help="Internal Pueue worker mode; do not invoke directly",
    )
    internal.add_argument(
        "--codex-handoff", action="store_true", help=argparse.SUPPRESS,
    )
    internal.add_argument(
        "--codex-fast", help=argparse.SUPPRESS,
    )
    return cli


def apply_resume_file(options, path):
    saved = json.loads(path.read_text())
    string_fields = ("session_id", "project_path")
    if (
        not isinstance(saved, dict)
        or not all(isinstance(saved.get(key), str) for key in string_fields)
        or not isinstance(saved.get("no_inherit_resources"), bool)
        or not isinstance(saved.get("context"), (str, type(None)))
    ):
        raise ValueError(f"Invalid subagent resume JSON: {path}")
    if saved["project_path"] != options.project_path:
        raise ValueError(
            f"Resume from the original cwd: {saved['project_path']}"
        )
    if options.context is None:
        options.context = saved.get("context")
    if options.no_inherit_resources is None:
        options.no_inherit_resources = saved["no_inherit_resources"]
    return saved


def main():
    options = parser().parse_args()
    if (options.codex_handoff or options.codex_fast) and not options.run:
        raise ValueError("Codex handoff flags are only for queued workers")
    if options.run and options.resume:
        raise ValueError("--run and --resume cannot be combined")
    os.umask(0o077)
    options.project_path = os.getcwd()
    workspace = Path(options.directory).resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("Supply a workspace directory")
    options.directory = str(workspace)
    project = Path(options.project_path)
    if project in (Path("/"), Path.home()) or any(
        project == Path(prefix) or Path(prefix) in project.parents
        for prefix in (
            "/nix",
            "/run",
            "/tmp",
            "/proc",
            "/dev",
            "/etc",
            "/bin",
            "/usr",
        )
    ):
        raise ValueError("Project path overlaps a sandbox runtime mount")
    if not options.name.strip():
        raise ValueError("Name must not be empty")
    state = workspace / STATE_DIR
    if options.run or options.resume:
        if not stat.S_ISDIR(state.lstat().st_mode):
            raise ValueError(f"{state} must be a directory, not a symlink")
    elif os.path.lexists(state):
        raise ValueError(
            f"{state} already exists; use --resume or another workspace"
        )
    resume_path = state / "resume.json"
    response_path = state / "response.md"
    saved = None
    if options.run:
        options.session_id = options.run[0]
    elif options.resume:
        saved = apply_resume_file(options, resume_path)
        options.session_id = saved["session_id"]
    else:
        options.session_id = str(uuid.uuid4())
    if not re.fullmatch(
        r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", options.session_id
    ):
        raise ValueError("Invalid Pi session ID")
    agent_dir = os.environ.get("PI_CODING_AGENT_DIR")
    if not agent_dir:
        raise ValueError(
            "PI_CODING_AGENT_DIR is required for subagent configuration"
        )
    agent_source = Path(agent_dir).absolute()
    for name in PINNED_EXTENSIONS:
        if not extension_path(agent_source, name).is_file():
            raise ValueError("Run pi-update before launching subagents")
    defaults(options, saved, agent_source)
    validate_codex_handoff(options, agent_source)
    if options.run:
        return run_child(options, state, agent_source)
    prompt = Path(options.prompt_file).read_text()
    if not prompt.strip():
        raise ValueError("Prompt file must not be empty")
    if options.resume and not any(
        (state / "sessions").glob(f"*_{options.session_id}.jsonl")
    ):
        raise ValueError("Saved Pi session not found in this state directory")
    if not options.resume:
        state.mkdir(mode=0o700)
    with (
        lock(state, "control.lock"),
        tempfile.NamedTemporaryFile(
            mode="w", dir=state, prefix=".resume-", delete_on_close=False,
        ) as temporary,
    ):
        ensure_idle(state, options.session_id)
        for entry in ("sessions", "tmp"):
            (state / entry).mkdir(exist_ok=True, mode=0o700)
        (state / "prompt.md").write_text(prompt)
        response_path.unlink(missing_ok=True)
        response_path.touch(exist_ok=False)
        group = subprocess.run(
            ["pueue", "group", "add", "--parallel", "4", "subagent"],
            capture_output=True,
            text=True,
        )
        if group.returncode and "already exists" not in group.stderr:
            raise ValueError(group.stderr.strip())
        command = [
            "pi-subagent",
            options.name,
            options.directory,
            str(state / "prompt.md"),
            "--run", options.session_id, options.model, options.thinking,
        ]
        if options.codex_host:
            command.append("--codex-handoff")
        if options.codex_fast:
            command.append(f"--codex-fast={options.codex_fast}")
        if options.context:
            command.append(f"--context={options.context}")
        if options.no_inherit_resources:
            command.append("--no-inherit-resources")
        label = json.dumps([options.name, str(response_path)])
        result = subprocess.run(
            [
                "pueue",
                "add",
                "--immediate",
                "--group",
                "subagent",
                "--label",
                f"subagent:{options.session_id}:{label}",
                "--working-directory",
                options.project_path,
                "--print-task-id",
                "--escape",
                "--",
                *command,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        task_id = int(result.stdout.strip())
        json.dump({
            "project_path": options.project_path,
            "session_id": options.session_id,
            "task_id": task_id,
            "model": options.model,
            "thinking_level": options.thinking,
            "context": options.context,
            "no_inherit_resources": bool(options.no_inherit_resources),
        }, temporary, indent=2)
        temporary.write("\n")
        temporary.close()
        Path(temporary.name).replace(resume_path)
        name = json.dumps(options.name, ensure_ascii=False)
        print(f"Subagent {name} queued at task {task_id}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"pi-subagent: {error}", file=sys.stderr)
        sys.exit(1)
