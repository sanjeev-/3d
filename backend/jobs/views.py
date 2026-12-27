import json
import time

from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action, api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from accounts.models import orgs_for
from dolly_core.config import store_from_env
from projects.models import Project
from .models import Job, JobEvent
from .services import JOB_TYPES, STUCK_AFTER, request_cancel, start_job


class JobEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = JobEvent
        fields = ["seq", "type", "ts", "data"]


class JobSerializer(serializers.ModelSerializer):
    project = serializers.SlugRelatedField(slug_field="slug", read_only=True)
    created_by = serializers.SlugRelatedField(slug_field="username", read_only=True)
    seconds_since_update = serializers.SerializerMethodField()
    compute = serializers.SerializerMethodField()      # its estimated Modal spend (jobs.budget), labelled as an estimate

    class Meta:
        model = Job
        fields = ["id", "project", "type", "target", "provider", "params", "status", "created_by", "created", "started",
                  "finished", "last_heartbeat", "last_message", "progress", "cancel_requested", "retry_of", "result",
                  "error", "cost_usd", "updated", "seconds_since_update", "compute"]

    def get_compute(self, job):
        from .budget import job_compute
        return job_compute(job)

    def get_seconds_since_update(self, job):
        last = job.last_heartbeat or job.created
        return int((timezone.now() - last).total_seconds())


class StartJobSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=sorted(JOB_TYPES))
    target = serializers.CharField(required=False, allow_blank=True, default="")
    params = serializers.DictField(required=False, default=dict)


def jobs_for(user):
    return Job.objects.filter(project__org__in=orgs_for(user)).select_related("project", "created_by")


class JobViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = JobSerializer

    def get_queryset(self):
        qs = jobs_for(self.request.user)
        if project := self.request.query_params.get("project"):
            qs = qs.filter(project__slug=project)
        if st := self.request.query_params.get("status"):
            qs = qs.filter(status__in=st.split(","))
        return qs[:200] if self.action == "list" else qs

    def retrieve(self, request, pk=None):
        job = get_object_or_404(self.get_queryset(), pk=pk)
        return Response({**JobSerializer(job).data, "events": JobEventSerializer(job.events.all(), many=True).data})

    def create(self, request):
        project = get_object_or_404(Project.objects.filter(org__in=orgs_for(request.user)),
                                    slug=request.data.get("project"))
        s = StartJobSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            job = start_job(project, s.validated_data["type"], user=request.user, target=s.validated_data["target"],
                            params=s.validated_data["params"])
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        job = get_object_or_404(self.get_queryset(), pk=pk)
        request_cancel(job, store_from_env(), request.user)
        return Response(JobSerializer(job).data)

    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        old = get_object_or_404(self.get_queryset(), pk=pk)
        try:
            job = start_job(old.project, old.type, user=request.user, target=old.target, params=old.params, retry_of=old)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(JobSerializer(job).data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
def job_types(request):
    return Response(sorted(JOB_TYPES))


def stream(request):
    """Server-sent events: one 'job' message whenever a job the user can see changes. The browser's EventSource
    reconnects on its own; each connection lives a few minutes so worker threads are recycled."""
    if not request.user.is_authenticated:
        return StreamingHttpResponse(status=403)
    user = request.user

    def gen():
        cursor = timezone.now()
        yield "retry: 2000\n\n"
        started, last_ping = time.time(), time.time()
        while time.time() - started < 300:
            changed = list(jobs_for(user).filter(updated__gt=cursor).order_by("updated")[:100])
            for job in changed:
                cursor = max(cursor, job.updated)
                yield f"event: job\ndata: {json.dumps(JobSerializer(job).data, default=str)}\n\n"
            if time.time() - last_ping > 15:
                yield ": ping\n\n"
                last_ping = time.time()
            time.sleep(1)

    resp = StreamingHttpResponse(gen(), content_type="text/event-stream")
    resp["Cache-Control"] = "no-cache"
    resp["X-Accel-Buffering"] = "no"
    return resp


@api_view(["GET"])
@permission_classes([AllowAny])
@authentication_classes([])
def health(request):
    """For the load balancer and docker: 200 when the app can reach Postgres, 503 when it can't. No auth, no data."""
    from django.db import connection
    try:
        with connection.cursor() as c:
            c.execute("SELECT 1")
    except Exception:                                    # noqa: BLE001
        return Response({"ok": False, "db": False}, status=503)
    return Response({"ok": True, "db": True})
