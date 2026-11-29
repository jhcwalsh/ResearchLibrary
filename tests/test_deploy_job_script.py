"""Tests for deploy/job.sh, the wrapper the Mini's LaunchAgents run.

The script is driven under bash with stub `docker` and `curl` programs that record
how they were called. Skipped where there is no usable bash (plain Windows).
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent
SCRIPT = REPO / "deploy" / "job.sh"


def _bash() -> str | None:
    git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
    if git_bash.exists():
        return str(git_bash)
    found = shutil.which("bash")
    # Windows' own bash.exe starts WSL, which sees a different filesystem.
    if found and "system32" not in found.lower() and "windowsapps" not in found.lower():
        return found
    return None


BASH = _bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")

STUB = """#!/bin/bash
echo "$@" >> "{record}"
cat > /dev/null 2>&1 < /dev/stdin || true
exit {code}
"""


def _setup(tmp_path, docker_exit=0, topic=None):
    app = tmp_path / "papers"
    (app / "logs").mkdir(parents=True)
    for name, code in (("docker", docker_exit), ("curl", 0)):
        stub = tmp_path / name
        stub.write_text(STUB.format(record=(tmp_path / f"{name}.calls").as_posix(), code=code),
                        encoding="utf-8", newline="\n")
        stub.chmod(0o755)
    if topic:
        (app / ".jobs.env").write_text(f"NTFY_TOPIC={topic}\n", encoding="utf-8", newline="\n")
    return app


def _run(tmp_path, app):
    env = {**os.environ, "APP_DIR": app.as_posix(), "DOCKER": (tmp_path / "docker").as_posix(),
           "CURL": (tmp_path / "curl").as_posix()}
    return subprocess.run([BASH, SCRIPT.as_posix(), "daily", "nightly", "--dry-run"], env=env,
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)


def _calls(tmp_path, name):
    f = tmp_path / f"{name}.calls"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def test_a_clean_run_calls_the_container_and_stays_quiet(tmp_path):
    app = _setup(tmp_path, topic="abc")
    done = _run(tmp_path, app)
    assert done.returncode == 0, done.stderr
    assert _calls(tmp_path, "docker").strip() == "exec papers research-admin nightly --dry-run"
    assert _calls(tmp_path, "curl") == ""
    assert (app / "logs" / "daily.log").exists() and not (app / "logs" / "daily.lock").exists()


def test_a_failed_run_pushes_an_alert_and_keeps_the_exit_code(tmp_path):
    app = _setup(tmp_path, docker_exit=3, topic="abc")
    done = _run(tmp_path, app)
    assert done.returncode == 3
    sent = _calls(tmp_path, "curl")
    assert "ntfy.sh/abc" in sent and "papers daily failed" in sent
    assert not (app / "logs" / "daily.lock").exists()


def test_a_failed_run_without_a_topic_says_no_push_was_sent(tmp_path):
    app = _setup(tmp_path, docker_exit=3)
    done = _run(tmp_path, app)
    assert done.returncode == 3 and _calls(tmp_path, "curl") == ""
    assert "no push sent" in (app / "logs" / "daily.log").read_text(encoding="utf-8")


def test_a_run_already_in_progress_is_left_alone(tmp_path):
    app = _setup(tmp_path, topic="abc")
    (app / "logs" / "daily.lock").mkdir()
    done = _run(tmp_path, app)
    assert done.returncode == 0 and _calls(tmp_path, "docker") == ""
    assert "already running" in (app / "logs" / "daily.log").read_text(encoding="utf-8")


def test_a_lock_left_by_a_crash_does_not_block_the_job_for_ever(tmp_path):
    app = _setup(tmp_path, topic="abc")
    lock = app / "logs" / "daily.lock"
    lock.mkdir()
    old = time.time() - 4 * 3600
    os.utime(lock, (old, old))
    done = _run(tmp_path, app)
    assert done.returncode == 0, done.stderr
    assert _calls(tmp_path, "docker").strip() == "exec papers research-admin nightly --dry-run"
    assert not lock.exists()


def _run_backup(tmp_path, app):
    stub = tmp_path / "rsync"
    stub.write_text(STUB.format(record=(tmp_path / "rsync.calls").as_posix(), code=0), encoding="utf-8", newline="\n")
    stub.chmod(0o755)
    env = {**os.environ, "APP_DIR": app.as_posix(), "CURL": (tmp_path / "curl").as_posix(),
           "RSYNC": stub.as_posix(), "DEST": (tmp_path / "backup").as_posix()}
    return subprocess.run([BASH, (REPO / "deploy" / "backup.sh").as_posix()], env=env,
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)


def test_backup_mirrors_the_cache_when_the_ledger_is_there(tmp_path):
    app = _setup(tmp_path, topic="abc")
    (app / "cache" / "discovery").mkdir(parents=True)
    (app / "cache" / "discovery" / "seen.json").write_text("{}", encoding="utf-8")
    done = _run_backup(tmp_path, app)
    assert done.returncode == 0, done.stderr
    assert "--delete" in _calls(tmp_path, "rsync") and _calls(tmp_path, "curl") == ""


def test_backup_refuses_to_mirror_an_emptied_cache_over_the_last_good_copy(tmp_path):
    app = _setup(tmp_path, topic="abc")
    (app / "cache").mkdir()
    done = _run_backup(tmp_path, app)
    assert done.returncode != 0
    assert _calls(tmp_path, "rsync") == "", "an empty cache must never be mirrored with --delete"
    assert "papers backup failed" in _calls(tmp_path, "curl")


def test_the_container_checks_sign_in_unless_someone_turns_it_off_on_purpose():
    compose = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    assert "AUTH_MODE: cloudflare" in compose
