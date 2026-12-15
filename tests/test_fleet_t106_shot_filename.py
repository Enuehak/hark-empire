import pytest
import shot


def test_뷰포트가_없으면_기본_파일명을_반환한다():
    assert shot.shot_filename("base", "name") == "base_name.png"


def test_뷰포트를_주면_확장자_앞에_크기를_붙인다():
    viewport = {"width": "1280", "height": "720"}
    assert shot.shot_filename("base", "name", viewport) == "base_name_1280x720.png"


def test_이름이_공백이면_shot으로_대체한다():
    assert shot.shot_filename("base", "   ") == "base_shot.png"


def test_이름의_앞뒤_공백을_제거한다():
    assert shot.shot_filename("base", "  name  ") == "base_name.png"


def test_뷰포트_크기를_정수로_변환한다():
    viewport = {"width": 800.9, "height": 600.1}
    assert shot.shot_filename("base", "name", viewport) == "base_name_800x600.png"


def test_뷰포트의_잘못된_크기는_ValueError를_발생시킨다():
    with pytest.raises(ValueError):
        shot.shot_filename("base", "name", {"width": "wide", "height": 720})
