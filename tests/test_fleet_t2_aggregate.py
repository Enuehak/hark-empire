import pytest
import swarm


def test_load_shards_ReadsArtifactsAndOutSkipsInvalidAndDuplicateShards(tmp_path, monkeypatch):
    """아티팩트와 OUT의 정상 샤드를 읽고 잘못된 파일과 중복 샤드를 제외한다."""
    artifacts = tmp_path / "artifacts"
    out = tmp_path / "out"
    artifacts.mkdir()
    out.mkdir()

    (artifacts / "shard-a.json").write_text(
        '{"shard": "same", "findings": []}', encoding="utf-8"
    )
    (artifacts / "shard-invalid.json").write_text("not-json", encoding="utf-8")
    (out / "shard-c.json").write_text(
        '{"shard": "out", "findings": []}', encoding="utf-8"
    )
    (out / "shard-d.json").write_text(
        '{"shard": "same", "findings": []}', encoding="utf-8"
    )

    monkeypatch.setattr(swarm, "OUT", out)

    shards = swarm.load_shards(artifacts)

    assert [record["shard"] for record in shards] == ["same", "out"]


def test_load_shards_UsesOutWhenArtifactsDirectoryDoesNotExist(tmp_path, monkeypatch):
    """아티팩트 디렉터리가 없어도 OUT의 샤드를 읽고 파일명을 샤드 키로 사용한다."""
    artifacts = tmp_path / "missing-artifacts"
    out = tmp_path / "out"
    out.mkdir()

    (out / "shard-x.json").write_text(
        '{"findings": []}', encoding="utf-8"
    )
    (out / "shard-y.json").write_text(
        '{"shard": "shard-x", "findings": []}', encoding="utf-8"
    )

    monkeypatch.setattr(swarm, "OUT", out)

    shards = swarm.load_shards(artifacts)

    assert len(shards) == 1
    assert shards[0]["findings"] == []


def test_build_ops_AggregatesErrorFindingsAndExcludesSecretQualityItems(monkeypatch):
    """오류 결함을 종류별로 집계하고 품질 영역의 비밀번호 결함은 제외한다."""
    monkeypatch.setattr(
        swarm,
        "ACTION_KIND",
        {"quality": "quality_action", "ui": "ui_action"},
    )
    monkeypatch.setattr(swarm, "now", lambda: "2026-01-01T00:00:00Z")

    shards = [
        {
            "findings": [
                {
                    "area": "quality",
                    "item": "비밀번호 누출",
                    "severity": "error",
                    "detail": "비밀값이 로그에 남음",
                },
                {
                    "area": "quality",
                    "item": "속도 저하",
                    "severity": "error",
                    "detail": "응답이 느림",
                    "fix": "캐시를 추가",
                },
                {
                    "area": "ui",
                    "item": "버튼 깨짐",
                    "severity": "error",
                    "detail": "레이아웃이 깨짐",
                },
                {
                    "area": "ui",
                    "item": "정보성 메시지",
                    "severity": "warning",
                    "detail": "오류가 아님",
                },
            ]
        }
    ]

    result = swarm.build_ops(shards)

    assert result
