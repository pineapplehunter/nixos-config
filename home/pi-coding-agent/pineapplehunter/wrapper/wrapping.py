"""Bubblewrap launcher for Pi, including its filtered portal identity."""

import asyncio
import fcntl
import grp
import hashlib
import json
import os
import pwd
import secrets
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
from contextlib import suppress
from pathlib import Path
from typing import BinaryIO, NoReturn
from urllib.parse import unquote

from dbus_next import DBusError, Message, MessageType
from dbus_next.aio import MessageBus

APP_ID = "io.github.pineapplehunter.Pi"
PORTAL = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
MCP_BUS_NAMES = ()  # configured by Home Manager
SHARED_DIRECTORY = "/run/pi-shared"
# Signal that unshare has completed, then wait for slirp before starting Pi.
NETWORK_INIT = """
import os
import socket
import sys

with socket.socket(fileno=int(sys.argv[1])) as control:
    control.sendall(b"1")
    if control.recv(1) != b"1":
        raise SystemExit("Pi network setup was cancelled")
# Bubblewrap needs namespaced capabilities to map the outer uid 0 into
# its own user namespace. It drops them all before starting the agent.
os.execvp("setpriv", ["setpriv", "--ambient-caps=-all", "--inh-caps=-all",
                       "--", *sys.argv[2:]])
"""


def fail(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    raise SystemExit(1)


def project_root() -> Path:
    cwd = Path.cwd()
    for current in (cwd, *cwd.parents):
        marker = current / ".git"
        if marker.is_dir() or marker.is_file():
            return current
    fail("No .git found in the current directory or its parents; use pi @cwd")


def load_project(path: Path) -> tuple[Path, dict[str, tuple[Path, bool]]]:
    path = path.expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"{path} is not a file")
    with path.open("rb") as stream:
        entries = tomllib.load(stream)
    if not entries:
        raise ValueError(f"{path} does not list any directories")
    directories = {}
    for name, value in entries.items():
        # Pi's project trust is keyed by cwd, which is shared across manifests.
        if name in {"", ".", "..", ".pi"} or "/" in name or "\0" in name:
            raise ValueError(f"invalid mount name: {name!r}")
        if not isinstance(value, str):
            raise ValueError(f"{name!r} must be a directory path string")
        source = value.removesuffix(":ro")
        if not source:
            raise ValueError(f"{name!r} has an empty directory path")
        directory = (path.parent / Path(source).expanduser()).resolve()
        if not directory.is_dir():
            raise ValueError(f"{directory} is not a directory")
        directories[name] = (directory, value.endswith(":ro"))
    return path, directories


def git_metadata_dir(root: Path) -> Path | None:
    marker = root / ".git"
    if not marker.is_file():
        return None
    prefix = "gitdir: "
    pointer = marker.read_text().strip()
    if not pointer.startswith(prefix):
        raise RuntimeError(f"Invalid Git pointer: {marker}")
    git_dir = (root / pointer.removeprefix(prefix)).resolve()
    # Linked worktrees share the main checkout's metadata. Submodules and
    # separate Git directories have no commondir file.
    common_file = git_dir / "commondir"
    common_dir = (
        (git_dir / common_file.read_text().strip()).resolve()
        if common_file.is_file() else git_dir
    )
    if not (
        (git_dir / "HEAD").is_file() and (common_dir / "objects").is_dir()
    ):
        raise RuntimeError(f"Invalid Git directory for {marker}")
    return common_dir


def flatten_args(groups: list[str | list[str]]) -> list[str]:
    return [
        arg for group in groups
        for arg in ([group] if isinstance(group, str) else group)
    ]


def add_bind(
    args: list[str | list[str]],
    option: str,
    source: Path | str,
    destination: Path | str,
) -> None:
    args.append([option, str(source), str(destination)])


def prepare_shared_directory(home: Path) -> Path:
    directory = home / ".local/share/pi-shared"
    try:
        directory.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        if not directory.is_dir():
            raise
    else:
        with (directory / "AGENTS.md").open("x", encoding="utf-8") as index:
            index.write(
                "# Common workspace\n\n"
                "Shared docs, source checkouts, and other reusable files.\n"
                "Add, organize, or remove files as needed, and keep this "
                "index up to date.\n\n"
                "No resources listed yet.\n"
            )
    return directory


