"""The AI reviewer's prompt (no Blender, no AI call): the motion check of the walk and each test goes in as measured
text, with the frames, and each still says which frame it is of."""
from dolly_core import motioncheck as mc
from dolly_worker import review as rv

from .test_agent import LocalStore

POP = {"kind": "joint_pop", "joint": "L knee", "frame": 26, "value": 41.0, "unit": "deg", "severity": "medium",
       "text": "left knee pops at frame 26 (the angle jumps +12° then -11°)"}
SLIDE = {"kind": "foot_slide", "joint": "R foot", "frame": 40, "value": 34.0, "unit": "mm", "severity": "high",
         "text": "right foot slides 34 mm at frame 40 (heel, planted frames 36–52)"}
INSIDE = {"kind": "hand_in_body", "joint": "L wrist", "frame": 30, "frames": [30, 44], "value": 25.0, "unit": "mm",
          "severity": "medium", "text": "left hand inside the torso, frames 30–44 (up to 25 mm deep)"}


def walk_check(issues):
    res = {"fps": 24, "frames": [1, 120], "issues": list(issues), "issue_count": len(issues), "ok": not issues,
           "feet": {"L": {"contacts": [[1, 20], [49, 70]], "max_slide_mm": 3.0}, "R": {"contacts": [[36, 52]], "max_slide_mm": 34.0}},
           "joints": {"L knee": {"min_deg": 120.0, "max_deg": 178.0}}, "hips": {"path_m": 4.1, "speed_m_s": 0.83, "bob_cm": 3.2},
           "hands_in_body": []}
    res["summary"] = mc.summary(res)
    return res


def test_the_prompt_carries_the_measured_issues_with_their_frames():
    motion = {"walk": walk_check([SLIDE, POP]), "test_turn": walk_check([INSIDE]), "test_talk": {"skipped": "no rig"}}
    p = rv.review_prompt("Male (base model)", "", ["- walk_01.png: walk, frame 1 (still 1 of 6)"], motion)
    assert "MEASURED" in p and "trust the numbers" in p and "use the stills for the look" in p
    assert "The walk, frames 1–120: 1 foot slide, 1 joint pop: right foot slides 34 mm at frame 40" in p
    assert "- [high] right foot slides 34 mm at frame 40" in p and "- [medium] left knee pops at frame 26" in p
    assert "The turn in place test, frames 1–120" in p and "left hand inside the torso, frames 30–44" in p
    assert "The talk test: not measured (no rig)." in p
    assert p.index("Read EVERY one") < p.index("MEASURED") < p.index("Answer with the structured review only.")
    assert "Score motion and feet_contact so\nthey agree with the numbers" in p


def test_a_clean_check_says_so_and_no_check_leaves_the_prompt_as_it_was():
    p = rv.review_prompt("Zen", "a note", [], {"walk": walk_check([])})
    assert "The walk, frames 1–120: No foot slide, pops or flipped knees" in p and "hands: clear" in p
    plain = rv.review_prompt("Zen", "a note", ["- x.png: x"])
    assert "MEASURED" not in plain and "Notes from the filmmaker: a note" in plain and plain.endswith("structured review only.")


def test_run_ai_review_lists_each_still_by_its_frame(tmp_path, monkeypatch):
    store = LocalStore(tmp_path / "blobs")
    stills = [store.put_bytes(f"w{i}".encode()) for i in range(3)]
    turn = [store.put_bytes(f"t{i}".encode()) for i in range(2)]
    asked = {}

    def ask_json(prompt, schema, files_dir, model):
        asked["prompt"], asked["files"] = prompt, sorted(p.name for p in files_dir.iterdir())
        return {"verdict": "close", "summary": "", "scores": {}, "issues": [], "strengths": []}, {"cost_usd": 0.0}

    monkeypatch.setattr("dolly_worker.claude_cli.ask_json", ask_json)
    out = rv.run_ai_review(store=store, images={"walk": stills, "test_turn": turn}, refs=[], name="Zen",
                           motion={"walk": walk_check([POP])}, frames={"walk": [1, 60, 120]})
    p = asked["prompt"]
    assert "- walk_02.png: walk, frame 60 (still 2 of 3)" in p
    assert "- test_turn_01.png: turn in place motion test" in p and "frame 1 of 2 (evenly spaced)" in p   # no frames given
    assert "left knee pops at frame 26" in p and asked["files"] == ["test_turn_01.png", "test_turn_02.png",
                                                                    "walk_01.png", "walk_02.png", "walk_03.png"]
    assert out["verdict"] == "close"
