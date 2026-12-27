"""Run with PI_WRAPPER_TEST_PRIVATE_BUS=1 under dbus-run-session."""

import asyncio
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from dbus_next import NameFlag, RequestNameReply
from dbus_next.aio import MessageBus

WRAPPER = Path(__file__).resolve().parents[1] / "pineapplehunter/wrapper"
sys.path.insert(0, str(WRAPPER))
import github_fetch_daemon as daemon  # noqa: E402


class ActionsPolicy(unittest.TestCase):
    def test_rejected_commands(self) -> None:
        for command in (
            "run list",
            "run list -R a/b",
            "run list --repo a/b --limit 10",
            "run list --repo https://github.com/a/b",
            "run list --repo github.com/a/b",
            "run list --repo a/..",
            "run view --web --repo a/b",
            "run view -w --repo a/b",
            "run view a/b --repo a/b --log",
            "run view 1?x --repo a/b --log",
            "run view --repo a/b 1 --log",
            "run view 1 --repo a/b --log --log-failed",
            "run view 1 --repo a/b --json jobs",
            "run view 1 --repo a/b --job 2",
            "run view 1 --repo a/b --web",
            "run download 1 --repo a/b",
            "run rerun 1 --repo a/b",
            "workflow view ci.yml --repo a/b",
            "workflow disable ci.yml --repo a/b",
            "workflow run --web --repo a/b",
            "workflow run ../ci.yml --repo a/b",
            "workflow run ci.yml --repo a/b --ref main",
            "workflow run ci.yml --repo a/b -f key=value",
        ):
            with self.subTest(command=command):
                self.assertIsNone(daemon.actions_args(command.split()))


class GitHubFetch(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.assertTrue(os.environ.get("PI_WRAPPER_TEST_PRIVATE_BUS"))
        self.temp = tempfile.TemporaryDirectory()
        self.gh = Path(self.temp.name) / "gh"
        self.fake_gh("print(' '.join(sys.argv[1:]))")
        self.bus = await MessageBus().connect()
        self.bus.export(daemon.OBJECT_PATH, daemon.GitHubFetch(str(self.gh)))
        ownership = await self.bus.request_name(
            daemon.BUS_NAME, NameFlag.DO_NOT_QUEUE
        )
        self.assertEqual(ownership, RequestNameReply.PRIMARY_OWNER)

    async def asyncTearDown(self) -> None:
        self.bus.disconnect()
        await self.bus.wait_for_disconnect()
        self.temp.cleanup()

    def fake_gh(self, body: str) -> None:
        self.gh.write_text(
            f"#!{sys.executable}\nimport os, sys\n"
            "assert os.getcwd() == '/' and not sys.stdin.read()\n"
            "assert os.environ['GH_PROMPT_DISABLED'] == '1'\n"
            "assert 'GH_DEBUG' not in os.environ\n"
            "assert 'DEBUG' not in os.environ\n" + body
        )
        self.gh.chmod(0o755)

    async def request(self, command: str) -> list[int | bytes]:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(WRAPPER / "github_fetch_client.py"),
            *command.split(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), 3)
        return [process.returncode, stdout, stderr]

    async def test_roundtrip(self) -> None:
        for command in (
            "run list --repo a/b",
            "run view 1 --repo a/b",
            "run view 1 --repo a/b --log",
            "run view 0001 --repo a/b --log-failed",
            "run view not-an-id --repo a/b --log",
            "run view １２ --repo a/b --log",
            "workflow list --repo a/b",
            "workflow run ci.yml --repo a/b",
            "workflow run ci --repo a/b",
            "workflow run 12 --repo a/b",
            "api repos/a/b --jq .size",
        ):
            with self.subTest(command=command):
                expected = command.replace(" a/b", " github.com/a/b").encode()
                self.assertEqual(await self.request(command),
                                 [0, expected + b"\n", b""])
        self.assertEqual(
            await self.request("run list -R a/b"),
            [1, b"", b"gh: unsupported invocation\n"],
        )

    async def test_stderr(self) -> None:
        workflow = "workflow run ci.yml --repo a/b"
        fetch = "api repos/a/b --jq .size"
        with patch.dict(os.environ, {"GH_DEBUG": "api", "DEBUG": "api"}):
            for command in (workflow, fetch):
                self.fake_gh("print('ok'); print('warning', file=sys.stderr)")
                self.assertEqual(await self.request(command),
                                 [0, b"ok\n", b"warning\n"])
                self.fake_gh("sys.exit('unknown field in response')")
                self.assertEqual(await self.request(command),
                                 [1, b"", b"unknown field in response\n"])

    async def test_output_cap(self) -> None:
        with patch.object(daemon, "MAX_STREAM_BYTES", 64):
            self.fake_gh("sys.stderr.buffer.write(b'x' * 65)")
            self.assertEqual(
                await self.request("workflow run ci.yml --repo a/b"),
                [0, b"", b"x" * 64 + b"\ngh: stderr truncated\n"],
            )
            self.fake_gh("sys.stdout.buffer.write(b'x' * 65)")
            for command in (
                "run view 1 --repo a/b --log",
                "api repos/a/b --jq .size",
            ):
                self.assertEqual(await self.request(command),
                                 [1, b"", b"gh: output too large\n"])


if __name__ == "__main__":
    unittest.main()
