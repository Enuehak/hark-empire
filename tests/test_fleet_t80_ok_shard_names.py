import swarm


def test_ok_shard_names_sorted_unique_ok_only():
    shards = [{"shard": "b", "ok": True}, {"shard": "a", "ok": True},
              {"shard": "b", "ok": True}, {"shard": "c", "ok": False}]
    assert swarm.ok_shard_names(shards) == ["a", "b"]


def test_ok_shard_names_strips_and_skips_blank():
    shards = [{"shard": "  ui  ", "ok": True}, {"shard": "   ", "ok": True},
              {"shard": "", "ok": True}]
    assert swarm.ok_shard_names(shards) == ["ui"]


def test_ok_shard_names_malformed_records_never_raise():
    assert swarm.ok_shard_names(None) == []
    assert swarm.ok_shard_names([]) == []
    assert swarm.ok_shard_names(["junk", None, {"ok": True}, {"shard": 7, "ok": True}]) == []


def test_ok_shard_names_defined_once():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(swarm))
    defs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    assert defs.count("ok_shard_names") == 1
