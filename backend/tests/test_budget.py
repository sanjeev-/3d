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


def test_each_job_shows_what_it_cost(setup):
    c, p, _ = setup
    j = job(p, "review.render", 6)
    d = c.get(f"/api/jobs/{j.id}/").json()
    assert d["compute"] == {"usd": 0.08, "minutes": 6.0, "gpus": 1, "cores": 0, "gpu_minutes": 6.0}      # 6 min on an L4
    r = job(p, "render.shot", 3, params={"first": 1, "last": 240})
    listed = {x["id"]: x["compute"] for x in c.get(f"/api/jobs/?project={p.slug}").json()}
    assert listed[str(r.id)]["gpus"] == 8 and listed[str(r.id)]["gpu_minutes"] == 24.0
    queued = Job.objects.create(project=p, type="review.render", status="queued")
    assert c.get(f"/api/jobs/{queued.id}/").json()["compute"]["usd"] == 0


def test_where_the_month_is_heading():
    from jobs.budget import pace
    tz = timezone.get_current_timezone()
    start = dt.datetime(2026, 12, 1, tzinfo=tz)
    mid = pace(42.0, start, start + dt.timedelta(days=15, hours=12), 100.0)       # $42 in 15.5 days of 31
    assert mid == {"projected_usd": 84.0, "days_gone": 15.5, "days": 31, "month_end": "2026-12-31", "over": False}
    first = pace(3.0, start, start + dt.timedelta(hours=9), 100.0)                # the first day: too early to say
    assert first["projected_usd"] is None and first["over"] is False and first["days_gone"] == 0.4
    hot = pace(60.0, dt.datetime(2027, 2, 1, tzinfo=tz), dt.datetime(2027, 2, 11, tzinfo=tz), 100.0)   # February
    assert hot["projected_usd"] == 168.0 and hot["days"] == 28 and hot["month_end"] == "2027-02-28" and hot["over"] is True
    assert pace(60.0, start, start + dt.timedelta(days=10), 0)["over"] is False           # no budget set: never over


def test_the_meter_carries_the_pace(setup):
    c, p, _ = setup
    job(p, "review.render", 90)                                                            # $1.20
    m = c.get("/api/projects/poc/budget/").json()["pace"]
    assert m["days"] >= 28 and m["month_end"].startswith(timezone.localtime().strftime("%Y-%m"))
    assert m["projected_usd"] is None or m["projected_usd"] >= 1.20
