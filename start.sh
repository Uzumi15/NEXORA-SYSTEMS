#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
case "${1:-}" in
    ""|--demo|--empty) ;;
    *) echo "Запуск: bash start.sh [--demo|--empty]" >&2; exit 2 ;;
esac
export PATH="$HOME/.local/bin:$PATH"
if command -v uv >/dev/null; then
    UV=uv
elif [[ -x .bootstrap/bin/uv ]]; then
    UV=.bootstrap/bin/uv
elif [[ -e /etc/NIXOS ]]; then
    echo "Войдите в оболочку проекта и повторите запуск:"
    echo "nix --extra-experimental-features 'nix-command flakes' develop"
    exit 1
else
    echo "Устанавливаю uv в локальную папку .bootstrap"
    if ! python3 -m venv .bootstrap; then
        echo 'На Ubuntu установите модуль venv и повторите запуск:'
        echo 'sudo apt update && sudo apt install python3-venv'
        exit 1
    fi
    .bootstrap/bin/python -m pip install --only-binary=:all: uv==0.13.15
    UV=.bootstrap/bin/uv
fi
# Do not install dependencies into a parent project's active environment.
unset VIRTUAL_ENV PYTHONPATH PYTHONHOME UV_PROJECT_ENVIRONMENT
"$UV" sync --frozen --python 3.13
PY=.venv/bin/python
"$PY" init_keys.py
"$PY" manage.py migrate --noinput
"$PY" manage.py check
"$PY" manage.py bootstrap "$@"
echo "Сайт http://127.0.0.1:8000/  Панель http://127.0.0.1:8000/desk/"
exec "$PY" manage.py runserver 127.0.0.1:8000 --noreload
