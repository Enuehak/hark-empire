"""T101: ops.scan_tree() 오프라인 경계 테스트.

기존 test_ops.py 는 repo_scan() 경유로 로그 분리·합산을 고정한다. 여기서는
scan_tree() 를 직접 불러, 아직 고정되지 않은 캡(5/3/2)·node_modules 제외·
gitleaks 리포트 없음/깨짐·pyproject 단독 경로·docker 실패 기록만 본다.
ops.sh 를 대역으로 바꿔 실제 gitleaks/pip-audit/npm/docker 는 실행하지 않는다.
"""
import json
import os
import shlex
import tempfile

os.environ.setdefault("OUT_DIR", tempfile.mkdtemp())

import ops

PIP_CLEAN = '{"dependencies": []}'
NPM_HIGH2 = '{"metadata": {"vulnerabilities": {"high": 2}}}'


class FakeSh:
    """명령별 (rc, secs, out) 을 돌려주고 호출을 기록하는 ops.sh 대역."""

    def __init__(self, gitleaks=(0, 0, ""), pip=(0, 0, PIP_CLEAN),
                 npm=(0, 0, NPM_HIGH2), docker=(0, 0, "")):
        self.calls = []
        self.replies = {"gitleaks": gitleaks, "pip-audit": pip,
                        "npm audit": npm, "docker build": docker}

    def __call__(self, cmd, cwd=None, log=None, timeout=900, untrusted=False):
        self.calls.append({"cmd": cmd, "cwd": cwd, "log": log,
                           "timeout": timeout, "untrusted": untrusted})
        for prefix, reply in self.replies.items():
            if cmd.startswith(prefix):
                return reply(cmd) if callable(reply) else reply
        raise AssertionError(f"unexpected command: {cmd}")

    def matching(self, prefix):
        return [c for c in self.calls if c["cmd"].startswith(prefix)]


def scan(tmp_path, monkeypatch, fake, root=None, name="demo", tag="abcd1234"):
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    monkeypatch.setattr(ops, "LOGS", logs)
    monkeypatch.setattr(ops, "sh", fake)
    return ops.scan_tree("target-x", str(root or tmp_path / "tree"), name, tag)


def make(root, *relpaths):
    root.mkdir(parents=True, exist_ok=True)
    for rel in relpaths:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
    return root


def test_empty_tree_runs_only_gitleaks_and_missing_report_is_unknown(tmp_path, monkeypatch):
    root = make(tmp_path / "tree")
    fake = FakeSh(gitleaks=(2, 0, ""))
    result = scan(tmp_path, monkeypatch, fake, root)
    # 리포트 파일이 없으면 0건으로 숨기지 않고 None, rc 는 그대로 남는다.
    assert result == {"target": "target-x", "gitleaks_findings": None, "gitleaks_rc": 2}
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["log"] == "demo_gitleaks.log" and call["untrusted"] is True
    assert f"--source {shlex.quote(str(root))}" in call["cmd"]
    assert f"--report-path {tmp_path / 'logs'}/demo_gitleaks.json" in call["cmd"]


def test_gitleaks_report_count_empty_and_corrupt(tmp_path, monkeypatch):
    root = make(tmp_path / "tree")
    logs = tmp_path / "logs"
    logs.mkdir()
    report = logs / "demo_gitleaks.json"
    for content, expected in [("[]", 0), ('[{"a": 1}, {"b": 2}]', 2),
                              ("", 0), ("{broken", None), ("null", None)]:
        report.write_text(content)
        result = scan(tmp_path, monkeypatch, FakeSh(), root)
        assert result["gitleaks_findings"] == expected, content
        assert result["gitleaks_rc"] == 0


def test_scan_caps_and_node_modules_exclusion(tmp_path, monkeypatch):
    root = make(tmp_path / "tree",
                *[f"pkg{i}/requirements-{i}.txt" for i in range(7)],
                "node_modules/dep/requirements-evil.txt",
                *[f"web{i}/package-lock.json" for i in range(5)],
                "node_modules/dep/package-lock.json",
                *[f"svc{i}/Dockerfile" for i in range(4)],
                "node_modules/dep/Dockerfile")
    fake = FakeSh()
    result = scan(tmp_path, monkeypatch, fake, root)
    assert len(fake.matching("pip-audit")) == 5
    assert len(fake.matching("npm audit")) == 3
    assert len(fake.matching("docker build")) == 2
    assert all("node_modules" not in c["cmd"] and "node_modules" not in (c["cwd"] or "")
               for c in fake.calls)
    assert result["pip_audit_vulns"] == 0 and "pip_audit_unparsed" not in result
    assert result["npm_audit"] == {"high": 6}  # 캡 3개 × high 2
    assert len(result["docker_build"]) == 2
    assert all(c["untrusted"] is True for c in fake.calls)
    logs = [c["log"] for c in fake.calls]
    assert len(set(logs)) == len(logs)


