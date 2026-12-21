"""Command line entry for a single reconciliation question."""

from __future__ import annotations

import sys

from config import Config
from services.bootstrap import build_context
from services.jobs import run_reconcile
from services.logging_config import configure_logging
from services.sync.retention import run_retention
from services.sync.synchronizer import run_sync


def main() -> None:
    config = Config.from_env()
    configure_logging(config.log_level)
    command = sys.argv[1] if len(sys.argv) > 1 else "chat"
    context = build_context(config, warm=command == "chat")
    today = config.business_today()
    if command == "sync":
        print(run_sync(context.reader, context.store, config, today=today).message)
        return
    if command == "retain":
        print(run_retention(context.store, today=today, retention_days=config.retention_days).message)
        return
    if command == "reconcile":
        outcome = run_reconcile(context)
        print(outcome.answer if outcome else "Reconciliation skipped")
        return
    print("CRM-ERP Reconciliation Agent. Ask a question, or type 'exit'.")
    while True:
        try:
            message = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not message or message.lower() in {"exit", "quit"}:
            return
        result = context.orchestrator.handle("cli", message)
        print(result.answer)
        if result.download_url:
            print(f"Download: {result.download_url}")


if __name__ == "__main__":
    main()
