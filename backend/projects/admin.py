from django.contrib import admin

from .models import Project, Revision


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("slug", "title", "org", "head_revision", "indexed_at")


@admin.register(Revision)
class RevisionAdmin(admin.ModelAdmin):
    list_display = ("project", "number", "message", "author", "created", "file_count")