def add_copy(
    args: list[str | list[str]],
    files: list[BinaryIO],
    source: Path | str,
    destination: Path | str,
) -> None:
    """Copy a file into the private filesystem, without a host bind mount."""
    stream = Path(source).open("rb")
    files.append(stream)
    args.append(["--file", str(stream.fileno()), str(destination)])


def add_etc_snapshots(
    args: list[str | list[str]], files: list[BinaryIO],
) -> Path:
    # Preserve host network/timezone policy as per-launch snapshots.
    for entry in ("/etc/hosts", "/etc/localtime"):
        if Path(entry).is_file():
            add_copy(args, files, entry, entry)
    # Dereference /etc/static symlinks without exposing the whole tree.
    for source in Path("/etc/nix").rglob("*"):
        if source.is_file():
            add_copy(args, files, source, source)
    bundle = "/etc/ssl/certs/ca-certificates.crt"
    if Path(bundle).is_file():
        add_copy(args, files, bundle, bundle)
        for alias in (
            "/etc/ssl/certs/ca-bundle.crt",
            "/etc/pki/tls/certs/ca-bundle.crt",
        ):
            args.append(["--symlink", bundle, alias])

    upki_config = Path("/etc/upki/config.toml")
    upki_cache = Path("/var/cache/upki")
    if upki_config.is_file():
        with upki_config.open("rb") as stream:
            upki_cache = Path(tomllib.load(stream)["cache-dir"])
        add_copy(args, files, upki_config, upki_config)
    return upki_cache


def portal_mount() -> Path | None:
    """Activate the document portal and return its host FUSE mount."""

    async def mount():
        connection = MessageBus()
        try:
            await connection.connect()
            reply = await connection.call(
                Message(
                    destination="org.freedesktop.portal.Documents",
                    path="/org/freedesktop/portal/documents",
                    interface="org.freedesktop.portal.Documents",
                    member="GetMountPoint",
                )
            )
            if reply.message_type == MessageType.ERROR:
                raise DBusError._from_message(reply)
            raw = bytes(reply.body[0]).rstrip(b"\0")
            return Path(os.fsdecode(raw)) / "by-app" / APP_ID
        finally:
            connected = connection.connected
            connection.disconnect()
            if connected:
                await connection.wait_for_disconnect()

    async def run():
        return await asyncio.wait_for(mount(), 5)

    try:
        return asyncio.run(run())
    except (DBusError, OSError, TimeoutError) as error:
        print(
            f"warning: Documents portal unavailable: {error}", file=sys.stderr
        )
        return None


def slirp_failure(message: str, output: BinaryIO) -> RuntimeError:
    output.seek(0)
    details = output.read().decode(errors="replace").rstrip()
    return RuntimeError(f"{message}\n{details}" if details else message)


def start_slirp(
    target_pid: int, output: BinaryIO, api_socket: Path | None = None,
) -> subprocess.Popen:
    api_args = [f"--api-socket={api_socket}"] if api_socket else []
    read_fd, ready_fd = os.pipe()
    network = None
    try:
        network = subprocess.Popen(
            ["setpriv", "--pdeathsig", "TERM", "--", "slirp4netns",
             "--configure", "--disable-host-loopback",
             "--disable-dns", "--enable-sandbox", "--enable-seccomp",
             *api_args, f"--ready-fd={ready_fd}", str(target_pid), "tap0"],
            pass_fds=(ready_fd,), stdin=subprocess.DEVNULL,
            stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
        )
        os.close(ready_fd)
        ready_fd = None
        if (
            select.select([read_fd], [], [], 8)[0]
            and os.read(read_fd, 1) == b"1"
        ):
            return network
    except BaseException:
        stop_process(network)
        raise
    finally:
        os.close(read_fd)
        if ready_fd is not None:
            os.close(ready_fd)
    stop_process(network)
    raise slirp_failure(
        "rootless networking failed; check /dev/net/tun", output
    )


