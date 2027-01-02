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
                         "character.from_base": builders.from_base, "perf.transcribe": builders.perf_transcribe,
                         "perf.prepare": builders.perf_prepare, "perf.capture": builders.perf_capture,
                         "perf.apply": builders.perf_apply, "perf.retarget": builders.perf_retarget,
                         "render.shot": builders.render_shot,
                         "review.render": builders.review_render, "review.ai": builders.review_ai,
                         "change.motion": builders.change_motion, "character.rounds": builders.character_rounds,
                         "shot.camera": builders.shot_camera, "character.motion_tests": builders.motion_tests,
                         "character.contact_ease": builders.contact_ease,
                         "perf.eyes": builders.perf_eyes})
