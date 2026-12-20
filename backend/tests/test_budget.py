"""The budget meter: estimated Modal spend this month from job times, Claude usage as plan usage."""
import datetime as dt

from django.utils import timezone

from jobs.budget import estimate, month
from jobs.models import Job

from .test_production import setup, store  # noqa: F401  (fixtures)

RATES = {"gpu_usd_per_hour": 0.80, "cpu_usd_per_core_hour": 0.05}


def job(p, type_, minutes, cost=0, params=None, ago=dt.timedelta(hours=1)):
    end = timezone.now() - ago
    return Job.objects.create(project=p, type=type_, status="done", started=end - dt.timedelta(minutes=minutes), finished=end,
                              cost_usd=cost, params=params or {})


def test_estimates_by_machine(setup):
    _, p, _ = setup
    assert round(estimate(job(p, "review.render", 60), RATES), 4) == 0.80                  # one L4 for an hour
    assert round(estimate(job(p, "derive.scene", 60), RATES), 4) == 0.20                   # four cores
    # a 240-frame shot fans out to 8 GPU chunks (+ its 4-core orchestrator)
    assert round(estimate(job(p, "render.shot", 30, params={"first": 1, "last": 240}), RATES), 4) == round(0.5 * (8 * 0.8 + 4 * 0.05), 4)
    assert round(estimate(job(p, "render.shot", 30, params={"first": 1, "last": 30}), RATES), 4) == round(0.5 * (2 * 0.8 + 4 * 0.05), 4)
    assert estimate(Job(project=p, type="review.render"), RATES) == 0                    # never started


def test_month_meter_and_settings(setup):
    c, p, _ = setup
    job(p, "review.render", 90)                                                            # $1.20
    job(p, "agent.character", 60, cost="2.50")                                             # $0.10 compute, $2.50 plan usage
    old = job(p, "review.render", 600)
    Job.objects.filter(pk=old.pk).update(created=timezone.now() - dt.timedelta(days=40))  # last month: not counted
    m = c.get("/api/projects/poc/budget/").json()
    assert m["budget_usd"] == 100.0 and m["compute_usd"] == 1.30 and m["plan_usd"] == 2.50 and m["jobs"] == 2
    assert m["over"] is False and m["estimate"] is True and m["by_type"][0]["type"] == "review.render"
    assert m["gpu_hours"] == 1.5
    assert c.patch("/api/projects/poc/settings/", {"budget_usd": -5}, format="json").status_code == 400
    assert c.patch("/api/projects/poc/settings/", {"budget_usd": 1, "gpu_usd_per_hour": 2}, format="json").status_code == 200
    m = c.get("/api/projects/poc/budget/").json()
    assert m["over"] is True and m["compute_usd"] == 3.10 and m["used"] > 1
    assert month(p)["month"] == timezone.localtime().strftime("%Y-%m")
