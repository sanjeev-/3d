from django.apps import AppConfig


class ProductionConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "production"

    def ready(self):
        from jobs.services import BUILDERS
        from . import builders
        BUILDERS.update({"agent.character": builders.agent, "agent.setting": builders.agent,
                         "derive.preview": builders.preview,
                         "derive.scene": builders.scene, "scene.apply_edits": builders.apply_edits,
                         "render.look": builders.look,
                         "script.shots": builders.shot_breakdown, "agent.shot": builders.shot_file,
                         "character.from_base": builders.from_base})
