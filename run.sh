#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
RUN_DIR="$ROOT_DIR/.run"
LOG_DIR="$ROOT_DIR/logs"
PID_FILE="$RUN_DIR/bot.pid"
LOG_FILE="$LOG_DIR/bot.log"
PYTHON="$ROOT_DIR/.venv/bin/python"
ACTION="${1:-start}"

mkdir -p "$RUN_DIR" "$LOG_DIR" "$ROOT_DIR/data"
chmod 700 "$RUN_DIR" "$LOG_DIR" "$ROOT_DIR/data"
umask 077

read_pid() {
    [[ -f "$PID_FILE" ]] || return 1
    local pid
    pid="$(tr -d '[:space:]' < "$PID_FILE")"
    [[ "$pid" =~ ^[0-9]+$ ]] || return 1
    printf '%s\n' "$pid"
}

is_running() {
    local pid
    pid="$(read_pid)" || return 1
    kill -0 "$pid" 2>/dev/null || return 1
    ps -p "$pid" -o args= 2>/dev/null | grep -F -- "-m src.bot" >/dev/null
}

load_environment() {
    if [[ ! -f "$ROOT_DIR/.env" ]]; then
        echo "Ошибка: нет .env. Выполните ./install.sh и задайте BOT_TOKEN." >&2
        exit 1
    fi
    set -a
    # shellcheck disable=SC1091
    source "$ROOT_DIR/.env"
    set +a
    if [[ -z "${BOT_TOKEN:-}" || "$BOT_TOKEN" == "replace_with_token_from_botfather" ]]; then
        echo "Ошибка: задайте настоящий BOT_TOKEN в .env." >&2
        exit 1
    fi

    # Позволяет использовать тот же .env после перехода с Docker на локальный запуск.
    if [[ "${COOKIES_FILE:-}" == /run/secrets/* && ! -r "$COOKIES_FILE" ]]; then
        local local_cookies="$ROOT_DIR/secrets/${COOKIES_FILE##*/}"
        if [[ -r "$local_cookies" ]]; then
            export COOKIES_FILE="$local_cookies"
        fi
    fi
    export DATABASE_FILE="${DATABASE_FILE:-$ROOT_DIR/data/bot.sqlite3}"
    # Приложение само обрезает этот файл, когда он превышает LOG_MAX_MB (по умолчанию 1 МБ).
    export LOG_FILE="$LOG_FILE"
    # Автообновление предназначено для локального запуска из Git через run.sh.
    export AUTO_UPDATE_ENABLED="${AUTO_UPDATE_ENABLED:-true}"
    # Локально нет проброса портов, поэтому WebUI слушает прямо на WEBUI_PUBLISHED_PORT
    # (в Docker это порт хоста). Сам запуск WebUI по-прежнему включает WEBUI_ENABLED.
    export WEBUI_PORT="${WEBUI_PUBLISHED_PORT:-${WEBUI_PORT:-8080}}"
    export PYTHONUNBUFFERED=1
}

start_bot() {
    if is_running; then
        echo "Бот уже запущен, PID $(read_pid)."
        return
    fi
    rm -f "$PID_FILE"
    if [[ ! -x "$PYTHON" ]]; then
        echo "Ошибка: окружение не установлено. Сначала выполните ./install.sh." >&2
        exit 1
    fi
    load_environment
    cd "$ROOT_DIR"
    nohup "$PYTHON" -m src.bot >> "$LOG_FILE" 2>&1 < /dev/null &
    local pid=$!
    printf '%s\n' "$pid" > "$PID_FILE"
    sleep 2
    if ! is_running; then
        rm -f "$PID_FILE"
        echo "Бот завершился при запуске. Последние строки лога:" >&2
        tail -n 30 "$LOG_FILE" >&2 || true
        exit 1
    fi
    echo "Бот запущен в фоне, PID $pid. Лог: $LOG_FILE"
}

stop_bot() {
    if ! is_running; then
        rm -f "$PID_FILE"
        echo "Бот не запущен."
        return
    fi
    local pid
    pid="$(read_pid)"
    kill "$pid"
    for _ in {1..20}; do
        if ! kill -0 "$pid" 2>/dev/null; then
            rm -f "$PID_FILE"
            echo "Бот остановлен."
            return
        fi
        sleep 0.25
    done
    echo "Бот всё ещё завершает работу, PID $pid." >&2
    exit 1
}

case "$ACTION" in
    start) start_bot ;;
    stop) stop_bot ;;
    restart)
        stop_bot
        start_bot
        ;;
    status)
        if is_running; then
            echo "Бот работает, PID $(read_pid)."
        else
            rm -f "$PID_FILE"
            echo "Бот не запущен."
            exit 1
        fi
        ;;
    logs) touch "$LOG_FILE"; tail -n 100 -f "$LOG_FILE" ;;
    *)
        echo "Использование: ./run.sh [start|stop|restart|status|logs]" >&2
        exit 2
        ;;
esac
