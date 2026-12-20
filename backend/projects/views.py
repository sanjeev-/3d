from django.db.models import Count
from django.shortcuts import get_object_or_404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from accounts.models import orgs_for
from .models import Project, Revision


class ProjectSerializer(serializers.ModelSerializer):
    org = serializers.SlugRelatedField(slug_field="slug", read_only=True)

    class Meta:
        model = Project
        fields = ["slug", "title", "org", "head_revision", "created", "updated"]


class RevisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Revision
        fields = ["number", "parent", "message", "author", "created", "file_count", "meta"]


class ProjectViewSet(viewsets.ReadOnlyModelViewSet):
    """Projects the user's orgs own. Every lookup goes through ``get_queryset``, so other orgs' projects 404."""
    serializer_class = ProjectSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return Project.objects.filter(org__in=orgs_for(self.request.user)).select_related("org").order_by("title")

    def _revision(self, project, number=None):
        number = number or project.head_revision
        return get_object_or_404(project.revisions, number=number)

    @action(detail=True, methods=["get", "patch"], url_path="settings")
    def project_settings(self, request, slug=None):
        """GET: the project's settings (defaults filled in). PATCH {key: value}: change some."""
        from rest_framework import status
        from . import settings as ps
        project = self.get_object()
        if request.method == "PATCH":
            try:
                return Response(ps.update(project, request.data))
            except ValueError as err:
                return Response({"detail": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ps.resolved(project))

    @action(detail=True)
    def budget(self, request, slug=None):
        """This month's estimated Modal spend against the budget, and Claude plan usage (jobs.budget)."""
        from jobs.budget import month
        return Response(month(self.get_object()))

    @action(detail=True)
    def revisions(self, request, slug=None):
        return Response(RevisionSerializer(self.get_object().revisions.all(), many=True).data)

    @action(detail=True)
    def files(self, request, slug=None):
        """Files in a revision (default: head). ``?rev=N``, ``?area=scenes``."""
        project = self.get_object()
        rev = self._revision(project, request.query_params.get("rev"))
        qs = rev.files.order_by("path")
        if area := request.query_params.get("area"):
            qs = qs.filter(area=area)
        return Response({"revision": rev.number,
                         "files": [{"path": f.path, "sha256": f.sha256} for f in qs]})

    @action(detail=True)
    def summary(self, request, slug=None):
        """File counts per area at head: what the project shell needs to draw its rail."""
        project = self.get_object()
        rev = self._revision(project)
        areas = rev.files.values("area").annotate(n=Count("id")).order_by("area")
        return Response({"revision": rev.number, "areas": {a["area"] or "(root)": a["n"] for a in areas}})
