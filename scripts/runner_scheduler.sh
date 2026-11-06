#!/usr/bin/env bash
#
# GitHub Actions self-hosted runner window scheduler.
#
# Starts the runner inside tmux at WINDOW_START (UTC), keeps it alive through
# WINDOW_END, and stops it only after any in-progress job has finished.
#
# This host has no working cron/systemd, so the scheduler itself runs in a
# persistent tmux session. It is idempotent and safe to restart.
#
# Usage:
#   scripts/runner_scheduler.sh daemon        # start scheduler in tmux (persistent)
#   scripts/runner_scheduler.sh stop-daemon   # gracefully stop scheduler
#   scripts/runner_scheduler.sh status        # show runner/scheduler/window state
#   scripts/runner_scheduler.sh start         # manual override: start runner now
#   scripts/runner_scheduler.sh stop          # manual override: stop runner now
#   scripts/runner_scheduler.sh run           # foreground scheduler loop
#   scripts/runner_scheduler.sh run-runner    # foreground runner (used internally)
#
# Config (env vars):
#   WINDOW_START=05:30  WINDOW_END=07:30   UTC, must be same day, end > start
#   ENFORCE_WINDOW=1   stop runner found running outside the window
#   POLL_INTERVAL=30   seconds between runner health checks during window
#   BUSY_POLL_INTERVAL=15  seconds between busy checks while waiting to stop
#   SLEEP_CHUNK=10     max seconds per sleep slice outside the window
#   RUNNER_SESSION=gh-runner             tmux session for runner
#   SCHEDULER_SESSION=gh-runner-scheduler tmux session for scheduler
#   RUNNER_DIR=...      actions-runner directory
#   LOG_DIR=...         log directory (default: <repo>/logs)
#
set -u -o pipefail

REPO_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SELF="$(readlink -f "${BASH_SOURCE[0]}")"

RUNNER_DIR="${RUNNER_DIR:-$REPO_ROOT/actions-runner}"
RUNNER_SESSION="${RUNNER_SESSION:-gh-runner}"
SCHEDULER_SESSION="${SCHEDULER_SESSION:-gh-scheduler}"
WINDOW_START="${WINDOW_START:-05:30}"
WINDOW_END="${WINDOW_END:-07:30}"
POLL_INTERVAL="${POLL_INTERVAL:-30}"
BUSY_POLL_INTERVAL="${BUSY_POLL_INTERVAL:-15}"
SLEEP_CHUNK="${SLEEP_CHUNK:-10}"
ENFORCE_WINDOW="${ENFORCE_WINDOW:-1}"
LOG_DIR="${LOG_DIR:-$REPO_ROOT/logs}"
SCHEDULER_LOG="${SCHEDULER_LOG:-$LOG_DIR/runner-scheduler.log}"
RUNNER_LOG="${RUNNER_LOG:-$LOG_DIR/runner.log}"
LOCK_FILE="${LOCK_FILE:-$LOG_DIR/runner-scheduler.lock}"
MAX_LOG_BYTES="${MAX_LOG_BYTES:-10485760}"   # 10 MiB

export TZ=UTC
mkdir -p "$LOG_DIR"

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
log() {
  local line
  line="$(date -u '+%Y-%m-%dT%H:%M:%SZ') $*"
  printf '%s\n' "$line" >>"$SCHEDULER_LOG"
  printf '%s\n' "$line"
}

now() { date -u +%s; }
time_today() { date -u -d "today $1" +%s; }
time_tomorrow() { date -u -d "tomorrow $1" +%s; }
fmt_ts() { date -u -d "@$1" '+%Y-%m-%d %H:%M:%S UTC'; }

# Exact tmux session checks. Never rely on tmux's name matching, which can
# surprise us when one session name is a prefix of another.
session_exists() {
  tmux list-sessions -F '#{session_name}' 2>/dev/null | grep -Fxq -- "$1"
}

kill_session() {
  if session_exists "$1"; then
    tmux kill-session -t "=$1" 2>/dev/null || true
  fi
}

