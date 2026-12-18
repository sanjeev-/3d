import pytest

from dolly_core.importer import dolly_path


@pytest.mark.parametrize("old,new", [
    ("assets/characters/viktor.blend", "characters/viktor/viktor.blend"),
    ("assets/characters/viktor_support/tex/skin.png", "characters/viktor/support/tex/skin.png"),
    ("assets/sets/lounge.blend", "settings/lounge/lounge.blend"),
    ("assets/sets/assets/models/glass/glass.blend", "settings/_library/assets/models/glass/glass.blend"),
    ("assets/props/envelope.blend", "props/envelope.blend"),
    ("shots/sh010/sh010.blend", "scenes/sh010/sh010.blend"),
    ("shots/sh010/mocap/take_3/changed_voice.mp3", "scenes/sh010/mocap/take_3/changed_voice.mp3"),
    ("script/POC.scriv/Files/Data/x/content.rtf", "screenplay/source/POC.scriv/Files/Data/x/content.rtf"),
    ("reference/images/a.jpg", "reference/images/a.jpg"),
    ("project.yaml", "project.yaml"),
])
def test_layout(old, new):
    assert dolly_path(old) == new
