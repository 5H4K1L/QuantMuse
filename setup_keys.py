#!/usr/bin/env python3
"""Save QuantMuse API keys locally without printing them.

Run this on the machine where QuantMuse is installed. Keys are written to
.env with owner-only permissions. The file is ignored by git.
"""

from getpass import getpass
from pathlib import Path
import os
import sys

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"


def read_existing() -> dict:
    values = {}
    if not ENV_PATH.is_file():
        return values
    for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def prompt_secret(label: str, existing: str = "") -> str:
    suffix = " [blank keeps existing]" if existing else ""
    value = getpass(f"{label}{suffix}: ").strip()
    return value or existing


def prompt_text(label: str, existing: str = "") -> str:
    suffix = f" [{existing}]" if existing else ""
    value = input(f"{label}{suffix}: ").strip()
    return value or existing


def write_env(values: dict) -> None:
    lines = [f"{key}={value}" for key, value in values.items() if value]
    tmp_path = ENV_PATH.with_suffix(".env.tmp")
    tmp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(tmp_path, 0o600)
    tmp_path.replace(ENV_PATH)
    os.chmod(ENV_PATH, 0o600)


def test_connections(values: dict) -> bool:
    ok = True

    if values.get("BINANCE_API_KEY") and values.get("BINANCE_API_SECRET"):
        try:
            os.environ.update(values)
            from data_service.fetchers import BinanceFetcher

            fetcher = BinanceFetcher()
            fetcher.client.get_account()
            print("Binance connection: OK (read-only check, no balance shown)")
        except Exception as exc:
            ok = False
            print(f"Binance connection: FAILED ({type(exc).__name__}: {exc})")
    else:
        print("Binance connection: skipped (keys not set)")

    if values.get("OPENAI_API_KEY"):
        try:
            from openai import OpenAI

            kwargs = {"api_key": values["OPENAI_API_KEY"]}
            if values.get("OPENAI_BASE_URL"):
                kwargs["base_url"] = values["OPENAI_BASE_URL"]
            client = OpenAI(**kwargs)
            models = client.models.list()
            model_ids = [model.id for model in models.data]
            configured = values.get("OPENAI_MODEL", "")
            if configured and configured not in model_ids:
                ok = False
                print("AI connection: OK, but configured model was not listed")
                print("Available models:", ", ".join(model_ids[:20]))
            else:
                print("AI connection: OK")
        except Exception as exc:
            ok = False
            print(f"AI connection: FAILED ({type(exc).__name__}: {exc})")
    else:
        print("AI connection: skipped (key not set)")

    return ok


def main() -> int:
    existing = read_existing()

    if "--test" in sys.argv[1:]:
        if not existing:
            print("No .env file found. Run setup_keys.py first.")
            return 1
        return 0 if test_connections(existing) else 1

    print("Keys stay on this machine in .env (owner-only). They will not be printed.")
    values = dict(existing)
    values["BINANCE_API_KEY"] = prompt_secret(
        "Binance API key", existing.get("BINANCE_API_KEY", "")
    )
    values["BINANCE_API_SECRET"] = prompt_secret(
        "Binance secret key", existing.get("BINANCE_API_SECRET", "")
    )
    values["OPENAI_API_KEY"] = prompt_secret(
        "FreeModel/OpenAI API key (optional)",
        existing.get("OPENAI_API_KEY", ""),
    )

    if values["OPENAI_API_KEY"]:
        values["OPENAI_BASE_URL"] = prompt_text(
            "AI base URL",
            existing.get("OPENAI_BASE_URL", "https://freemodel.in/v1"),
        )
        values["OPENAI_MODEL"] = prompt_text(
            "AI model name",
            existing.get("OPENAI_MODEL", ""),
        )

    write_env(values)
    print(f"Saved to {ENV_PATH} with owner-only permissions.")
    return 0 if test_connections(values) else 1


if __name__ == "__main__":
    raise SystemExit(main())
