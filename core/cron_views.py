"""Token-protected HTTP cron runner for serverless deployments (Vercel Cron)."""

import hmac
import logging
import os

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

logger = logging.getLogger("platform.cron")

CRON_JOBS = {
    "rollup_daily_aggregates": "analytics.tasks:rollup_daily_aggregates",
    "compute_retention": "analytics.tasks:compute_retention",
    "generate_reports": "analytics.tasks:generate_reports",
    "purge_trash": "learning_logs.tasks:purge_trash",
    "sweep_pending_attachments": "learning_logs.tasks:sweep_pending_attachments",
    "purge_expired_files": "portability.tasks:purge_expired_files",
    "sweep_pomodoros": "productivity.tasks:sweep_pomodoros",
}


def _load_job(target):
    from importlib import import_module

    module_path, attr = target.split(":", 1)
    return getattr(import_module(module_path), attr)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def run_cron(request):
    """Run safe, idempotent scheduled sweeps inline when authorized by CRON_SECRET."""
    secret = os.environ.get("CRON_SECRET", "")
    supplied = request.headers.get("Authorization", "").removeprefix("Bearer ")
    if not secret or not hmac.compare_digest(supplied, secret):
        return JsonResponse({"error": "unauthorized"}, status=401)

    selected = request.GET.get("job")
    if selected:
        if selected not in CRON_JOBS:
            return JsonResponse({"error": "unknown_job"}, status=404)
        targets = {selected: CRON_JOBS[selected]}
    else:
        targets = CRON_JOBS

    results = {}
    failed = False
    for name, target in targets.items():
        try:
            task = _load_job(target)
            task.run()
            results[name] = "ok"
        except Exception as exc:  # noqa: BLE001
            failed = True
            results[name] = "error"
            logger.exception("cron_job_failed", extra={"job": name, "error": str(exc)})

    status = "error" if failed else "ok"
    return JsonResponse({"status": status, "results": results}, status=500 if failed else 200)
