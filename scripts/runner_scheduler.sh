#!/usr/bin/env bash
#
# GitHub Actions self-hosted runner window scheduler.
#
# Starts the runner at WINDOW_START (UTC), keeps it alive through WINDOW_END,
# and stops it only after any in-progress job has finished.
#
# Preferred: cron (cronie). `cron-install` writes /etc/cron.d/content-factory
# and starts crond with TZ=UTC. The cron watchdog restarts the runner if it
# dies during the window and stops it outside the window.
#
# Fallback: a persistent tmux loop (`daemon`) for hosts without cron.
#
# Usage:
#   scripts/runner_scheduler.sh cron-install  # install /etc/cron.d entry + start crond
#   scripts/runner_scheduler.sh cron-remove   # remove /etc/cron.d entry
#   scripts/runner_scheduler.sh cron-status   # show crond and installed cron entries
#   scripts/runner_scheduler.sh status        # show runner/cron/scheduler/window state
#   scripts/runner_scheduler.sh start         # manual override: start runner now
#   scripts/runner_scheduler.sh stop          # manual override: stop runner now
#   scripts/runner_scheduler.sh ensure        # one-shot window enforcement
#   scripts/runner_scheduler.sh daemon        # legacy tmux loop (persistent)
#   scripts/runner_scheduler.sh stop-daemon   # gracefully stop legacy tmux loop
#   scripts/runner_scheduler.sh run           # foreground legacy scheduler loop
#   scripts/runner_scheduler.sh run-runner    # foreground runner (used internally)
#   scripts/runner_scheduler.sh cron-action   # internal: locked start/stop/ensure
#
# Config (env vars):
#   WINDOW_START=05:00  WINDOW_END=15:00   UTC, must be same day, end > start
#   ENFORCE_WINDOW=1   stop runner found running outside the window
#   POLL_INTERVAL=30   seconds between runner health checks during window
#   BUSY_POLL_INTERVAL=15  seconds between busy checks while waiting to stop
#   SLEEP_CHUNK=10     max seconds per sleep slice outside the window
#   RUNNER_SESSION=gh-runner             tmux session for runner
#   SCHEDULER_SESSION=gh-scheduler       legacy tmux scheduler session
#   RUNNER_DIR=...      actions-runner directory
#   LOG_DIR=...         log directory (default: <repo>/logs)
#   CRON_FILE=/etc/cron.d/content-factory
#   CRON_LOG=...        cron action log (default: <repo>/logs/runner-cron.log)
#   CRON_LOCK=...       lock used to serialize cron actions
#
set -u -o pipefail

REPO_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SELF="$(readlink -f "${BASH_SOURCE[0]}")"

RUNNER_DIR="${RUNNER_DIR:-$REPO_ROOT/actions-runner}"
RUNNER_SESSION="${RUNNER_SESSION:-gh-runner}"
SCHEDULER_SESSION="${SCHEDULER_SESSION:-gh-scheduler}"
WINDOW_START="${WINDOW_START:-05:00}"
WINDOW_END="${WINDOW_END:-15:00}"
POLL_INTERVAL="${POLL_INTERVAL:-30}"
BUSY_POLL_INTERVAL="${BUSY_POLL_INTERVAL:-15}"
SLEEP_CHUNK="${SLEEP_CHUNK:-10}"
ENFORCE_WINDOW="${ENFORCE_WINDOW:-1}"
LOG_DIR="${LOG_DIR:-$REPO_ROOT/logs}"
SCHEDULER_LOG="${SCHEDULER_LOG:-$LOG_DIR/runner-scheduler.log}"
RUNNER_LOG="${RUNNER_LOG:-$LOG_DIR/runner.log}"
LOCK_FILE="${LOCK_FILE:-$LOG_DIR/runner-scheduler.lock}"
CRON_FILE="${CRON_FILE:-/etc/cron.d/content-factory}"
CRON_LOG="${CRON_LOG:-$LOG_DIR/runner-cron.log}"
CRON_LOCK="${CRON_LOCK:-$LOG_DIR/runner-cron.lock}"
CROND_BIN="${CROND_BIN:-$(command -v crond 2>/dev/null || true)}"
CRONTAB_BIN="${CRONTAB_BIN:-$(command -v crontab 2>/dev/null || true)}"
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
  # Match the process name, not the full cmdline: a shell command that merely
  # mentions the listener path must not be mistaken for a running listener.
  pgrep -x 'Runner.Listener' 2>/dev/null || true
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
    pkill -KILL -x 'Runner.Listener' 2>/dev/null || true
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
# cron integration (cronie)
# ---------------------------------------------------------------------------
cron_daemon_pid() {
  pgrep -x crond 2>/dev/null | head -n1
}

