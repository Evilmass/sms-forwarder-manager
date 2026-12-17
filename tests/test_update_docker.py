"""Exercise the updater with temporary Git repositories and a fake Docker CLI."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "update-docker.sh"
BASH = os.environ.get("BASH_EXECUTABLE") or shutil.which("bash")


@unittest.skipUnless(BASH and shutil.which("git"), "Bash and Git are required")
class UpdateDockerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sms update test ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.remote = self.root / "remote.git"
        self.source = self.root / "source"
        self.deploy = self.root / "deploy"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "docker-calls.log"
        self.env = {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "DOCKER_CALL_LOG": self.log.as_posix(),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Update Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Update Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
        docker = self.bin / "docker"
        docker.write_text("""#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$DOCKER_CALL_LOG"
case "$*" in
    *'up --help') printf '%s\\n' '--wait --wait-timeout'; exit 0 ;;
    *' build '*) [[ "${FAIL_BUILD:-0}" != 1 ]] ;;
    *' up -d '*) [[ "${FAIL_UP:-0}" != 1 ]] ;;
    *) exit 0 ;;
esac
""", encoding="utf-8", newline="\n")
        docker.chmod(0o755)
        self.git(self.root, "init", "--bare", str(self.remote))
        self.git(self.root, "init", "-b", "deploy-test", str(self.source))
        shutil.copyfile(SCRIPT, self.source / SCRIPT.name)
        (self.source / ".gitignore").write_text(".env\ndata/\nlogs/\n", encoding="utf-8")
        (self.source / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
        (self.source / "version.txt").write_text("old", encoding="utf-8")
        self.git(self.source, "add", ".")
        self.git(self.source, "commit", "-m", "initial")
        self.git(self.source, "remote", "add", "origin", str(self.remote))
        self.git(self.source, "push", "-u", "origin", "deploy-test")
        self.git(self.root, "clone", "--branch", "deploy-test", str(self.remote), str(self.deploy))
        (self.deploy / ".env").write_text("TEST_VALUE=keep-this\n", encoding="utf-8")
        (self.deploy / "data").mkdir()
        (self.deploy / "data" / "keep.txt").write_text("keep-data", encoding="utf-8")
        (self.source / "version.txt").write_text("new", encoding="utf-8")
        self.git(self.source, "commit", "-am", "remote update")
        self.git(self.source, "push")
        self.initial_head = self.git(self.deploy, "rev-parse", "HEAD")

    def git(self, cwd, *args):
        return subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, check=True,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).stdout.strip()

    def run_update(self, *args, **env):
        return subprocess.run(
            [BASH, "--noprofile", "--norc", str(self.deploy / SCRIPT.name), *args],
            cwd=self.root, env={**self.env, **env}, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=30,
        )

    def calls(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def assert_unlocked(self):
        self.assertFalse((self.deploy / ".git" / "update-docker.lock").exists())

    def test_updates_tracked_branch_builds_before_up_and_preserves_data(self):
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.deploy / "version.txt").read_text(), "new")
        self.assertEqual((self.deploy / ".env").read_text(), "TEST_VALUE=keep-this\n")
        self.assertEqual((self.deploy / "data" / "keep.txt").read_text(), "keep-data")
        calls = self.calls()
        build = next(i for i, call in enumerate(calls) if call.endswith("build backend frontend"))
        up = next(i for i, call in enumerate(calls) if call.endswith("up -d --no-build --wait --wait-timeout 180"))
        self.assertLess(build, up)
        self.assertTrue(calls[-1].endswith(" ps"))
        self.assert_unlocked()

    def test_frontend_only_does_not_update_dependencies(self):
        result = self.run_update("--frontend-only")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(any(call.endswith("build frontend") for call in self.calls()))
        self.assertTrue(any(call.endswith("up -d --no-build --no-deps --wait --wait-timeout 180 frontend") for call in self.calls()))
        self.assert_unlocked()

    def test_dirty_worktree_is_preserved(self):
        (self.deploy / "version.txt").write_text("local edits")
        result = self.run_update()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.deploy / "version.txt").read_text(), "local edits")
        self.assertEqual(self.git(self.deploy, "rev-parse", "HEAD"), self.initial_head)
        self.assertFalse(any(" build " in call or " up -d " in call for call in self.calls()))
        self.assert_unlocked()

    def test_diverged_branch_is_not_overwritten(self):
        (self.deploy / "local.txt").write_text("local commit")
        self.git(self.deploy, "add", "local.txt")
        self.git(self.deploy, "commit", "-m", "local change")
        head = self.git(self.deploy, "rev-parse", "HEAD")
        result = self.run_update()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git(self.deploy, "rev-parse", "HEAD"), head)
        self.assertFalse(any(" build " in call for call in self.calls()))
        self.assert_unlocked()

    def test_fetch_failure_does_not_deploy(self):
        self.git(self.deploy, "remote", "set-url", "origin", str(self.root / "missing.git"))
        result = self.run_update()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git(self.deploy, "rev-parse", "HEAD"), self.initial_head)
        self.assertFalse(any(" build " in call or " up -d " in call for call in self.calls()))
        self.assert_unlocked()

    def test_build_failure_keeps_containers_and_same_revision_can_retry(self):
        result = self.run_update(FAIL_BUILD="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(" up -d " in call for call in self.calls()))
        self.assert_unlocked()
        retry = self.run_update()
        self.assertEqual(retry.returncode, 0, retry.stdout + retry.stderr)
        self.assertTrue(any(" up -d " in call for call in self.calls()))
        self.assert_unlocked()

    def test_health_failure_is_not_reported_as_success(self):
        result = self.run_update(FAIL_UP="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("更新完成", result.stdout)
        self.assert_unlocked()

    def test_existing_lock_blocks_overlapping_update(self):
        lock = self.deploy / ".git" / "update-docker.lock"
        lock.mkdir()
        result = self.run_update()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), [])
        self.assertTrue(lock.exists())

    def test_script_can_update_its_own_file(self):
        with (self.source / SCRIPT.name).open("a", encoding="utf-8") as script:
            script.write("\nprintf 'UNEXPECTED_NEW_TAIL'\n")
        self.git(self.source, "commit", "-am", "update updater")
        self.git(self.source, "push")
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("UNEXPECTED_NEW_TAIL", result.stdout)
        self.assert_unlocked()


if __name__ == "__main__":
    unittest.main(verbosity=2)
