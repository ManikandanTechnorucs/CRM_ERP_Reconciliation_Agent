"""Scheduled sync, retention, and reconciliation."""

from __future__ import annotations

import logging
import sys
from datetime import date, timedelta

from services.calendar_utils import scheduled_report_date
from services.sync.retention import run_retention
from services.sync.synchronizer import run_sync

logger = logging.getLogger(__name__)

_scheduler = None


def job_plan(config) -> list[tuple[str, dict[str, int]]]:
    """Cron fields for the hourly sync, the retention pass, and each reconcile time."""
    retention_hour, retention_minute = config.retention_clock
    plan = [
        ("sync", {"minute": min(config.sync_minute, 59)}),
        ("retention", {"hour": retention_hour, "minute": retention_minute}),
    ]
    for hour, minute in config.reconcile_clock_times:
        plan.append(("reconcile", {"hour": hour, "minute": minute}))
    return plan


def run_reconcile(context, report_date: date | None = None):
    """Sync the match window, then write yesterday's workbook."""
    if not context.store.try_acquire_lock("reconcile", 1800):
        logger.info("Reconciliation skipped because another run holds the lease")
        return None
    try:
        today = context.config.business_today(context.orchestrator.now())
        target = report_date or scheduled_report_date(context.orchestrator.now(), context.config.business_timezone)
        padding = max(context.config.cross_date_past_days, context.config.cross_date_future_days)
        bounds = (target - timedelta(days=padding), target + timedelta(days=padding))
        sync_result = run_sync(
            context.reader,
            context.store,
            context.config,
            today=today,
            bounds=bounds,
            acquire_lock=False,
        )
        logger.info("Pre-report sync: %s", sync_result.message)
        return context.orchestrator.run_scheduled(target)
    finally:
        context.store.release_lock("reconcile")


def _run_named(context, name: str) -> None:
    try:
        today = context.config.business_today(context.orchestrator.now())
        if name == "sync":
            result = run_sync(context.reader, context.store, context.config, today=today)
            logger.info(result.message)
        elif name == "retention":
            result = run_retention(
                context.store,
                today=today,
                retention_days=context.config.retention_days,
            )
            logger.info(result.message)
        elif name == "reconcile":
            run_reconcile(context)
    except Exception:
        logger.exception("Scheduled job %s failed", name)


def start_scheduler(context) -> None:
    """Start the in-process scheduler. Use one API worker so the jobs are not duplicated."""
    global _scheduler
    if _scheduler is not None:
        return
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger

    scheduler = BackgroundScheduler(timezone=context.config.zone)
    for name, fields in job_plan(context.config):
        trigger = CronTrigger(timezone=context.config.zone, **fields)
        scheduler.add_job(
            _run_named,
            trigger=trigger,
            args=[context, name],
            id=f"{name}-{fields.get('hour', 'h')}-{fields.get('minute', 0)}",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    scheduler.start()
    _scheduler = scheduler
    logger.info("Scheduler started: %s", job_plan(context.config))


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def main() -> None:
    from services.bootstrap import build_context
    from services.logging_config import configure_logging

    command = sys.argv[1] if len(sys.argv) > 1 else "sync"
    context = build_context(warm=False)
    configure_logging(context.config.log_level)
    today = context.config.business_today()
    if command == "sync":
        print(run_sync(context.reader, context.store, context.config, today=today).message)
    elif command == "retain":
        result = run_retention(context.store, today=today, retention_days=context.config.retention_days)
        print(result.message)
    elif command == "reconcile":
        report_date = None
        if len(sys.argv) > 2:
            report_date = date.fromisoformat(sys.argv[2])
        outcome = run_reconcile(context, report_date=report_date)
        print(outcome.answer if outcome else "Reconciliation skipped")
    else:
        raise SystemExit("Usage: python -m services.jobs sync|retain|reconcile [YYYY-MM-DD]")


if __name__ == "__main__":
    main()