validate_window() {
  local s e
  [[ "$WINDOW_START" =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]] || {
    log "ERROR: WINDOW_START must be HH:MM UTC, got '$WINDOW_START'"
    exit 2
  }
  [[ "$WINDOW_END" =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]] || {
    log "ERROR: WINDOW_END must be HH:MM UTC, got '$WINDOW_END'"
    exit 2
  }
  s="$(time_today "$WINDOW_START")"
  e="$(time_today "$WINDOW_END")"
  if [ "$e" -le "$s" ]; then
    log "ERROR: WINDOW_END ($WINDOW_END) must be after WINDOW_START ($WINDOW_START) on the same UTC day"
    exit 2
  fi
}

rotate_log() {
  local f="$1"
  [ -f "$f" ] || return 0
  local size
  size="$(stat -c %s "$f" 2>/dev/null || echo 0)"
  if [ "$size" -gt "$MAX_LOG_BYTES" ]; then
    mv -f "$f" "$f.1"
  fi
}

# ---------------------------------------------------------------------------
# runner process detection
# ---------------------------------------------------------------------------
listener_pids() {
  pgrep -f -- "${RUNNER_DIR}/bin/Runner.Listener run" 2>/dev/null || true
}

runner_pid() {
  listener_pids | head -n1
}

is_runner_running() {
  [ -n "$(runner_pid)" ]
}

# A job is in progress when Runner.Listener has a Runner.Worker child.
# Match by process name (comm), not full cmdline, so unrelated shells that
# merely mention the path are not mistaken for an active job.
is_busy() {
  local lp
  lp="$(runner_pid)"
  [ -z "$lp" ] && return 1
  if pgrep -P "$lp" -x 'Runner.Worker' >/dev/null 2>&1; then
    return 0
  fi
  if pgrep -x 'Runner.Worker' >/dev/null 2>&1; then
    return 0
  fi
  return 1
}

wait_until_idle() {
  while is_busy; do
    sleep "$BUSY_POLL_INTERVAL"
  done
}

