from django.conf import settings
from django.db import models

from jobs.models import Job
from projects.models import Project


class DerivedFile(models.Model):
    """A cached derivative of one source file (by hash): its preview render or inspection. Regenerated on demand."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="derived")
    source_hash = models.CharField(max_length=64, db_index=True)
    kind = models.CharField(max_length=20)              # preview | inspect
    blob = models.CharField(max_length=64)
    job = models.ForeignKey(Job, null=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "source_hash", "kind"], name="one_derivative_per_kind")]


class Shot(models.Model):
    """One shot of a script scene: a contiguous range of the scene's script elements (the script stays the source of
    truth) and, once created, the shot file scenes/<slug>/<slug>.blend."""
    class Status(models.TextChoices):
        PROPOSED = "proposed"
        APPROVED = "approved"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="shots")
    scene_id = models.UUIDField(db_index=True)                 # ScriptScene.dolly_id (stable across imports)
    order = models.PositiveIntegerField()
    slug = models.SlugField(max_length=80)
    start = models.PositiveIntegerField()                      # element positions in the scene, inclusive
    end = models.PositiveIntegerField()
    text_hash = models.CharField(max_length=64)                # of those elements when the shot was saved
    title = models.CharField(max_length=300, blank=True)
    size = models.CharField(max_length=40, blank=True)
    characters = models.JSONField(default=list, blank=True)
    description = models.TextField(blank=True)
    frames = models.PositiveIntegerField(default=48)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PROPOSED)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)  # when its shot list was approved (who: approved_by)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["scene_id", "order"]
        constraints = [models.UniqueConstraint(fields=["project", "slug"], name="one_shot_per_slug")]


class Render(models.Model):
    """An EEVEE render of a shot: an MP4 for watching in Dolly and a ProRes .mov (with audio) for DaVinci Resolve.
    Renders are outputs, not project files: they're blobs referenced here, tied to the shot version they show."""
    class Quality(models.TextChoices):
        PREVIEW = "preview"
        FINAL = "final"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="renders")
    shot = models.SlugField(max_length=80, db_index=True)
    quality = models.CharField(max_length=10, choices=Quality.choices)
    source = models.CharField(max_length=64)                  # the shot's cache key when rendered (stale if it changes)
    first = models.IntegerField()
    last = models.IntegerField()
    fps = models.FloatField(default=24)
    job = models.ForeignKey(Job, null=True, on_delete=models.SET_NULL)
    outputs = models.JSONField(default=dict, blank=True)     # mp4, mov, wav, poster, gpus, mov_bytes
    on_twos = models.BooleanField(default=False)             # asked to animate on twos (Style's default, or the Render checkbox)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]


class Review(models.Model):
    """A review of one version of a base model or character (VISION.md: the realism standard): review renders, the
    AI reviewer's notes, and the filmmaker's approval of that version as the look."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="reviews")
    target = models.CharField(max_length=200, db_index=True)    # style/base/<type> | characters/<slug>
    blend_hash = models.CharField(max_length=64)               # the version reviewed
    notes = models.TextField(blank=True)                       # the filmmaker's notes for the reviewer
    render_job = models.ForeignKey(Job, null=True, on_delete=models.SET_NULL, related_name="+")
    ai_job = models.ForeignKey(Job, null=True, on_delete=models.SET_NULL, related_name="+")
    renders = models.JSONField(default=dict, blank=True)       # videos, stills, expressions, report
    ai = models.JSONField(default=dict, blank=True)            # verdict, summary, scores, issues, strengths, usage
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    approved_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    # a review of an agent's *proposed* version (not yet in the project): the change item it reviews, and the review
    # whose issues the agent was asked to fix
    item = models.ForeignKey("changes.ChangesetItem", null=True, blank=True, on_delete=models.CASCADE, related_name="reviews")
    fix_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="fix_reviews")

    class Meta:
        ordering = ["-created"]


class DismissedProposal(models.Model):
    """A proposal from the script (a character or set it needs) that the filmmaker dismissed: it stays out of the
    proposals list until restored. Keyed by the proposal's key (the slug of the script's name for it)."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="dismissed_proposals")
    kind = models.CharField(max_length=20)                     # character | setting
    key = models.CharField(max_length=200)
    name = models.CharField(max_length=300)                    # as the script has it, for the dismissed list
    dismissed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]
        constraints = [models.UniqueConstraint(fields=["project", "kind", "key"], name="one_dismissal_per_proposal")]


class ReferenceStill(models.Model):
    """An approved reference still of one view of a character, set or base model (a golden image): later renders of
    the same view are compared with it (dolly_core.stylecheck). Approving a new one for a view retires the old one,
    which stays for history."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="reference_stills")
    target = models.CharField(max_length=200, db_index=True)    # characters/<slug> | settings/<slug> | style/base/<type>
    view = models.CharField(max_length=60)                      # e.g. three_quarter, front, side, camera
    blob = models.CharField(max_length=64)                      # the PNG
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    source_hash = models.CharField(max_length=64, blank=True)   # the .blend version it shows, when known
    notes = models.TextField(blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)
    retired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["target", "view", "-created"]
        constraints = [models.UniqueConstraint(fields=["project", "target", "view"], condition=models.Q(retired_at__isnull=True),
                                               name="one_active_reference_per_view")]


class StyleComparison(models.Model):
    """A still compared with a reference: the scores and a heat map of where it differs. Report only."""
    reference = models.ForeignKey(ReferenceStill, on_delete=models.CASCADE, related_name="comparisons")
    candidate = models.CharField(max_length=64)                 # the new still (PNG blob)
    source_hash = models.CharField(max_length=64, blank=True)   # the .blend version it shows, when known
    metrics = models.JSONField(default=dict)                    # score, ssim, delta_e, changed, size
    heat_map = models.CharField(max_length=64)
    job = models.ForeignKey(Job, null=True, blank=True, on_delete=models.SET_NULL)   # the render that made it, later
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]


class ShotNote(models.Model):
    """A note on a shot (VISION.md: shot-level notes and approvals, so nothing slips): who wrote it, when, and whether
    it's resolved. Notes are about the shot, not a file version, so they stay through changes until resolved."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="shot_notes")
    shot = models.SlugField(max_length=80, db_index=True)
    text = models.TextField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created", "id"]


class ShotApproval(models.Model):
    """'Approve this shot': who approved which version of the shot file. It holds only while the file is that version
    (a change to the shot file clears it); earlier approvals stay as history."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="shot_approvals")
    shot = models.SlugField(max_length=80, db_index=True)
    blend_hash = models.CharField(max_length=64)
    revision = models.PositiveIntegerField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(auto_now_add=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-approved_at", "-id"]
