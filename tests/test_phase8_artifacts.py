"""Phase 8 — artifacts and failure handling across the whole workflow.

Runs all three jobs locally in the order `needs` gives (see local_workflow.py).
NOTE: like the other suites this deletes the local HW3 database volumes.
"""

import pytest

from conftest import compose
from local_workflow import JobRunner, base_env, load, secrets

OUTPUT_FILES = ("log.txt", "assn3_test_results.txt", "response.txt")


def uploads():
    return [(job, i, step) for job, spec in load()["jobs"].items()
            for i, step in enumerate(spec["steps"]) if "upload-artifact" in step.get("uses", "")]


# --- the workflow file -----------------------------------------------------

@pytest.mark.parametrize("name,jobs", [
    ("log.txt", ["build", "test"]), ("assn3_test_results.txt", ["test"]), ("response.txt", ["scheduling"]),
])
def test_output_file_is_uploaded_under_its_own_name(name, jobs):
    found = [(job, step) for job, _, step in uploads() if step["with"]["path"] == name]
    assert [job for job, _ in found] == jobs
    for _, step in found:
        assert step["with"]["name"] == name


def test_output_files_are_uploaded_even_after_a_failure():
    steps = [s for _, _, s in uploads() if s["with"]["path"] in OUTPUT_FILES]
    assert len(steps) == 4
    assert [s for s in steps if s.get("if") != "always()"] == []


def test_uploads_come_after_everything_that_writes_the_file():
    for job, i, step in uploads():
        later = [s.get("run", "") for s in load()["jobs"][job]["steps"][i + 1:]]
        assert not any(step["with"]["path"] in run for run in later)


def test_output_files_are_kept_long_enough_to_grade():
    # No retention-days means GitHub's default of 90 days
    for _, _, step in uploads():
        if step["with"]["path"] in OUTPUT_FILES:
            assert "retention-days" not in step["with"]


# --- the whole pipeline ----------------------------------------------------

def pipeline(tmp, change=None):
    """Run the jobs like GitHub does. Returns ({job: result}, {artifact names})."""
    results = {}
    for job, spec in load()["jobs"].items():
        if "needs" in spec and results[spec["needs"]] != "success":
            results[job] = "skipped"
            continue
        compose("down", "-v")               # every job gets a new machine
        runner = JobRunner(job, tmp / job, tmp / "artifacts", base_env(), secrets(), change).run()
        results[job] = "failure" if runner.failed else "success"
    compose("down", "-v")
    names = {p.name for p in (tmp / "artifacts").iterdir() if any(p.iterdir())} - {"images"}
    for f in tmp.rglob("images.tar.gz"):
        f.unlink()
    return results, names


@pytest.fixture(scope="module", autouse=True)
def restore_images():
    yield
    compose("build")        # the scenarios leave broken gym-* images behind


def test_successful_run_leaves_all_three_files(tmp_path):
    results, names = pipeline(tmp_path)
    assert results == {"build": "success", "test": "success", "scheduling": "success"}
    assert names == set(OUTPUT_FILES)
    for name in OUTPUT_FILES:
        assert (tmp_path / "artifacts" / name / name).stat().st_size > 0


def test_failed_build_leaves_the_log(tmp_path):
    def change(ws):
        with open(ws / "app/trainer/Dockerfile", "a") as f:
            f.write("\nRUN exit 1\n")
    results, names = pipeline(tmp_path, change)
    assert results == {"build": "failure", "test": "skipped", "scheduling": "skipped"}
    assert names == {"log.txt"}


def test_failed_pytest_leaves_log_and_results(tmp_path):
    def change(ws):
        with open(ws / "tests/assn3_tests.py", "a") as f:
            f.write("\n\ndef test_broken():\n    assert False\n")
    results, names = pipeline(tmp_path, change)
    assert results == {"build": "success", "test": "failure", "scheduling": "skipped"}
    assert names == {"log.txt", "assn3_test_results.txt"}
    assert (tmp_path / "artifacts/log.txt/log.txt").read_text().endswith("pytests failed;\n")
