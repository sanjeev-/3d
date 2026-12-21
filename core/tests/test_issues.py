from dolly_core import issues as I


def iss(aspect, what, where="walk"):
    return {"aspect": aspect, "severity": "high", "what": what, "where": where, "fix": ""}


def test_rephrased_issue_is_still_there_and_others_are_fixed_or_new():
    before = [iss("motion", "Knees stay bent through the whole stride", "walk, mid-stance"),
              iss("feet_contact", "Left foot slides at heel strike", "walk 40%"),
              iss("hands", "Fingers are too long", "turntable 90°")]
    after = [iss("hands", "Fingers look too long for the palm", "turntable 90 degrees"),
             iss("motion", "The knee is bent throughout the stride", "walk mid stance"),
             iss("eyes", "Eyes don't track the camera", "talk")]
    m = I.match(before, after)
    assert [p[:2] for p in m["still"]] == [[0, 1], [2, 0]]
    assert m["fixed"] == [1] and m["new"] == [2]


def test_same_words_on_another_aspect_never_match():
    m = I.match([iss("motion", "the left foot slides")], [iss("feet_contact", "the left foot slides")])
    assert m == {"fixed": [0], "still": [], "new": [0]}


def test_each_issue_pairs_once_best_first():
    before = [iss("motion", "arms swing too little"), iss("motion", "arms swing stiffly from the shoulder")]
    after = [iss("motion", "arms swing stiffly from the shoulder")]
    m = I.match(before, after)
    assert [p[:2] for p in m["still"]] == [[1, 0]] and m["fixed"] == [0] and m["new"] == []
    assert I.match([], []) == {"fixed": [], "still": [], "new": []}
    assert I.similarity(iss("face", "", ""), iss("face", "", "")) == 0
    assert I.words("Knees slides sliding strides") == I.words("knee slide slid stride")
