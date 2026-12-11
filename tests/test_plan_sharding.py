import importlib.util
from pathlib import Path


PLAN_PATH = Path(__file__).resolve().parents[1] / "scripts" / "plan.py"
SPEC = importlib.util.spec_from_file_location("plan", PLAN_PATH)
plan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plan)


def test_targets_are_sharded_without_loss_or_overlap():
    targets = [f"target-{index}" for index in range(11)]

    shards = plan.shard_targets(targets, 4)

    assert len(shards) == 4
    assert [target for shard in shards for target in shard] == targets
    assert max(map(len, shards)) - min(map(len, shards)) <= 1


def test_empty_targets_produce_no_shards():
    assert plan.shard_targets([], 4) == []


def test_timeout_is_clamped_to_supported_range():
    assert plan.clamp_timeout(1) == 1
    assert plan.clamp_timeout(20) == 20
    assert plan.clamp_timeout(120) == 60
