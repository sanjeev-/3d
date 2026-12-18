from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView
from rest_framework.routers import DefaultRouter

from accounts.views import CsrfView, LoginView, LogoutView, MeView
from jobs.views import JobViewSet, job_types, stream
from projects.views import ProjectViewSet
from screenplay import views as sp

router = DefaultRouter()
router.register("projects", ProjectViewSet, basename="project")
router.register("jobs", JobViewSet, basename="job")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/csrf/", CsrfView.as_view()),
    path("api/auth/login/", LoginView.as_view()),
    path("api/auth/logout/", LogoutView.as_view()),
    path("api/auth/me/", MeView.as_view()),
    path("api/job-types/", job_types),
    path("api/stream/", stream),
    path("api/beat-frameworks/", sp.frameworks),
    path("api/projects/<slug:slug>/screenplay/", sp.screenplay),
    path("api/projects/<slug:slug>/screenplay/imports/", sp.imports),
    path("api/projects/<slug:slug>/screenplay/import/", sp.do_import),
    path("api/projects/<slug:slug>/screenplay/fountain/", sp.fountain),
    path("api/projects/<slug:slug>/beats/", sp.beats),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/", include(router.urls)),
]