def stop_process(process: subprocess.Popen | None) -> None:
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def preview_address(lock: BinaryIO) -> str:
    # A byte-range lock reserves one loopback IP until this wrapper exits.
    for _ in range(128):
        slot = secrets.randbelow(65536)
        try:
            fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, slot)
        except BlockingIOError:
            continue
        return f"127.77.{slot // 256}.{slot % 256}"
    raise RuntimeError("could not reserve a Pi preview address")


def slirp_command(api_socket: Path, execute: str, **arguments) -> dict:
    request = {"execute": execute, "arguments": arguments}
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as control:
        control.settimeout(1)
        control.connect(str(api_socket))
        control.sendall(json.dumps(request).encode())
        control.shutdown(socket.SHUT_WR)
        with control.makefile("rb") as response:
            reply = json.loads(response.read(1024))
    if "return" not in reply:
        raise ValueError("slirp rejected the request")
    return reply["return"]


def preview_command(
    request: bytes, api_socket: Path, address: str, opened: dict[int, int],
) -> str | dict:
    operation, _, raw = request.partition(b" ")
    if operation == b"status" and not raw:
        return {"ports": [
            {"port": port, "url": f"http://{address}:{port}"}
            for port in sorted(opened)
        ]}
    if operation in (b"open", b"close"):
        port = int(raw) if raw.isdigit() else 0
        if not 1024 <= port <= 65535:
            raise ValueError("Expected a TCP port from 1024 to 65535.")
        if operation == b"open":
            if port not in opened:
                if len(opened) >= 16:
                    raise ValueError("This Pi already has 16 open ports.")
                try:
                    result = slirp_command(
                        api_socket, "add_hostfwd", proto="tcp",
                        host_addr=address, host_port=port, guest_port=port,
                    )
                    opened[port] = result["id"]
                except (OSError, ValueError, KeyError):
                    raise ValueError(
                        f"Could not publish TCP port {port}."
                    ) from None
            return f"http://{address}:{port}"
        if port not in opened:
            return f"TCP port {port} is not open."
        ports = [port]
    elif operation == b"close_all" and not raw:
        ports = sorted(opened)
    else:
        raise ValueError("Unknown port preview request.")

    failed = []
    for port in ports:
        try:
            slirp_command(api_socket, "remove_hostfwd", id=opened[port])
        except (OSError, ValueError):
            failed.append(str(port))
        else:
            del opened[port]
    if failed:
        raise ValueError(f"Could not close TCP ports: {', '.join(failed)}.")
    if not ports:
        return "No ports open."
    return f"Closed TCP ports: {', '.join(map(str, ports))}."


def serve_preview(
    listener: socket.socket,
    api_socket: Path,
    address: str,
    opened: dict[int, int],
) -> None:
    # The sandbox gets only this per-instance broker, not the slirp API.
    client, _ = listener.accept()
    with client, suppress(OSError):
        client.settimeout(1)
        try:
            result = preview_command(client.recv(32), api_socket, address,
                                     opened)
            reply = {"result": result}
        except ValueError as error:
            reply = {"error": str(error)}
        client.sendall(json.dumps(reply).encode())


def wait_networked(
    child, network, output: BinaryIO,
    preview: socket.socket, api_socket: Path, address: str,
) -> int:
    opened: dict[int, int] = {}
    with (
        os.fdopen(os.pidfd_open(child.pid), "rb") as child_fd,
        os.fdopen(os.pidfd_open(network.pid), "rb") as network_fd,
    ):
        while True:
            ready, _, _ = select.select(
                [child_fd, network_fd, preview], [], []
            )
            if child_fd in ready:
                return child.wait()
            if network_fd in ready:
                raise slirp_failure(
                    "rootless networking stopped; restart Pi", output
                )
            serve_preview(preview, api_socket, address, opened)


def bus_socket_path(address: str) -> Path | None:
    """Return the filesystem socket from a D-Bus address, if it has one."""
    for candidate in address.split(";"):
        if not candidate.startswith("unix:"):
            continue
        for option in candidate.removeprefix("unix:").split(","):
            key, separator, value = option.partition("=")
            if separator and key == "path":
                return Path(unquote(value))
    return None


