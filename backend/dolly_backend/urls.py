from django.contrib import admin
from django.urls import include, path, re_path
from drf_spectacular.views import SpectacularAPIView
from rest_framework.routers import DefaultRouter

from accounts.views import CsrfView, LoginView, LogoutView, MeView
from jobs.views import JobViewSet, health, job_types, stream
from projects.views import ProjectViewSet
from screenplay import views as sp
from production import helper, views as prod
from changes import views as ch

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
    path("api/health/", health),
    path("api/projects/<slug:slug>/screenplay/", sp.screenplay),
    path("api/projects/<slug:slug>/screenplay/imports/", sp.imports),
    path("api/projects/<slug:slug>/screenplay/import/", sp.do_import),
    path("api/projects/<slug:slug>/screenplay/fountain/", sp.fountain),
    path("api/projects/<slug:slug>/screenplay/check/", sp.script_check),
    path("api/projects/<slug:slug>/screenplay/fixes/", sp.script_fix_approve),
    path("api/projects/<slug:slug>/screenplay/fixes/group/", sp.script_fix_approve_group),
    path("api/projects/<slug:slug>/screenplay/fixes/batch/<str:batch>/", sp.script_fix_undo_batch),
    path("api/projects/<slug:slug>/screenplay/fixes/<str:issue_id>/", sp.script_fix_undo),
    path("api/projects/<slug:slug>/screenplay/scrivener-path/", sp.scrivener_path),
    path("api/projects/<slug:slug>/screenplay/save-to-scrivener/", sp.save_to_scrivener),
    re_path(r"^api/projects/(?P<slug>[-\w]+)/(?P<area>characters|sets)/$", prod.collection),
    re_path(r"^api/projects/(?P<slug>[-\w]+)/(?P<area>characters|sets)/(?P<item>[-\w]+)/spec/$", prod.spec),
    re_path(r"^api/projects/(?P<slug>[-\w]+)/(?P<area>characters|sets)/proposals/(?P<key>[-\w]+)/approve/$", prod.proposal_approve),
    re_path(r"^api/projects/(?P<slug>[-\w]+)/(?P<area>characters|sets)/proposals/(?P<key>[-\w]+)/dismiss/$", prod.proposal_dismiss),
    re_path(r"^api/projects/(?P<slug>[-\w]+)/(?P<area>characters|sets)/(?P<item>[-\w]+)/inspect/$", prod.inspect),
    re_path(r"^api/projects/(?P<slug>[-\w]+)/(?P<area>characters|sets)/(?P<item>[-\w]+)/(?P<what>update|preview)/$", prod.run),
    path("api/projects/<slug:slug>/blob/<str:h>/", prod.blob),
    path("api/projects/<slug:slug>/scenes/", prod.scenes),
    path("api/projects/<slug:slug>/scenes/<slug:item>/", prod.scene_detail),
    path("api/projects/<slug:slug>/scenes/<slug:item>/prepare/", prod.scene_prepare),
    path("api/projects/<slug:slug>/scenes/<slug:item>/links/", prod.scene_links),
    path("api/projects/<slug:slug>/scenes/<slug:item>/apply/", prod.scene_apply),
    path("api/projects/<slug:slug>/script-scenes/<uuid:scene_id>/shots/", prod.scene_shots),
    path("api/projects/<slug:slug>/script-scenes/<uuid:scene_id>/shots/propose/", prod.scene_shots_propose),
    path("api/projects/<slug:slug>/shots/<slug:shot>/create/", prod.shot_create),
    path("api/projects/<slug:slug>/shots/<slug:shot>/performance/", prod.performance),
    path("api/projects/<slug:slug>/shots/<slug:shot>/performance/<str:kind>/upload/", prod.performance_upload),
    path("api/projects/<slug:slug>/shots/<slug:shot>/performance/<str:item>/apply/", prod.performance_apply),
    path("api/projects/<slug:slug>/shots/<slug:shot>/performance/<str:item>/retarget/", prod.performance_retarget),
    path("api/projects/<slug:slug>/shots/<slug:shot>/performance/<str:item>/", prod.performance_remove),
    path("api/projects/<slug:slug>/shots/<slug:shot>/renders/", prod.shot_renders),
    path("api/projects/<slug:slug>/script-scenes/<uuid:scene_id>/render/", prod.scene_render),
    path("api/projects/<slug:slug>/script-scenes/<uuid:scene_id>/export/", prod.scene_export),
    path("api/projects/<slug:slug>/versions/", prod.file_versions),
    path("api/projects/<slug:slug>/versions/restore/", prod.file_restore),
    path("api/projects/<slug:slug>/versions/preview/", prod.version_preview),
    path("api/projects/<slug:slug>/board/", prod.review_board),
    path("api/projects/<slug:slug>/activity/", prod.activity),
    path("api/projects/<slug:slug>/continuity/", prod.continuity),
    path("api/projects/<slug:slug>/references/", prod.references),
    path("api/projects/<slug:slug>/references/<int:ref_id>/", prod.reference_retire),
    path("api/projects/<slug:slug>/references/<int:ref_id>/compare/", prod.reference_compare),
    path("api/projects/<slug:slug>/reviews/", prod.reviews),
    path("api/projects/<slug:slug>/reviews/<int:review_id>/approve/", prod.review_approve),
    path("api/projects/<slug:slug>/reviews/<int:review_id>/fix/", prod.review_fix),
    path("api/projects/<slug:slug>/reviews/<int:review_id>/rounds/", prod.review_rounds),
    path("api/helper/pair/", helper.pair),
    path("api/projects/<slug:slug>/checkout/", helper.checkout),
    path("api/projects/<slug:slug>/uploads/", helper.upload_url),
    path("api/projects/<slug:slug>/save/", helper.save),
    path("api/projects/<slug:slug>/package-state/", helper.package_state),
    path("api/projects/<slug:slug>/save-package/", helper.save_package),
    path("api/projects/<slug:slug>/style/", prod.style_view),
    path("api/projects/<slug:slug>/style/base/", prod.style_base_upload),
    path("api/projects/<slug:slug>/style/refs/", prod.style_ref_upload),
    path("api/projects/<slug:slug>/style/remove/", prod.style_remove),
    path("api/projects/<slug:slug>/style/clone/", prod.style_clone),
    path("api/projects/<slug:slug>/characters/<slug:item>/from-base/", prod.from_base),
    path("api/projects/<slug:slug>/characters/<slug:item>/rebase/", prod.rebase),
    path("api/projects/<slug:slug>/characters/<slug:item>/voice/", prod.voice),
    path("api/projects/<slug:slug>/characters/<slug:item>/voice/recordings/", prod.voice_recordings),
    path("api/projects/<slug:slug>/characters/<slug:item>/voice/recordings/remove/", prod.voice_recording_remove),
    path("api/projects/<slug:slug>/scenes/<slug:item>/look/", prod.scene_look),
    path("api/projects/<slug:slug>/changesets/", ch.project_changesets),
    path("api/changeset-items/<int:item_id>/<str:decision>/", ch.decide_item),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/", include(router.urls)),
]
