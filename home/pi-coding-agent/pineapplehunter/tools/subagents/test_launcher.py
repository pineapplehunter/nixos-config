"""Offline launcher tests: no Pueue daemon, Pi process or account access."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
from subprocess import CompletedProcess
import sys
import tempfile
import unittest
from unittest.mock import patch


class CodexHandoffTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        home = root / "home"
        self.agent = home / ".pi/agent"
        self.agent.mkdir(parents=True)
        self.workspace = root / "workspace"
        self.workspace.mkdir()
        self.prompt = root / "prompt.md"
        self.prompt.write_text("Synthetic prompt\n")
        self.default = self.agent / "codex-route-default"
        self.default.write_text("work\n")
        self.preset = self.agent / "subagents.json"
        self.preset.write_text(json.dumps({
            "defaultProfile": "host",
            "profiles": {
                "host": {
                    "model": "codex-host/fixture", "thinkingLevel": "high",
                },
                "direct": {
                    "model": "openai-codex/fixture", "thinkingLevel": "off",
                },
            },
        }))
        broker = root / "broker.sock"
        listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(listening.close)
        listening.bind(str(broker))
        self.nix_socket = root / "runtime/pi-nix-daemon/socket"
        self.nix_socket.parent.mkdir(parents=True)
        nix_listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(nix_listener.close)
        nix_listener.bind(str(self.nix_socket))
        self.mountinfo = root / "mountinfo"
        self.mountinfo.touch()
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(home),
            "XDG_RUNTIME_DIR": str(root / "runtime"),
            "PI_CODING_AGENT_DIR": str(self.agent),
            "PI_CODING_AGENT_SESSION_DIR": "/parent/sessions",
            "PI_CODEX_HOST_SOCKET": str(broker),
            "PI_CODEX_HOST_AUTH_FILE": "/not-mounted/host-only.json",
            "PI_CODEX_ROUTE": "work",
            "PI_SESSION_FILE": "/parent/transcript",
            "PI_SESSION_ID": "parent",
            "PI_PROVIDER": "something-else",
            "PI_MODEL": "parent-model",
            "PI_REASONING_LEVEL": "max",
            "CODEX_HOME": "/not-mounted/codex",
        }, clear=True))
        spec = importlib.util.spec_from_file_location(
            "launcher", Path(__file__).with_name("launcher.py"),
        )
        self.launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.launcher)
        self.state = self.workspace / ".subagent"
        self.launcher.CODEX_SOCKET = broker
        self.pinned = tuple(self.launcher.extension_path(self.agent, name)
                            for name in self.launcher.PINNED_EXTENSIONS)
        self.codex_extension = self.launcher.extension_path(
            self.agent, self.launcher.CODEX_HOST,
        )
        for ext in (*self.pinned, self.codex_extension):
            ext.parent.mkdir(parents=True, exist_ok=True)
            ext.touch()
        # Do not inspect the real UPKI config when constructing argv.
        path = self.enterContext(patch.object(
            self.launcher, "Path", side_effect=lambda value: (
                self.mountinfo if value == "/proc/self/mountinfo" else
                root / "no-upki" if str(value) in (
                    "/etc/upki/config.toml", "/var/cache/upki",
                ) else Path(value)
            ),
        ))
        path.home.return_value = home
        self.cli = ["pi-subagent", "fixture", str(self.workspace),
                    str(self.prompt)]
        self.enterContext(patch.object(os, "getcwd", return_value="/project"))
        self.enterContext(patch.object(os, "umask"))

    def options(self, *args):
        options = self.launcher.parser().parse_args([*self.cli[1:], *args])
        options.project_path = "/project"
        options.session_id = "child"
        self.launcher.defaults(options, None, self.agent)
        return options

    def test_child_uses_broker_without_parent_route_or_credentials(self):
        for no_inherit in (False, True):
            with self.subTest(no_inherit=no_inherit):
                options = self.options()
                options.no_inherit_resources = no_inherit
                self.launcher.validate_codex_handoff(options, self.agent)
                args = self.launcher.sandbox_command(
                    options, self.state, self.agent,
                )
                mounts = args[:args.index("--")]
                pi = args[args.index("--") + 1:]
                self.assertIn(("--tmpfs", "/project/.subagent"),
                              zip(mounts, mounts[1:]))
                self.assertIn(("--bind", str(self.state / "response.md"),
                               "/run/pi-subagent/response.md"),
                              zip(mounts, mounts[1:], mounts[2:]))
                broker = str(self.launcher.CODEX_SOCKET)
                bind = mounts.index(broker)
                self.assertEqual(mounts[bind-1:bind+2],
                                 ["--ro-bind", broker, broker])
                mask = mounts.index("--ro-bind-data")
                self.assertEqual(mounts[mask+1:mask+3],
                                 ["0", str(self.default)])
                self.assertEqual(self.default.read_text(), "work\n")
                for key in ("PI_CODEX_HOST_AUTH_FILE", "PI_CODEX_ROUTE",
                            "PI_SESSION_FILE", "PI_SESSION_ID", "PI_MODEL",
                            "CODEX_HOME", "PI_CODEX_HOST_SOCKET"):
                    self.assertIn(("--unsetenv", key), zip(mounts, mounts[1:]))
                setenv = [(a, b) for flag, a, b in
                          zip(mounts, mounts[1:], mounts[2:])
                          if flag == "--setenv"]
                self.assertIn(("PI_CODEX_HOST_SOCKET", broker), setenv)
                self.assertNotIn(self.launcher.CODEX_FAST_ENV,
                                 dict(setenv))
                self.assertFalse(any("/not-mounted/" in arg for arg in args))
                self.assertEqual(no_inherit, "--no-extensions" in pi)
                self.assertEqual(no_inherit, "--no-skills" in pi)
                for ext in (*self.pinned, self.codex_extension):
                    self.assertIn(("--extension", str(ext)), zip(pi, pi[1:]))

    def test_other_preset_does_not_get_socket_or_provider(self):
        options = self.options("--profile", "direct", "--no-inherit-resources")
        fast_env = self.launcher.CODEX_FAST_ENV
        with patch.dict(os.environ, {fast_env: "on"}):
            self.launcher.validate_codex_handoff(options, self.agent)
            args = self.launcher.sandbox_command(
                options, self.state, self.agent,
            )
        self.assertIn(("--unsetenv", fast_env), zip(args, args[1:]))
        self.assertNotIn(("--setenv", fast_env), zip(args, args[1:]))
        self.assertNotIn(str(self.launcher.CODEX_SOCKET), args)
        self.assertNotIn(str(self.codex_extension), args)
        self.assertNotIn(str(self.default), args)
        self.assertIn("openai-codex/fixture", args)

    def test_inherits_writable_shared_directory_unless_opted_out(self):
        shared = self.workspace.parent / "pi-shared"
        shared.mkdir()
        mount = ("--bind", str(shared), str(shared))
        with patch.object(self.launcher, "SHARED_DIRECTORY", str(shared)):
            for flags in ((), ("--no-inherit-resources",)):
                options = self.options(*flags)
                self.launcher.validate_codex_handoff(options, self.agent)
                args = self.launcher.sandbox_command(
                    options, self.state, self.agent,
                )
                self.assertEqual(
                    mount in zip(args, args[1:], args[2:]), not flags,
                )

    def test_rebinds_parent_nix_proxy_at_standard_path(self):
        daemon_dir = str(self.nix_socket.parent)
        options = self.options()
        self.launcher.validate_codex_handoff(options, self.agent)
        self.mountinfo.write_text(f"2 1 0:1 /pi-nix-daemon {daemon_dir} ro\n")
        with (
            patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/not-mounted"}),
            patch.object(self.launcher, "NIX_DAEMON_DIR", daemon_dir),
        ):
            args = self.launcher.sandbox_command(
                options, self.state, self.agent,
            )
        mount = args.index(daemon_dir)
        self.assertEqual(args[mount-1:mount+2],
                         ["--ro-bind", daemon_dir, daemon_dir])

    def test_missing_nix_proxy_prevents_launch(self):
        daemon_dir = self.launcher.NIX_DAEMON_DIR
        self.mountinfo.write_text(f"2 1 0:1 {daemon_dir} {daemon_dir} ro\n")
        self.nix_socket.unlink()
        with self.assertRaisesRegex(ValueError, "Nix proxy socket not found"):
            self.launcher.sandbox_command(
                self.options(), self.state, self.agent,
            )

    def test_unauthorized_and_invalid_socket(self):
        options = self.options()
        broker = self.launcher.CODEX_SOCKET
        for socket_env in ("", str(broker.with_name("other.sock"))):
            with patch.dict(os.environ, {"PI_CODEX_HOST_SOCKET": socket_env}):
                with self.assertRaisesRegex(ValueError, "parent Pi wrapper"):
                    self.launcher.validate_codex_handoff(options, self.agent)
        # A real socket at the target of a symlink is still not acceptable.
        broker.rename(broker.with_name("moved.sock"))
        broker.symlink_to(broker.with_name("moved.sock"))
        with self.assertRaisesRegex(ValueError, "parent Pi wrapper"):
            self.launcher.validate_codex_handoff(options, self.agent)
        broker.unlink()
        broker.touch()
        with self.assertRaisesRegex(ValueError, "parent Pi wrapper"):
            self.launcher.validate_codex_handoff(options, self.agent)

    def test_invalid_layout(self):
        options = self.options()
        options.project_path = str(self.agent.parent)
        with self.assertRaisesRegex(ValueError, "must be separate"):
            self.launcher.validate_codex_handoff(options, self.agent)
        options.project_path = "/project"
        self.default.unlink()
        self.default.symlink_to(self.preset)
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.launcher.validate_codex_handoff(options, self.agent)
        self.default.unlink()
        self.codex_extension.unlink()
        with self.assertRaisesRegex(ValueError, "Run pi-update"):
            self.launcher.validate_codex_handoff(options, self.agent)

    def test_resume_from_workspace_state(self):
        def submit(args, task_id):
            output = io.StringIO()
            with (
                patch.object(sys, "argv", args),
                contextlib.redirect_stdout(output),
                patch.object(self.launcher.subprocess, "run", side_effect=[
                    CompletedProcess([], 0, '{"tasks":{}}', ""),
                    CompletedProcess([], 0, "", ""),
                    CompletedProcess([], 0, str(task_id), ""),
                ]) as pueue,
            ):
                self.assertEqual(self.launcher.main(), 0)
            self.assertEqual(
                output.getvalue(),
                f'Subagent "fixture" queued at task {task_id}\n',
            )
            state = Path(args[2]) / ".subagent"
            saved = json.loads((state / "resume.json").read_text())
            self.assertEqual(saved["task_id"], task_id)
            queued = pueue.call_args.args[0]
            label = queued[queued.index("--label") + 1]
            self.assertEqual(label.split(":", 2)[:2],
                             ["subagent", saved["session_id"]])
            self.assertEqual(json.loads(label.split(":", 2)[2]),
                             ["fixture", str(state / "response.md")])
            return saved, queued

        launch, _ = submit([
            *self.cli, "--profile", "direct", "--context", "Only job A",
            "--no-inherit-resources",
        ], 12)
        state = self.state
        resume_file = state / "resume.json"
        response_file = state / "response.md"
        self.assertEqual((state / "prompt.md").read_text(), "Synthetic prompt\n")
        self.assertEqual(response_file.read_text(), "")
        with (
            patch.object(sys, "argv", self.cli),
            self.assertRaisesRegex(ValueError, r"\.subagent already exists"),
        ):
            self.launcher.main()
        (state / "sessions" / f"test_{launch['session_id']}.jsonl").touch()
        follow_up = self.prompt.with_name("follow-up.md")
        follow_up.write_text("Follow up\n")
        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as missing_args,
        ):
            self.launcher.parser().parse_args([str(follow_up), "--resume"])
        self.assertEqual(missing_args.exception.code, 2)

        argv = [*self.cli[:3], str(follow_up), "--resume"]
        with (
            patch.object(sys, "argv", argv),
            patch.object(os, "getcwd", return_value="/wrong-project"),
            self.assertRaisesRegex(ValueError, "Resume from the original cwd"),
        ):
            self.launcher.main()

        response_file.write_text("Previous report\n")
        resumed, queued = submit(argv, 13)
        self.assertEqual(resumed, {**launch, "task_id": 13})
        self.assertEqual(json.loads(resume_file.read_text()), resumed)
        self.assertEqual(response_file.read_text(), "")
        self.assertEqual((state / "prompt.md").read_text(), "Follow up\n")
        self.assertIn("--context=Only job A", queued)
        self.assertIn("--no-inherit-resources", queued)
        self.assertIn(str(self.workspace), queued)

        replacement = self.workspace.parent / "replacement"
        replacement.mkdir()
        moved = state.rename(replacement / ".subagent")
        overridden, queued = submit([
            *argv[:2], str(replacement), *argv[3:],
            "--inherit-resources", "--context", "Only job B",
        ], 14)
        self.assertEqual(overridden["session_id"], launch["session_id"])
        history = moved / "sessions" / f"test_{launch['session_id']}.jsonl"
        self.assertTrue(history.is_file())
        self.assertFalse(state.exists())
        self.assertFalse(overridden["no_inherit_resources"])
        self.assertEqual(overridden["context"], "Only job B")
        self.assertNotIn("--no-inherit-resources", queued)

    def test_resume_refuses_link_to_state_outside_workspace(self):
        outside = self.workspace.parent / "state"
        outside.mkdir()
        self.state.symlink_to(outside)
        with (
            patch.object(sys, "argv", [*self.cli, "--resume"]),
            self.assertRaisesRegex(ValueError, "must be a directory"),
        ):
            self.launcher.main()

    def test_queued_child_uses_fast_preference_from_launch(self):
        fast_env = self.launcher.CODEX_FAST_ENV
        expiry = "2099-01-01"
        with (
            patch.dict(os.environ, {fast_env: expiry}),
            patch.object(sys, "argv", [*self.cli, "--no-inherit-resources"]),
            contextlib.redirect_stdout(io.StringIO()),
            patch.object(self.launcher.subprocess, "run", side_effect=[
                CompletedProcess([], 0, '{"tasks":{}}', ""),
                CompletedProcess([], 0, "", ""),
                CompletedProcess([], 0, "12", ""),
            ]) as pueue,
        ):
            self.assertEqual(self.launcher.main(), 0)
        queued = pueue.call_args.args[0]
        command = queued[queued.index("--") + 1:]
        with (
            patch.object(sys, "argv", command),
            patch.object(self.launcher, "run_child", return_value=0) as child,
            patch.dict(os.environ, {fast_env: "on"}),
        ):
            self.assertEqual(self.launcher.main(), 0)
            args = self.launcher.sandbox_command(*child.call_args.args)
            self.assertIn(("--setenv", fast_env, expiry),
                          zip(args, args[1:], args[2:]))


if __name__ == "__main__":
    unittest.main()
