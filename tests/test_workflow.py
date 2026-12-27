"""The CI workflow names files that exist and has the two jobs it is meant to."""

import re

import yaml

from . import program

ROOT = program.ROOT
TEXT = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
WORKFLOW = yaml.safe_load(TEXT)


def test_two_jobs() -> None:
    jobs = WORKFLOW["jobs"]
    assert set(jobs) == {"tests", "compile"}
    assert jobs["tests"]["runs-on"] == "ubuntu-latest"
    assert jobs["compile"]["runs-on"] == "windows-latest"


def test_it_asks_for_read_access_only() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read"}


def test_the_ubuntu_job_runs_the_tests_and_the_audit() -> None:
    commands = [step.get("run", "") for step in WORKFLOW["jobs"]["tests"]["steps"]]
    assert "python -m pip install -r requirements_test.txt" in commands
    assert "python -m pytest" in commands
    assert "python scripts/audit_no_secrets.py" in commands


def test_the_windows_job_uses_the_in_box_compiler_and_the_stand_in() -> None:
    job = WORKFLOW["jobs"]["compile"]
    assert job["env"]["CSC"] == r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    script = "\n".join(step.get("run", "") for step in job["steps"])
    assert r"tests\stubs\Microsoft.Kinect.Stub.cs" in script
    assert r"/r:build\Kinect.Stub.dll src\Kinect2Ha.cs" in script
    assert r"selftest\TravelProbe.cs" in script
    assert "cmd /c build.cmd" in script and "cmd /c run.cmd" in script
    # The same compiler and the same switches as build.cmd.
    build = (ROOT / "build.cmd").read_text(encoding="utf-8")
    assert job["env"]["CSC"] in build
    assert "/nologo /target:exe /platform:x64 /optimize+" in build
    assert "/nologo /target:exe /platform:x64 /optimize+" in script


def test_every_file_the_workflow_names_exists() -> None:
    script = "\n".join(
        step.get("run", "") for job in WORKFLOW["jobs"].values() for step in job["steps"]
    )
    for name in (
        "requirements_test.txt",
        "scripts/audit_no_secrets.py",
        "kinect2ha.conf.example",
        "build.cmd",
        "run.cmd",
    ):
        assert name in script, name
        assert (ROOT / name).exists(), name
    for name in re.findall(r"(?:tests|selftest|src)\\[A-Za-z0-9.\\]+\.cs", script):
        assert (ROOT / name.replace("\\", "/")).exists(), name


def test_the_expected_exit_code_without_a_sensor_is_the_programs() -> None:
    assert "return 4; }" in program.CODE.split("KinectSensor.GetDefault();")[1][:200]
    assert "if ($code -ne 4)" in TEXT
    assert '"no Kinect sensor"' in TEXT and '"[kinect2ha] no Kinect sensor"' in program.CODE


def test_the_test_requirements_are_pinned() -> None:
    lines = [
        line
        for line in (ROOT / "requirements_test.txt").read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    ]
    assert [line.split("==")[0] for line in lines] == ["pytest", "PyYAML"]
    assert all(re.fullmatch(r"[A-Za-z]+==[0-9.]+", line) for line in lines)