# ---------------------------------------------------------------------------
# runner lifecycle
# ---------------------------------------------------------------------------
run_runner() {
  cd "$RUNNER_DIR" || { log "ERROR: runner directory not found: $RUNNER_DIR"; exit 1; }
  export RUNNER_ALLOW_RUNASROOT=1
  if [ -f "$RUNNER_DIR/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$RUNNER_DIR/.env"
    set +a
  fi
  if [ -f "$RUNNER_DIR/.path" ]; then
    local rpath
    rpath="$(cat "$RUNNER_DIR/.path")"
    [ -n "$rpath" ] && export PATH="$rpath:$PATH"
  fi
  rotate_log "$RUNNER_LOG"
  log "runner process starting (log: $RUNNER_LOG)"
  exec ./run.sh >>"$RUNNER_LOG" 2>&1
}

start_runner() {
  if is_runner_running; then
    log "runner already running (pid $(runner_pid))"
    return 0
  fi
  if session_exists "$RUNNER_SESSION"; then
    log "removing stale tmux session '$RUNNER_SESSION'"
    kill_session "$RUNNER_SESSION"
  fi
  log "starting runner in tmux session '$RUNNER_SESSION'"
  # tmux panes do not inherit the caller's environment, so pass config explicitly.
  tmux new-session -d -s "$RUNNER_SESSION" -c "$RUNNER_DIR" \
    env TZ=UTC \
        RUNNER_DIR="$RUNNER_DIR" \
        LOG_DIR="$LOG_DIR" \
        SCHEDULER_LOG="$SCHEDULER_LOG" \
        RUNNER_LOG="$RUNNER_LOG" \
        MAX_LOG_BYTES="$MAX_LOG_BYTES" \
    "$SELF" run-runner
  local i
  for i in $(seq 1 90); do
    if is_runner_running; then
      log "runner online (pid $(runner_pid))"
      return 0
    fi
    sleep 1
  done
  log "ERROR: runner did not come online within 90s (see $RUNNER_LOG)"
  return 1
}

cleanup_session() {
  kill_session "$RUNNER_SESSION"
}

stop_runner() {
  local lps lp i
  lps="$(listener_pids)"
  if [ -z "$lps" ]; then
    log "runner is not running"
    cleanup_session
    return 0
  fi

  if is_busy; then
    log "runner is processing a job; waiting for it to finish before stopping"
    wait_until_idle
    log "job finished"
  fi

  # Settle check: catch a job that was assigned just after the busy check.
  sleep 5
  if is_busy; then
    log "a job started during shutdown check; waiting for it to finish"
    wait_until_idle
    log "job finished"
  fi

  log "stopping runner (pid(s): $(echo $lps | tr '\n' ' '))"
  for lp in $lps; do
    kill -TERM "$lp" 2>/dev/null || true
  done
  for i in $(seq 1 60); do
    is_runner_running || break
    sleep 1
  done
  if is_runner_running; then
    log "runner did not exit after SIGTERM; sending SIGKILL"
    pkill -KILL -f -- "${RUNNER_DIR}/bin/Runner.Listener run" 2>/dev/null || true
    sleep 2
  fi
  cleanup_session
  log "runner stopped"
}

# ---------------------------------------------------------------------------
# scheduler loop
# ---------------------------------------------------------------------------
sleep_until() {
  local target="$1" t remain
  while :; do
    t="$(now)"
    [ "$t" -ge "$target" ] && break
    if [ "$ENFORCE_WINDOW" = "1" ] && is_runner_running; then
      log "runner is running outside the active window; stopping it"
      stop_runner
      continue
    fi
    remain=$((target - t))
    if [ "$remain" -gt "$SLEEP_CHUNK" ]; then
      sleep "$SLEEP_CHUNK"
    else
      sleep "$remain"
    fi
  done
}

scheduler_run() {
  validate_window
  exec 9>"$LOCK_FILE"
  if ! flock -n 9; then
    log "another scheduler instance is already running"
    exit 0
  fi

  trap 'log "scheduler received shutdown signal"; stop_runner; exit 0' INT TERM HUP

  log "scheduler started (window ${WINDOW_START}-${WINDOW_END} UTC, poll ${POLL_INTERVAL}s, enforce_window=${ENFORCE_WINDOW})"

  local cur start end next
  while :; do
    cur="$(now)"
    start="$(time_today "$WINDOW_START")"
    end="$(time_today "$WINDOW_END")"

    if [ "$cur" -lt "$start" ]; then
      next="$start"
      log "outside window; next start $(fmt_ts "$next")"
      sleep_until "$next"
      continue
    fi

    if [ "$cur" -lt "$end" ]; then
      log "window active (ends $(fmt_ts "$end"))"
      start_runner || true
      while [ "$(now)" -lt "$end" ]; do
        if ! is_runner_running; then
          log "runner is not running during the active window; restarting"
          start_runner || true
        fi
        sleep "$POLL_INTERVAL"
      done
      log "window ended; stopping runner"
      stop_runner
      continue
    fi

    next="$(time_tomorrow "$WINDOW_START")"
    log "outside window; next start $(fmt_ts "$next")"
    sleep_until "$next"
  done
}

# ---------------------------------------------------------------------------
# daemon management
# ---------------------------------------------------------------------------
scheduler_pids() {
  pgrep -f -- "$SELF run" 2>/dev/null || true
}

daemon_start() {
  if session_exists "$SCHEDULER_SESSION"; then
    log "scheduler is already running in tmux session '$SCHEDULER_SESSION'"
    return 0
  fi
  if [ -n "$(scheduler_pids)" ]; then
    log "scheduler process already running outside tmux (pid(s): $(echo $(scheduler_pids)))"
    return 0
  fi
  log "starting scheduler in tmux session '$SCHEDULER_SESSION'"
  # tmux panes do not inherit the caller's environment, so pass config explicitly.
  tmux new-session -d -s "$SCHEDULER_SESSION" -c "$REPO_ROOT" \
    env TZ=UTC \
        RUNNER_DIR="$RUNNER_DIR" \
        RUNNER_SESSION="$RUNNER_SESSION" \
        SCHEDULER_SESSION="$SCHEDULER_SESSION" \
        WINDOW_START="$WINDOW_START" \
        WINDOW_END="$WINDOW_END" \
        POLL_INTERVAL="$POLL_INTERVAL" \
        BUSY_POLL_INTERVAL="$BUSY_POLL_INTERVAL" \
        SLEEP_CHUNK="$SLEEP_CHUNK" \
        ENFORCE_WINDOW="$ENFORCE_WINDOW" \
        LOG_DIR="$LOG_DIR" \
        SCHEDULER_LOG="$SCHEDULER_LOG" \
        RUNNER_LOG="$RUNNER_LOG" \
        MAX_LOG_BYTES="$MAX_LOG_BYTES" \
    "$SELF" run
  sleep 2
  if session_exists "$SCHEDULER_SESSION"; then
    log "scheduler started"
  else
    log "ERROR: scheduler failed to start (see $SCHEDULER_LOG)"
    return 1
  fi
}

daemon_stop() {
  local pids p i
  pids="$(scheduler_pids)"
  if [ -z "$pids" ]; then
    log "scheduler is not running"
    kill_session "$SCHEDULER_SESSION"
    return 0
  fi
  log "stopping scheduler (pid(s): $(echo $pids | tr '\n' ' '))"
  for p in $pids; do
    kill -TERM "$p" 2>/dev/null || true
  done
  i=0
  while [ -n "$(scheduler_pids)" ]; do
    i=$((i + 1))
    if [ "$i" -ge 300 ]; then
      log "scheduler still running (likely waiting for an active job); it will exit after the job finishes"
      return 0
    fi
    sleep 1
  done
  kill_session "$SCHEDULER_SESSION"
  log "scheduler stopped"
}

# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------
status() {
  validate_window
  local cur start end next lp
  cur="$(now)"
  start="$(time_today "$WINDOW_START")"
  end="$(time_today "$WINDOW_END")"

  echo "Time:      $(date -u '+%Y-%m-%d %H:%M:%S UTC')"
  echo "Window:    ${WINDOW_START}-${WINDOW_END} UTC ($(((end - start) / 60)) min, enforce=${ENFORCE_WINDOW})"

  if is_runner_running; then
    lp="$(runner_pid)"
    if is_busy; then
      echo "Runner:    running (pid $lp, busy: yes)"
    else
      echo "Runner:    running (pid $lp, busy: no)"
    fi
  else
    echo "Runner:    stopped"
  fi

  if session_exists "$SCHEDULER_SESSION"; then
    echo "Scheduler: running (tmux '$SCHEDULER_SESSION')"
  else
    echo "Scheduler: stopped"
  fi

  if [ "$cur" -lt "$start" ]; then
    next="$start"
    echo "Next:      start $(fmt_ts "$next")"
  elif [ "$cur" -lt "$end" ]; then
    next="$end"
    echo "Next:      stop  $(fmt_ts "$next")"
  else
    next="$(time_tomorrow "$WINDOW_START")"
    echo "Next:      start $(fmt_ts "$next")"
  fi

  echo "Logs:      $SCHEDULER_LOG"
  echo "           $RUNNER_LOG"
}

usage() {
  cat <<EOF
Usage: $0 <command>

Commands:
  daemon        Start scheduler in tmux session '$SCHEDULER_SESSION'
  stop-daemon   Gracefully stop scheduler (waits for any active job)
  status        Show runner, scheduler and window status
  start         Start runner now (manual override)
  stop          Stop runner now (waits for any active job)
  run           Foreground scheduler loop (used by daemon)
  run-runner    Foreground runner (used by start)

Window: ${WINDOW_START}-${WINDOW_END} UTC (default 05:30-07:30 for the 06:00 UTC workflow)
EOF
}

case "${1:-status}" in
  daemon) daemon_start ;;
  stop-daemon) daemon_stop ;;
  status) status ;;
  start) start_runner ;;
  stop) stop_runner ;;
  run) scheduler_run ;;
  run-runner) run_runner ;;
  -h|--help|help) usage ;;
  *) usage; exit 2 ;;
esac
