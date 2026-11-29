# Shared by job.sh and backup.sh: one lock per task, a log, and an ntfy push on failure.
# The caller sets TASK before sourcing this file.
#
# Absolute paths: launchd and non-interactive SSH do not source .zprofile, so a bare
# `docker` fails with "command not found". DOCKER and CURL can be overridden only so
# tests/test_deploy_job_script.py can drive this against stubs.

APP_DIR="${APP_DIR:-$HOME/apps/papers}"
DOCKER="${DOCKER:-/usr/local/bin/docker}"
CURL="${CURL:-/usr/bin/curl}"
LOG_DIR="$APP_DIR/logs"
LOG="$LOG_DIR/$TASK.log"
LOCK="$LOG_DIR/$TASK.lock"
ENV_FILE="$APP_DIR/.jobs.env"      # NTFY_TOPIC=...  (untracked)
STALE_LOCK_MINUTES=180             # no job here runs for hours; an older lock is a crash's leftover

stamp() { date -u +%FT%TZ; }

read_topic() {
    if [ -f "$ENV_FILE" ]; then
        sed -n 's/^NTFY_TOPIC=//p' "$ENV_FILE" | tr -d "\"' \r"
    fi
}

notify_failure() {
    local topic
    topic=$(read_topic)
    if [ -z "$topic" ]; then
        echo "[$(stamp)] no NTFY_TOPIC in $ENV_FILE; no push sent" >> "$LOG"
        return 0
    fi
    tail -n 20 "$LOG" | "$CURL" -fsS -m 20 \
        -H "Title: papers $TASK failed" -H "Priority: high" -H "Tags: warning" \
        --data-binary @- "https://ntfy.sh/$topic" > /dev/null 2>> "$LOG" \
        || echo "[$(stamp)] ntfy push failed" >> "$LOG"
}

# run_job <command...>: run it once at a time, log it, alert if it fails, exit with its code.
run_job() {
    mkdir -p "$LOG_DIR"
    if [ -d "$LOCK" ] && [ -n "$(find "$LOCK" -maxdepth 0 -mmin +"$STALE_LOCK_MINUTES" 2>/dev/null)" ]; then
        echo "[$(stamp)] removing a lock older than $STALE_LOCK_MINUTES minutes (left by a crash or a reboot)" >> "$LOG"
        rmdir "$LOCK" 2>/dev/null
    fi
    if ! mkdir "$LOCK" 2>/dev/null; then
        echo "[$(stamp)] $TASK already running (lock $LOCK); skipped" >> "$LOG"
        exit 0
    fi
    trap 'rmdir "$LOCK" 2>/dev/null' EXIT

    echo "[$(stamp)] $TASK start: $*" >> "$LOG"
    "$@" >> "$LOG" 2>&1
    local code=$?
    echo "[$(stamp)] $TASK exit $code" >> "$LOG"
    if [ "$code" -ne 0 ]; then
        notify_failure
    fi
    exit "$code"
}
