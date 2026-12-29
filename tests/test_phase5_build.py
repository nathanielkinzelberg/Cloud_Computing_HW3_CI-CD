"""Phase 5 — the build job: images, log.txt line 3, passing images on.

Runs the whole job locally (see local_workflow.py), so it needs Docker.
"""

import json
import os
import tarfile

import pytest

from local_workflow import JobRunner

SERVICES = ("register", "trainer", "schedule")


def run_build(tmp, on_checkout=None):
    return JobRunner("build", tmp / "build", tmp / "artifacts", dict(os.environ),
                     on_checkout=on_checkout).run()


def log_lines(tmp):
    text = (tmp / "artifacts/log.txt/log.txt").read_text()
    assert text.endswith("\n")
    return text.splitlines()


def break_dockerfile(*services):
    def change(ws):
        for s in services:
            with open(ws / f"app/{s}/Dockerfile", "a") as f:
                f.write("\nRUN exit 1\n")
    return change


@pytest.fixture(scope="module")
def good(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("good")
    return run_build(tmp), tmp


def test_job_succeeds(good):
    runner, _ = good
    assert not runner.failed, runner.output[-3000:]


def test_log_line_3_all_built(good):
    lines = log_lines(good[1])
    assert len(lines) == 3
    assert lines[1] == "Nathaniel Kinzelberg"
    assert lines[2] == ("image register successfully built; image trainer successfully built; "
                        "image schedule successfully built;")


def test_all_images_are_in_the_artifact(good):
    archive = good[1] / "artifacts/images/images.tar.gz"
    with tarfile.open(archive) as tar:
        manifest = json.load(tar.extractfile("manifest.json"))
    tags = {t for image in manifest for t in image["RepoTags"]}
    assert tags == {f"gym-{s}:latest" for s in SERVICES}


# --- the tester may break a Dockerfile -------------------------------------

@pytest.mark.parametrize("broken", [("register",), ("trainer",), ("schedule",), SERVICES],
                         ids=lambda b: "+".join(b))
def test_failed_build(tmp_path, broken):
    runner = run_build(tmp_path, break_dockerfile(*broken))
    assert runner.failed, "job must fail so that the test job does not run"
    expected = " ".join(
        f"image {s} not able to be built;" if s in broken else f"image {s} successfully built;"
        for s in SERVICES)
    assert log_lines(tmp_path)[2:] == [expected]
    assert not (tmp_path / "artifacts/images").exists()