cron_daemon_running() {
  [ -n "$(cron_daemon_pid)" ]
}

# cronie uses the daemon's TZ for schedule evaluation. Job environments are
# minimal, so the installed crontab also sets TZ=UTC for the job commands.
cron_daemon_utc() {
  local pid
  pid="$(cron_daemon_pid)"
  [ -n "$pid" ] || return 1
  tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null | grep -Fxq 'TZ=UTC'
}

cron_daemon_stop() {
  local pids p i
  pids="$(pgrep -x crond 2>/dev/null || true)"
  if [ -z "$pids" ]; then
    rm -f /run/crond.pid
    log "crond is not running"
    return 0
  fi
  log "stopping crond (pid(s): $(echo $pids | tr '\n' ' '))"
  for p in $pids; do
    kill -TERM "$p" 2>/dev/null || true
  done
  for i in $(seq 1 30); do
    cron_daemon_running || break
    sleep 1
  done
  if cron_daemon_running; then
    log "crond did not exit after SIGTERM; sending SIGKILL"
    pkill -KILL -x crond 2>/dev/null || true
    sleep 1
  fi
  rm -f /run/crond.pid
  log "crond stopped"
}

cron_daemon_start() {
  local pid
  pid="$(cron_daemon_pid)"
  if [ -n "$pid" ]; then
    if cron_daemon_utc; then
      log "crond already running (pid $pid, TZ=UTC)"
      return 0
    fi
    log "crond is running without TZ=UTC; restarting it"
    cron_daemon_stop
  fi

  [ -x "$CROND_BIN" ] || {
    log "ERROR: crond not found; install cronie (Termux: pkg install cronie, Ubuntu: apt-get install cronie)"
    return 1
  }
  command -v setsid >/dev/null 2>&1 || {
    log "ERROR: setsid not found; cannot detach crond"
    return 1
  }

  log "starting crond with TZ=UTC (log: $CRON_LOG)"
  # Foreground crond under setsid gives us stderr logging without syslog and
  # survives the invoking shell. -P inherits PATH; jobs still get the crontab
  # PATH below.
  setsid env TZ=UTC "$CROND_BIN" -n -P >>"$CRON_LOG" 2>&1 </dev/null &
  disown 2>/dev/null || true
  sleep 2

  pid="$(cron_daemon_pid)"
  if [ -z "$pid" ]; then
    log "ERROR: crond did not start (see $CRON_LOG)"
    return 1
  fi
  if ! cron_daemon_utc; then
    log "ERROR: crond started without TZ=UTC"
    return 1
  fi
  log "crond started (pid $pid, TZ=UTC)"
}

cron_hhmm_to_fields() {
  local hhmm="$1" h m
  h="${hhmm%%:*}"
  m="${hhmm##*:}"
  printf '%d %d\n' "$((10#$m))" "$((10#$h))"
}

ensure_runner() {
  validate_window
  local cur start end
  cur="$(now)"
  start="$(time_today "$WINDOW_START")"
  end="$(time_today "$WINDOW_END")"

  if [ "$cur" -ge "$start" ] && [ "$cur" -lt "$end" ]; then
    if is_runner_running; then
      log "watchdog: runner is running (pid $(runner_pid))"
    else
      log "watchdog: runner is down during the window; starting it"
      start_runner || true
    fi
  else
    if is_runner_running; then
      log "watchdog: runner is running outside the window; stopping it"
      stop_runner
    else
      log "watchdog: outside the window; runner is stopped"
    fi
  fi
}

# Serialize cron actions. A stop action can wait for a long-running job; later
# cron invocations skip rather than start/stop the runner concurrently.
cron_action() {
  local action="${1:-}"
  exec 8>"$CRON_LOCK"
  if ! flock -n 8; then
    log "cron action '$action' skipped: another action is running"
    return 0
  fi
  case "$action" in
    start) start_runner ;;
    stop) stop_runner ;;
    ensure) ensure_runner ;;
    *)
      log "ERROR: unknown cron action '$action' (expected start, stop, or ensure)"
      return 2
      ;;
  esac
}

