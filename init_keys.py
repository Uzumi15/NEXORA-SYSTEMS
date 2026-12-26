"""One-time setup. Never replace a keyring automatically."""

import json
import os
import secrets
from pathlib import Path

from config.paths import INSTANCE, ROOT, data_home

if not os.environ.get("NEXORA_HOME") and not INSTANCE.exists():
    if (ROOT / "db.sqlite3").exists():
        raise SystemExit("Для существующей базы укажите исходный NEXORA_HOME.")
    with INSTANCE.open("x") as f:
        f.write(secrets.token_hex(16))
home = data_home()
home.mkdir(mode=0o700, parents=True, exist_ok=True)
path = home / "keys.json"
if path.exists():
    print("Сохранены существующие ключи", path)
elif Path(__file__).with_name("db.sqlite3").exists():
    raise SystemExit("База уже существует. Восстановите её исходные ключи.")
else:
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
        json.dump({k: secrets.token_hex(32) for k in ("django", "cipher", "lookup")}, f)
    print("Сделайте отдельную защищённую копию", path)
