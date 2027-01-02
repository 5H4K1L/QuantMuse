"""Small .env loader used by QuantMuse.

Secrets stay in a local .env file (ignored by git). Existing process
environment variables always win over values from the file.
"""

from pathlib import Path
import os


def load_env() -> None:
    """Load KEY=VALUE pairs from the first .env file found.

    Search order: current working directory, then the repository root
    (the parent of the data_service package).
    """
    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parent.parent / ".env",
    ]

    for path in candidates:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
        return
