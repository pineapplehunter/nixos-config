"""Exercise the updater in disposable homes without updating real packages."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


UPDATER = Path(__file__).resolve().parents[1] / "pi-update.py"
CHECKOUT = "./pi-update/checkout"


class UpdateResources(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.repo = self.root / "source"
        self.repo.mkdir()
        self.agent = self.home / ".pi/agent"
        self.agent.mkdir(parents=True)
        self.settings = self.agent / "settings.json"
        self.installed = self.agent / CHECKOUT
        self.calls = self.root / "calls.jsonl"
        self.fake_command(
            "pi",
            f"with open({str(self.calls)!r}, 'a') as output:\n"
            " output.write(json.dumps([sys.argv[1:], "
            "os.environ['PI_CODING_AGENT_DIR']]) + '\\n')\n"
            "assert sys.argv[1] == 'update'\n"
            "sys.exit(int(os.environ.get('FAKE_PI_EXIT', '0')))\n",
        )
        self.fake_command(
            "npm",
            "assert sys.argv[1] == 'ci'\n"
            "assert Path('package.json').is_file()\n"
            "code = int(os.environ.get('FAKE_INSTALL_EXIT', '0'))\n"
            "if code: sys.exit(code)\n"
            "Path('node_modules').mkdir()\n",
        )
        self.environment = {
            **os.environ, "HOME": str(self.home), "PI_UPDATE_PI": str(self.root / "pi"),
            "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
        }
        (self.repo / "package.json").write_text(
            '{"name":"pi-customizations","pi":{"extensions":["extensions/*.ts"]}}'
        )
        (self.repo / "AGENTS.md").write_text("Shared instructions\n")
        (self.repo / "extensions").mkdir()
        (self.repo / "extensions/tool.ts").write_text("initial\n")
        self.packages(["npm:managed", "npm:filtered"])

    def fake_command(self, name, body):
        command = self.root / name
        command.write_text(
            f"#!{sys.executable}\nimport json, os, sys\nfrom pathlib import Path\n"
            + body
        )
        command.chmod(0o755)

    def packages(self, entries):
        (self.repo / "settings.json").write_text(json.dumps({"packages": entries}))

    def update(self, *arguments, success=True):
        result = subprocess.run(
            [sys.executable, str(UPDATER), *arguments],
            env=self.environment, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def local(self, **kwargs):
        return self.update("--local", str(self.repo), **kwargs)

    def read_settings(self):
        return json.loads(self.settings.read_text())

    def test_manages_packages_without_touching_unrelated_state(self):
        filtered = {"source": "npm:filtered@1.0.0", "skills": []}
        checkout = {"source": str(self.installed), "skills": []}
        self.settings.write_text(json.dumps({
            "theme": "dark", "packages": ["npm:manual", filtered, checkout],
        }))
        auth = self.agent / "auth.json"
        auth.write_text("do not modify")
        old_instructions = self.root / "old-AGENTS.md"
        old_instructions.write_text("old")
        (self.agent / "AGENTS.md").symlink_to(old_instructions)
        self.local()
        self.assertEqual(self.read_settings(), {
            "theme": "dark", "packages": ["npm:manual", filtered, checkout, "npm:managed"],
        })
        self.assertEqual(auth.read_text(), "do not modify")
        self.assertEqual(old_instructions.read_text(), "old")
        self.assertFalse((self.agent / "AGENTS.md").is_symlink())
        self.packages([])
        self.local()
        self.assertEqual(self.read_settings()["packages"], ["npm:manual", filtered, checkout])

    def test_preexisting_manual_declaration_does_not_become_owned(self):
        self.settings.write_text('{"packages":["npm:managed"]}')
        self.local()
        self.packages([])
        self.local()
        self.assertIn("npm:managed", self.read_settings()["packages"])
        self.assertNotIn("npm:filtered", self.read_settings()["packages"])

    def test_local_copies_working_tree_and_uses_canonical_profile(self):
        self.environment["PI_CODING_AGENT_DIR"] = str(self.home / "custom")
        (self.repo / "node_modules").mkdir()
        (self.repo / "node_modules/source-only").touch()
        self.local()
        self.assertEqual(json.loads(self.calls.read_text()), [
            ["update", "--extensions", "--no-approve"], str(self.agent),
        ])
        self.assertFalse((self.home / "custom").exists())
        self.assertTrue((self.repo / "node_modules/source-only").is_file())
        self.assertFalse((self.installed / "node_modules/source-only").exists())
        (self.repo / "extensions/tool.ts").unlink()
        (self.repo / "extensions/new.ts").write_text("uncommitted change\n")
        self.local()
        self.assertFalse((self.installed / "extensions/tool.ts").exists())
        self.assertEqual((self.installed / "extensions/new.ts").read_text(),
                         "uncommitted change\n")
        self.assertEqual(self.read_settings()["packages"].count(CHECKOUT), 1)

    def test_invalid_source_is_not_installed(self):
        (self.repo / "settings.json").write_text('{"defaultModel":"not-managed"}')
        self.local(success=False)
        self.assertFalse(self.installed.exists())

    def test_failed_install_leaves_previous_checkout(self):
        self.local()
        (self.repo / "extensions/tool.ts").write_text("new\n")
        self.environment["FAKE_INSTALL_EXIT"] = "7"
        self.local(success=False)
        self.assertEqual((self.installed / "extensions/tool.ts").read_text(), "initial\n")
        self.assertIn(CHECKOUT, self.read_settings()["packages"])

    def test_external_failure_is_nonzero_and_retryable(self):
        self.environment["FAKE_PI_EXIT"] = "7"
        self.local(success=False)
        self.assertTrue(self.installed.is_dir())
        del self.environment["FAKE_PI_EXIT"]
        self.local()
        self.assertEqual(self.read_settings()["packages"].count("npm:managed"), 1)

    def test_remote_mode_uses_committed_git_checkout(self):
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "add", "."], check=True)
        subprocess.run([
            "git", "-C", str(self.repo), "-c", "user.name=Updater Test",
            "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
            "commit", "-qm", "test fixture",
        ], check=True)
        (self.repo / "extensions/tool.ts").write_text("not committed\n")
        self.update("--repo", self.repo.as_uri())
        self.assertEqual((self.installed / "extensions/tool.ts").read_text(), "initial\n")
        self.assertIn(CHECKOUT, self.read_settings()["packages"])


if __name__ == "__main__":
    unittest.main()
