"""quality_gate 회귀 테스트 (pytest). 실행: python3 -m pytest tests/test_quality_gate.py -q"""
import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location(
    "quality_gate", pathlib.Path(__file__).parent.parent / "scripts" / "quality_gate.py")
qg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(qg)


def test_contrast_black_white_is_21():
    assert abs(qg.contrast_ratio("#000000", "#ffffff") - 21.0) < 0.01


def test_contrast_body_text_meets_45():
    # 토큰: 본문 #eef2ff on ink #070a11, 보조 #b7c1d6 on ink
    assert qg.contrast_ratio("#eef2ff", "#070a11") >= 4.5
    assert qg.contrast_ratio("#b7c1d6", "#070a11") >= 4.5


def test_secret_patterns_detect_without_echoing_value():
    fake = "sk-" + "A" * 32  # 실제 비밀 아님. 조립해 스캐너 오탐을 피한다.
    assert qg.find_secrets(f"key={fake}") == ["openai-style-key"]
    assert qg.find_secrets("normal text, no secrets") == []


def test_scan_paths_flags_hardcoded_color(tmp_path):
    css = tmp_path / "x.css"
    css.write_text(".a { color: #ff0000; }\n", encoding="utf-8")
    out = qg.scan_paths([tmp_path])
    assert out["hardcoded_colors"] and out["secrets"] == []


def test_scan_paths_allows_token_file(tmp_path):
    css = tmp_path / "premium-tokens.css"
    css.write_text(":root { --ink: #070a11; }\n", encoding="utf-8")
    assert qg.scan_paths([tmp_path])["hardcoded_colors"] == []
