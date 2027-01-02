"""The Board's motion issues by kind, from a shot's Scene sheet motion (dolly_worker.scene._kinds)."""
from dolly_worker.scene import _kinds


def test_a_shots_motion_issues_by_kind_over_its_characters():
    motion = {"CHAR • Viktor": {"issue_kinds": {"foot_slap": 2, "toe_drag": 1}},
              "CHAR • Mira": {"issue_kinds": {"foot_slap": 1}},
              "CHAR • Bob": {"skipped": "no rig"},
              "CHAR • Old": {"issue_count": 3}}                  # a check from before the kinds: not counted by kind
    assert _kinds(motion) == {"foot_slap": 3, "toe_drag": 1}
    assert _kinds({}) == {}