cron_install() {
  if [ "$(id -u)" -ne 0 ]; then
    log "ERROR: cron-install must run as root"
    return 1
  fi
  validate_window
  [ -x "$CROND_BIN" ] || {
    log "ERROR: crond not found; install cronie (Termux: pkg install cronie, Ubuntu: apt-get install cronie)"
    return 1
  }

  # Only one controller should manage the runner.
  if session_exists "$SCHEDULER_SESSION" || [ -n "$(scheduler_pids)" ]; then
    log "stopping legacy tmux scheduler before enabling cron"
    daemon_stop || true
  fi

  install -d -m 0755 "$(dirname "$CRON_FILE")"
  local tmp="$LOG_DIR/runner-cron.crontab.$$"
  local start_min start_hour end_min end_hour watch_hours
  read -r start_min start_hour <<<"$(cron_hhmm_to_fields "$WINDOW_START")"
  read -r end_min end_hour <<<"$(cron_hhmm_to_fields "$WINDOW_END")"
  if [ "$start_hour" -eq "$end_hour" ]; then
    watch_hours="$start_hour"
  else
    watch_hours="$start_hour-$end_hour"
  fi
  cat >"$tmp" <<EOF
# Managed by $SELF cron-install. Do not edit manually.
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
MAILTO=""
TZ=UTC
# Times below are UTC. crond is started with TZ=UTC; TZ above is for jobs.
$start_min $start_hour * * * root $SELF cron-action start >> $CRON_LOG 2>&1
$end_min $end_hour * * * root $SELF cron-action stop >> $CRON_LOG 2>&1
*/5 $watch_hours * * * root $SELF cron-action ensure >> $CRON_LOG 2>&1
EOF
  install -m 0644 -o root -g root "$tmp" "$CRON_FILE"
  rm -f "$tmp"
  log "installed cron file $CRON_FILE"
  cron_daemon_start || return 1
  cron_status
}

cron_remove() {
  if [ -f "$CRON_FILE" ]; then
    rm -f "$CRON_FILE"
    log "removed cron file $CRON_FILE"
  else
    log "cron file is not installed: $CRON_FILE"
  fi
  if is_runner_running; then
    log "stopping runner because no cron schedule remains"
    stop_runner
  fi
}

cron_status() {
  local pid
  pid="$(cron_daemon_pid)"
  if [ -n "$pid" ]; then
    if cron_daemon_utc; then
      echo "Cron:       running (pid $pid, TZ=UTC)"
    else
      echo "Cron:       running (pid $pid, TZ=NOT UTC)"
    fi
  else
    echo "Cron:       stopped"
  fi

  if [ -f "$CRON_FILE" ]; then
    echo "Cron file:  $CRON_FILE"
    sed 's/^/            /' "$CRON_FILE"
  else
    echo "Cron file:  not installed"
  fi
  echo "Cron log:   $CRON_LOG"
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

  local cpid
  cpid="$(cron_daemon_pid)"
  if [ -n "$cpid" ]; then
    if cron_daemon_utc; then
      echo "Cron:      running (pid $cpid, TZ=UTC)"
    else
      echo "Cron:      running (pid $cpid, TZ=NOT UTC)"
    fi
  else
    echo "Cron:      stopped"
  fi
  if [ -f "$CRON_FILE" ]; then
    echo "Cron file: $CRON_FILE"
  else
    echo "Cron file: not installed"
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
  echo "           $CRON_LOG"
}

usage() {
  cat <<EOF
Usage: $0 <command>

Commands:
  cron-install  Install cron entries and start crond with TZ=UTC (preferred)
  cron-remove   Remove cron entries (stops a running runner)
  cron-status   Show crond and installed cron entries
  status        Show runner, cron, scheduler and window status
  start         Start runner now (manual override)
  stop          Stop runner now (waits for any active job)
  ensure        Start if inside window, restart if down, stop if outside
  cron-action   Internal locked action used by cron (start|stop|ensure)
  daemon        Start legacy tmux scheduler loop
  stop-daemon   Gracefully stop legacy tmux scheduler loop
  run           Foreground legacy scheduler loop
  run-runner    Foreground runner (used by start)

Window: ${WINDOW_START}-${WINDOW_END} UTC (default 05:00-15:00 for the 06:00 UTC workflow)
EOF
}

case "${1:-status}" in
  cron-install) cron_install ;;
  cron-remove) cron_remove ;;
  cron-status) cron_status ;;
  cron-action) cron_action "${2:-}" ;;
  ensure) ensure_runner ;;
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