def test_pyproject_only_audits_the_directory_itself(tmp_path, monkeypatch):
    root = make(tmp_path / "tree", "pyproject.toml")
    fake = FakeSh(pip=(0, 0, json.dumps({"dependencies": [{"vulns": [{"id": "X"}]}]})))
    result = scan(tmp_path, monkeypatch, fake, root)
    pip_calls = fake.matching("pip-audit")
    assert len(pip_calls) == 1
    # requirements 파일이 없으면 -r 없이 디렉터리 자체를 넘긴다.
    assert pip_calls[0]["cmd"] == (
        f"pip-audit {shlex.quote(str(root))} -f json --progress-spinner off")
    assert pip_calls[0]["log"] == "demo_pip_audit_0.log"
    assert result["pip_audit_vulns"] == 1


def test_requirements_present_skips_pyproject_directory_audit(tmp_path, monkeypatch):
    root = make(tmp_path / "tree", "pyproject.toml", "requirements.txt")
    fake = FakeSh()
    scan(tmp_path, monkeypatch, fake, root)
    pip_calls = fake.matching("pip-audit")
    assert len(pip_calls) == 1
    assert f"-r {shlex.quote(str(root / 'requirements.txt'))}" in pip_calls[0]["cmd"]


def test_npm_unparsed_lockfile_is_counted_not_hidden(tmp_path, monkeypatch):
    root = make(tmp_path / "tree", "web/package-lock.json", "admin/package-lock.json")

    fake = FakeSh()
    replies = iter([(0, 0, NPM_HIGH2), (1, 0, "npm error network")])
    fake.replies["npm audit"] = lambda cmd: next(replies)
    result = scan(tmp_path, monkeypatch, fake, root)
    assert result["npm_audit"] == {"high": 2, "unparsed": 1}
    cwds = {c["cwd"] for c in fake.matching("npm audit")}
    assert cwds == {str(root / "web"), str(root / "admin")}


def test_docker_failure_records_relative_path_secs_and_quoted_context(tmp_path, monkeypatch):
    root = make(tmp_path / "tree with space; echo pwn", "api/Dockerfile")
    fake = FakeSh(docker=(3, 7, "build failed"))
    result = scan(tmp_path, monkeypatch, fake, root, tag="deadbeef")
    assert result["docker_build"] == [
        {"dockerfile": "api/Dockerfile", "ok": False, "secs": 7}]
    docker_call = fake.matching("docker build")[0]
    assert docker_call["cmd"] == (
        f"docker build -q -f {shlex.quote(str(root / 'api' / 'Dockerfile'))} "
        f"-t empire-test-deadbeef-0 {shlex.quote(str(root / 'api'))}")
    assert docker_call["log"] == "demo_docker_0.log"
    # 공백·세미콜론이 든 경로도 gitleaks 인자로 그대로 새지 않는다.
    assert f"--source {shlex.quote(str(root))}" in fake.matching("gitleaks")[0]["cmd"]


def test_gitleaks_non_list_report_is_unknown_not_a_fabricated_count(tmp_path, monkeypatch):
    root = make(tmp_path / "tree")
    logs = tmp_path / "logs"
    logs.mkdir()
    report = logs / "demo_gitleaks.json"
    # dict 는 키 수, 문자열은 글자 수가 발견 건수로 둔갑하면 안 된다.
    for content in ['{"RuleID": "x", "File": "y"}', '"abc"', "123", "true"]:
        report.write_text(content)
        result = scan(tmp_path, monkeypatch, FakeSh(), root)
        assert result["gitleaks_findings"] is None, content


def test_gitleaks_whitespace_only_report_counts_as_empty(tmp_path, monkeypatch):
    root = make(tmp_path / "tree")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "demo_gitleaks.json").write_text("  \n\t")
    result = scan(tmp_path, monkeypatch, FakeSh(), root)
    assert result["gitleaks_findings"] == 0


def test_missing_tree_directory_runs_only_gitleaks_without_crashing(tmp_path, monkeypatch):
    fake = FakeSh(gitleaks=(1, 0, ""))
    result = scan(tmp_path, monkeypatch, fake, tmp_path / "no-such-tree")
    assert result == {"target": "target-x", "gitleaks_findings": None, "gitleaks_rc": 1}
    assert len(fake.calls) == 1