def flatpak_info(instance_id: str) -> bytes:
    return f"""[Application]
name={APP_ID}
runtime=org.freedesktop.Platform/x86_64/24.08
sdk=org.freedesktop.Sdk/x86_64/24.08
command=pi

[Instance]
instance-id={instance_id}

[Context]
shared=network;
""".encode()


def atomic_write(path: Path, data: bytes, mode: int = 0o600) -> None:
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        Path(temporary).unlink(missing_ok=True)
        raise


def write_identity_files(home: Path, directory: Path) -> tuple[str, ...]:
    # The sandbox sees only root and the launching user/group.
    uid, gid = os.getuid(), os.getgid()
    user = pwd.getpwuid(uid)
    group = grp.getgrgid(gid)
    passwd = "root:x:0:0:root:/root:/bin/sh\n" if uid != 0 else ""
    passwd += f"{user.pw_name}:x:{uid}:{gid}::{home}:/bin/sh\n"
    groups = "root:x:0:\n" if gid != 0 else ""
    groups += f"{group.gr_name}:x:{gid}:{user.pw_name}\n"
    generated = {
        "passwd": passwd,
        "group": groups,
        # Host systemd/mDNS NSS modules have no services in the sandbox.
        "nsswitch.conf": (
            "passwd: files\ngroup: files\nshadow: files\n"
            "hosts: files dns\nnetworks: files\n"
            "services: files\nprotocols: files\nrpc: files\n"
        ),
        "host.conf": "multi on\n",
    }
    for name, content in generated.items():
        atomic_write(directory / name, content.encode(), 0o444)
    return tuple(generated)


def read_bwrap_info(
    fd: int, process: subprocess.Popen, timeout: float = 5.0
) -> bytes:
    os.set_blocking(fd, False)
    data = bytearray()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            chunk = os.read(fd, 4096)
            if chunk:
                data.extend(chunk)
                try:
                    json.loads(data)
                    return bytes(data)
                except json.JSONDecodeError:
                    pass
            elif process.poll() is not None:
                break
        except BlockingIOError:
            pass
        if process.poll() is not None and not data:
            break
        time.sleep(0.01)
    raise RuntimeError("did not receive valid Bubblewrap process information")


def protect_host_path(
    bwrap: list[str | list[str]], private: Path, label: str,
) -> None:
    private = private.resolve()
    for arg in bwrap:
        if isinstance(arg, list) and arg[0] in {
            "--ro-bind", "--ro-bind-try", "--bind", "--dev-bind",
        }:
            source = Path(arg[1]).resolve()
            if (source.is_relative_to(private)
                    or private.is_relative_to(source)):
                raise RuntimeError(f"cannot mount {label}")


def protect_ticket_config(bwrap: list[str | list[str]], home: Path) -> None:
    protect_host_path(bwrap, home / ".config/pi-remote",
                      "Pi Remote host configuration")


def parse_wrapper_args(
    arguments: list[str], bwrap: list[str | list[str]]
) -> tuple[bool, bool, Path | None, list[str]]:
    debug = False
    use_cwd = False
    project_file = None
    index = 0
    while index < len(arguments) and arguments[index].startswith("@"):
        argument = arguments[index]
        if argument == "@@":
            index += 1
            break
        if argument == "@debug-shell":
            debug = True
            index += 1
        elif argument == "@cwd":
            use_cwd = True
            index += 1
        elif argument == "@project":
            if index + 1 >= len(arguments):
                fail("@project requires a TOML file")
            if project_file is not None:
                fail("@project can only be used once")
            project_file = Path(arguments[index + 1])
            index += 2
        elif argument == "@dev":
            bwrap.extend([
                ["--dev-bind", "/dev", "/dev"],
                ["--ro-bind", "/sys", "/sys"],
            ])
            index += 1
        elif argument in {"@allow", "@allow-rw"}:
            if index + 1 >= len(arguments):
                fail(f"{argument} requires a path")
            path = Path(arguments[index + 1]).resolve(strict=True)
            option = "--ro-bind" if argument == "@allow" else "--bind"
            add_bind(bwrap, option, path, path)
            index += 2
        else:
            fail(f"error while processing wrapping argument {argument}")
    if use_cwd and project_file is not None:
        fail("@cwd and @project cannot be combined")
    return debug, use_cwd, project_file, arguments[index:]


