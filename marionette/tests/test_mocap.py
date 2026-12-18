import pytest
from marionette.mocap import CaptureFrame, Landmark, MotionCaptureClip, capture_video
from marionette.character_rig import RigProfile


def test_roundtrip_missing_and_confidence(tmp_path):
    p = Landmark(x=1, y=2, z=3, visibility=.2)
    clip = MotionCaptureClip(source='test', fps=24, frames=[
        CaptureFrame(time=0, pose=[p]*33, world_pose=[p]*33, face={'jawOpen': .4}),
        CaptureFrame(time=1/24)])
    clip.save(tmp_path/'clip.json')
    assert MotionCaptureClip.load(tmp_path/'clip.json') == clip
    assert clip.report()['pose_frames'] == 1
    assert clip.report()['mean_confident_body_landmarks'] == 0
    assert clip.frames[1].world_pose == []


@pytest.mark.parametrize('times', [[0, 0], [.2, .1]])
def test_reject_timestamp_errors(times):
    with pytest.raises(ValueError, match='increasing'):
        MotionCaptureClip(source='x', fps=24, frames=[CaptureFrame(time=t) for t in times])


@pytest.mark.parametrize('score', [float('nan'), float('inf'), -1, 1.1])
def test_reject_bad_face_weights(score):
    with pytest.raises(ValueError):
        CaptureFrame(time=0, face={'jawOpen': score})


def test_reject_partial_pose():
    with pytest.raises(ValueError):
        CaptureFrame(time=0, pose=[Landmark(x=0,y=0,z=0)])


def test_profile_reports_missing_targets():
    p = RigProfile('test', {'head':'Head', 'hips':'Hips'}, {'AA':'speech_AA'})
    assert p.validate(['Head']) == {'missing_controls':{'hips':'Hips'},
                                   'missing_speech':{'AA':'speech_AA'}}


def test_capture_fails_before_optional_imports():
    with pytest.raises(ValueError, match='stride'):
        capture_video('missing', pose_model='missing', stride=0)
    with pytest.raises(FileNotFoundError):
        capture_video('missing', pose_model='missing')
