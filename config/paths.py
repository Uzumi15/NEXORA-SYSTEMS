"""Each checkout gets a separate keyring and backup directory."""

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTANCE = ROOT / ".instance"


def data_home():
    custom = os.environ.get("NEXORA_HOME")
    if custom:
        return Path(custom).expanduser().resolve()
    if not INSTANCE.exists():
        raise RuntimeError("Выполните bash start.sh для новой установки.")
    uid = INSTANCE.read_text().strip()
    if not re.fullmatch("[a-f0-9]{32}", uid):
        raise RuntimeError("Повреждён идентификатор установки .instance")
    return Path.home() / ".local/share/nexora-v21" / uid
