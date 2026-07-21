#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

find_python() {
    if [[ -n "${PYTHON_BIN:-}" ]]; then
        printf '%s\n' "$PYTHON_BIN"
        return
    fi
    for candidate in python3.14 python3.13 python3.12 python3; do
        if command -v "$candidate" >/dev/null 2>&1; then
            printf '%s\n' "$candidate"
            return
        fi
    done
    return 1
}

PYTHON="$(find_python || true)"
if [[ -z "$PYTHON" ]]; then
    echo "Ошибка: установите Python 3.12 или новее." >&2
    exit 1
fi

if ! "$PYTHON" -c 'import sys; raise SystemExit(sys.version_info < (3, 12))'; then
    echo "Ошибка: нужен Python 3.12 или новее (найден: $($PYTHON --version 2>&1))." >&2
    echo "Можно указать нужный интерпретатор: PYTHON_BIN=/путь/python3.12 ./install.sh" >&2
    exit 1
fi

missing_tools=()
command -v ffmpeg >/dev/null 2>&1 || missing_tools+=(ffmpeg)
command -v ffprobe >/dev/null 2>&1 || missing_tools+=(ffprobe)
if ((${#missing_tools[@]})); then
    echo "Ошибка: не найдены: ${missing_tools[*]}." >&2
    echo "Ubuntu/Debian: sudo apt-get update && sudo apt-get install -y ffmpeg" >&2
    echo "macOS (Homebrew): brew install ffmpeg" >&2
    exit 1
fi

if [[ ! -d .venv ]]; then
    "$PYTHON" -m venv .venv
fi

VENV_PYTHON="$ROOT_DIR/.venv/bin/python"
if [[ ! -x "$VENV_PYTHON" ]]; then
    echo "Ошибка: .venv создан другим интерпретатором. Удалите .venv и повторите установку." >&2
    exit 1
fi

"$VENV_PYTHON" -m pip install --upgrade pip
"$VENV_PYTHON" -m pip install -e .

mkdir -p data logs .run secrets
chmod 700 data logs .run secrets

if [[ ! -f .env ]]; then
    cp .env.example .env
    chmod 600 .env
    echo "Создан .env. Откройте его и замените BOT_TOKEN на токен от @BotFather."
fi

chmod +x install.sh run.sh
echo "Установка завершена. После настройки .env запустите: ./run.sh"