def main() -> int:
    if os.environ.get("BUBBLEUNWRAP"):
        os.execvp(
            os.environ["EXECUTABLE"], [os.environ["EXECUTABLE"], *sys.argv[1:]]
        )
    executable = os.environ.get("EXECUTABLE")
    if not executable:
        fail("The environment variable EXECUTABLE is not set")
    if not os.environ.get("PI_GIT_CONFIG"):
        fail("PI_GIT_CONFIG is not set")
    runtime_text = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime_text:
        fail("XDG_RUNTIME_DIR is not set")

    home = Path.home()
    runtime = Path(runtime_text)
    nix_proxy_dir = runtime / "pi-nix-daemon"
    nix_proxy_socket = nix_proxy_dir / "socket"
    if not nix_proxy_socket.is_socket():
        fail(
            f"Nix proxy socket not found: {nix_proxy_socket}; "
            "run 'systemctl --user start pi-nix-daemon.socket' on the host"
        )
    extra_binds: list[str | list[str]] = []
    debug, use_cwd, project_file, arguments = parse_wrapper_args(
        sys.argv[1:], extra_binds
    )
    agent_dir = home / ".pi/agent"
    session_dir = agent_dir / "sessions"
    cwd = Path.cwd()
    root = None
    workspace: list[str | list[str]] = []
    if project_file is None:
        root = cwd if use_cwd else project_root()
        add_bind(workspace, "--bind", root, root)
        tmp_key = hashlib.sha256(os.fsencode(root)).hexdigest()
    else:
        try:
            project_file, directories = load_project(project_file)
        except (OSError, ValueError, RuntimeError) as error:
            fail(f"@project: {error}")
        cwd = Path("/project")
        workspace.extend([["--dir", str(cwd)], ["--chdir", str(cwd)]])
        for name, (directory, ro) in directories.items():
            option = "--ro-bind" if ro else "--bind"
            add_bind(workspace, option, directory, cwd / name)
        digest = hashlib.sha256(os.fsencode(project_file)).hexdigest()
        session_dir = agent_dir / "project-sessions" / digest
        tmp_key = f"project-{digest}"

    has_wayland_clipboard = bool(os.environ.get("WAYLAND_DISPLAY"))
    (home / ".pi").mkdir(parents=True, exist_ok=True)
    (home / ".cache/nix").mkdir(parents=True, exist_ok=True)

    instance_id = "pi-" + secrets.token_hex(16)
    instance_dir = runtime / ".flatpak" / instance_id
    instance_dir.mkdir(parents=True, mode=0o700)
    os.chmod(instance_dir, 0o700)
    metadata = flatpak_info(instance_id)
    metadata_path = instance_dir / "info"
    atomic_write(metadata_path, metadata, 0o400)
    atomic_write(instance_dir / "pid", f"{os.getpid()}\n".encode())

    proxy_dir = runtime / "pi-dbus-proxy"
    proxy_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(proxy_dir, 0o700)
    proxy_socket = proxy_dir / f"session-{os.getpid()}-{secrets.token_hex(8)}"
    ticket_socket = proxy_socket.with_suffix(".ticket")
    host_bus = os.environ.get(
        "DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus"
    )
    host_bus_socket = bus_socket_path(host_bus)
    if host_bus_socket is not None and not host_bus_socket.is_socket():
        fail(f"Session bus socket not found: {host_bus_socket}")
    lifetime_parent, lifetime_child = socket.socketpair()
    proxy_binary = shutil.which("xdg-dbus-proxy")
    if proxy_binary is None:
        fail("xdg-dbus-proxy not found")
    proxy_bwrap: list[str | list[str]] = [
        "--unshare-all",
        "--share-net",
        "--die-with-parent",
        ["--cap-drop", "ALL"],
        ["--dev", "/dev"],
        ["--proc", "/proc"],
        ["--ro-bind", "/nix/store", "/nix/store"],
        ["--dir", str(runtime)],
    ]
    if host_bus_socket is not None:
        add_bind(proxy_bwrap, "--ro-bind", host_bus_socket, host_bus_socket)
    proxy_bwrap.extend([
        ["--bind", str(proxy_dir), str(proxy_dir)],
        ["--ro-bind", str(metadata_path), "/.flatpak-info"],
        "--clearenv",
        ["--setenv", "XDG_RUNTIME_DIR", str(runtime)],
    ])
    proxy_command = [
        proxy_binary, host_bus, str(proxy_socket),
        f"--fd={lifetime_child.fileno()}",
        "--filter",
        "--call=io.github.pineapplehunter.LocalClipboard1=io.github.pineapplehunter.LocalClipboard1.Copy@/io/github/pineapplehunter/LocalClipboard1",  # noqa: E501
        "--call=io.github.pineapplehunter.GitSign1=io.github.pineapplehunter.GitSign1.SignCommit@/io/github/pineapplehunter/GitSign1",  # noqa: E501
    ]
    if os.environ.get("PI_GITHUB_FETCH_ENABLED") == "1":
        proxy_command.append(
            "--call=io.github.pineapplehunter.GitHubFetch1=io.github.pineapplehunter.GitHubFetch1.Run@/io/github/pineapplehunter/GitHubFetch1"  # noqa: E501
        )
    ticket = "io.github.pineapplehunter.PiRemoteTicket1"
    ticket_rules = [
        f"--call={ticket}={ticket}.{method}@/io/github/pineapplehunter/PiRemoteTicket1"  # noqa: E501
        for method in ("RequestTicket", "GetWebSocketURL")
    ]
    proxy_command.extend(ticket_rules)
    proxy_command.extend(
        f"--call={name}=io.github.pineapplehunter.Mcp1.{method}@/io/github/pineapplehunter/Mcp1"  # noqa: E501
        for name in MCP_BUS_NAMES
        for method in ["Open", "Send", "Receive", "Close"]
    )
    proxy_command.extend([
        f"--call={PORTAL}=org.freedesktop.portal.FileChooser.OpenFile@{PORTAL_PATH}",  # noqa: E501
        f"--call={PORTAL}=org.freedesktop.portal.Request.Close@{PORTAL_PATH}/request/*",  # noqa: E501
        f"--broadcast={PORTAL}=org.freedesktop.portal.Request.Response@{PORTAL_PATH}/request/*",  # noqa: E501
    ])
    # A second listener, not a chain: each address/path pair has its own
    # policy. Workers never receive the broader parent listener.
    proxy_command.extend([host_bus, str(ticket_socket), "--filter",
                          *ticket_rules])
    proxy = subprocess.Popen(
        ["bwrap", *flatten_args(proxy_bwrap), "--", *proxy_command],
        pass_fds=(lifetime_child.fileno(),),
    )
    lifetime_child.close()
    child: subprocess.Popen | None = None
    network: subprocess.Popen | None = None
    network_output: BinaryIO | None = None
    preview: socket.socket | None = None
    preview_lock: BinaryIO | None = None
    sandbox_files: list[BinaryIO] = []

    def cleanup() -> None:
        for stream in sandbox_files:
            stream.close()
        stop_process(network)
        if preview is not None:
            preview.close()
        if preview_lock is not None:
            preview_lock.close()
        if network_output is not None:
            network_output.close()
        stop_process(child)
        lifetime_parent.close()
        stop_process(proxy)
        proxy_socket.unlink(missing_ok=True)
        ticket_socket.unlink(missing_ok=True)
        shutil.rmtree(instance_dir, ignore_errors=True)

    def forward(signum, _frame) -> None:
        if child is not None and child.poll() is None:
            child.send_signal(signum)

    for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, forward)

    try:
        lifetime_parent.settimeout(5)
        if lifetime_parent.recv(1) != b"x":
            fail("Failed to synchronize with the D-Bus proxy")
        lifetime_parent.settimeout(None)
        deadline = time.monotonic() + 5
        while not (proxy_socket.is_socket() and ticket_socket.is_socket()):
            if proxy.poll() is not None:
                fail("Failed to start the D-Bus proxy")
            if time.monotonic() >= deadline:
                fail("Timed out waiting for the D-Bus proxy")
            time.sleep(0.01)

        identity_files = write_identity_files(home, instance_dir)

        bwrap: list[str | list[str]] = [
            "--unshare-all",
            "--die-with-parent",
            ["--cap-drop", "ALL"],
            ["--uid", str(os.getuid())],
            ["--gid", str(os.getgid())],
            # Share the private namespace prepared by NETWORK_INIT.
            "--share-net",
            ["--dev", "/dev"],
            ["--proc", "/proc"],
            ["--tmpfs", "/nix"],
            ["--ro-bind", "/nix/store", "/nix/store"],
            ["--tmpfs", str(home)],
            ["--tmpfs", "/etc"],
            ["--tmpfs", "/run"],
            ["--dir", "/run/user"],
            ["--dir", str(runtime)],
            # Bind the directory so socket recreation is visible to clients.
            ["--ro-bind", str(nix_proxy_dir), "/nix/var/nix/daemon-socket"],
            # A writable state directory makes Nix auto-select a local store.
            ["--remount-ro", "/nix"],
            ["--ro-bind", str(proxy_socket), str(runtime / "bus")],
            ["--ro-bind", str(ticket_socket), "/run/pi-subagent/ticket-bus"],
            ["--ro-bind", str(metadata_path), "/.flatpak-info"],
            ["--tmpfs", "/var"],
            ["--bind", str(home / ".pi"), str(home / ".pi")],
            ["--bind", str(home / ".cache/nix"), str(home / ".cache/nix")],
            *workspace,
            "--clearenv",
        ]
        codex_host = os.environ.get("PI_CODEX_HOST_ENABLED") == "1"
        if codex_host:
            broker_dir = runtime / "pi-codex-host"
            if broker_dir.is_dir():
                add_bind(bwrap, "--ro-bind", broker_dir, "/run/pi-codex-host")
            # A missing socket must not reactivate sandbox image OAuth.
            bwrap.append([
                "--setenv", "PI_CODEX_HOST_SOCKET",
                "/run/pi-codex-host/broker.sock",
            ])
        # No SSH keys or agent socket are mounted; the host selects its own
        # signing key through filtered D-Bus.
        if has_wayland_clipboard:
            # Pi uses WAYLAND_DISPLAY only to select its wl-copy backend. The
            # compatibility client talks to the host broker, not to Wayland.
            bwrap.append(["--setenv", "WAYLAND_DISPLAY", "pi-clipboard"])
        documents = portal_mount()
        if documents is not None and documents.is_dir():
            bwrap.extend([
                ["--dir", "/run/flatpak"],
                ["--ro-bind", str(documents), "/run/flatpak/doc"],
                ["--bind", str(documents), "/run/flatpak/doc-rw"],
                ["--symlink", "/run/flatpak/doc", str(runtime / "doc")],
            ])
        environment = {
            "LANG": "C",
            "HOME": str(home),
            "PWD": str(cwd),
            "XDG_RUNTIME_DIR": str(runtime),
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus",
            "PI_CODING_AGENT_DIR": str(agent_dir),
            "PI_CODING_AGENT_SESSION_DIR": str(session_dir),
            "GIT_CONFIG_GLOBAL": os.environ["PI_GIT_CONFIG"],
            "GIT_CONFIG_NOSYSTEM": "1",
            "EDITOR": "hx",
        }
        for key, value in environment.items():
            bwrap.append(["--setenv", key, value])
        for name in identity_files:
            add_copy(bwrap, sandbox_files, instance_dir / name, f"/etc/{name}")
        upki_cache = add_etc_snapshots(bwrap, sandbox_files)
        resolver = instance_dir / "resolv.conf"
        # Do not forward DNS via a potentially loopback-only host resolver.
        atomic_write(
            resolver, b"nameserver 9.9.9.9\nnameserver 1.1.1.1\n", 0o444
        )
        add_copy(bwrap, sandbox_files, resolver, "/etc/resolv.conf")

        for entry in ("/bin/sh", "/usr/bin/env"):
            bwrap.append(["--ro-bind-try", entry, entry])

        sandbox_path = os.environ.get("PI_SANDBOX_PATH")
        if not sandbox_path:
            raise RuntimeError("PI_SANDBOX_PATH is not set")
        for entry in sandbox_path.split(os.pathsep):
            path = Path(entry)
            if not path.is_absolute() or not path.is_dir():
                raise RuntimeError(f"Invalid sandbox PATH entry: {entry}")
        bwrap.append(["--setenv", "PATH", sandbox_path])

        if root is not None:
            metadata_dir = git_metadata_dir(root)
            if metadata_dir and not metadata_dir.is_relative_to(root):
                add_bind(bwrap, "--bind", metadata_dir, metadata_dir)

        sandbox_tmp = home / ".local/share/pi-tmp" / tmp_key
        sandbox_tmp.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(sandbox_tmp, 0o700)
        add_bind(bwrap, "--bind", sandbox_tmp, sandbox_tmp)
        add_bind(bwrap, "--bind", sandbox_tmp, "/tmp")
        bwrap.append(["--setenv", "PI_WRAPPER_TMP", str(sandbox_tmp)])
        # Mount after /tmp so a custom cache path there is not hidden.
        if upki_cache.is_dir():
            add_bind(bwrap, "--ro-bind", upki_cache, upki_cache)
        bwrap.extend(extra_binds)
        add_bind(bwrap, "--bind", prepare_shared_directory(home),
                 SHARED_DIRECTORY)
        protect_ticket_config(bwrap, home)
        api_socket = instance_dir / "slirp.sock"
        protect_host_path(bwrap, api_socket, "Pi preview control socket")
        preview_lock = (runtime / "pi-preview.lock").open("a+b")
        address = preview_address(preview_lock)
        preview_socket = instance_dir / "preview.sock"
        preview = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        preview.bind(str(preview_socket))
        preview.listen(8)
        add_bind(bwrap, "--ro-bind", preview_socket, "/run/pi-preview.sock")
        info_read, info_write = os.pipe()
        block_read, block_write = os.pipe()
        bwrap.extend([
            ["--info-fd", str(info_write)],
            ["--block-fd", str(block_read)],
        ])
        command = os.environ.get("SHELL", "/bin/sh") if debug else executable
        control, setup = socket.socketpair()
        with control, setup:
            child = subprocess.Popen(
                ["unshare", "--map-root-user", "--net", "--keep-caps",
                 "--", sys.executable, "-c", NETWORK_INIT, str(setup.fileno()),
                 "bwrap", *flatten_args(bwrap), "--", command, *arguments],
                pass_fds=(
                    setup.fileno(), info_write, block_read,
                    *(stream.fileno() for stream in sandbox_files),
                ),
            )
            setup.close()
            for stream in sandbox_files:
                stream.close()
            os.close(info_write)
            os.close(block_read)
            control.settimeout(5)
            if control.recv(1) != b"1":
                raise RuntimeError("could not create the network namespace")
            # Capture output without a pipe that could fill and block slirp.
            network_output = tempfile.TemporaryFile()
            network = start_slirp(child.pid, network_output, api_socket)
            control.sendall(b"1")
        info = read_bwrap_info(info_read, child)
        os.close(info_read)
        parsed = json.loads(info)
        if (
            not isinstance(parsed.get("child-pid"), int)
            or parsed["child-pid"] <= 0
        ):
            raise RuntimeError("Bubblewrap did not report a child PID")
        atomic_write(instance_dir / "bwrapinfo.json", info)
        os.write(block_write, b"1")
        os.close(block_write)
        return wait_networked(child, network, network_output,
                              preview, api_socket, address)
    except (
        OSError, RuntimeError, ValueError, subprocess.SubprocessError
    ) as error:
        print(f"bubble-wrapper: {error}", file=sys.stderr)
        return 1
    finally:
        cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
