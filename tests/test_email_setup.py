"""Checks that a repository's email setup hangs together: its EMAIL.template.md is usable and
analyze-job-fit.yml wires the template, the renderer and the mail step together.

This file works unchanged in the LLM-Career-Coach repository (against examples/client) and in a
client repository (against its own root). Edit your EMAIL.template.md freely: these tests only
reject a template the renderer cannot use properly.
"""

import importlib.util
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "render-email.py"
TEMPLATE = ROOT / "EMAIL.template.md"
WORKFLOW = ROOT / ".github" / "workflows" / "analyze-job-fit.yml"

SAMPLE = {
    "REPORT": "# Job Fit Analysis\n\n**Fit score: 80%**\n\n| a | b |\n|---|---|\n| 1 | 2 |",
    "JOB": "https://example.com/careers/some-job",
    "JOB_SHORT": "https://example.com/careers/some-job",
    "RUN_URL": "https://github.com/o/r/actions/runs/1",
    "RUN_ID": "1",
    "REPOSITORY": "o/r",
    "DATE": "2026-12-19",
}


@pytest.fixture(scope="module")
def renderer():
    spec = importlib.util.spec_from_file_location("render_email", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def workflow(workflow_text) -> dict:
    return yaml.safe_load(workflow_text)


@pytest.fixture(scope="module")
def email_steps(workflow) -> list:
    return workflow["jobs"]["email"]["steps"]


def step_named(steps, name):
    return next(s for s in steps if s.get("name") == name)


class TestTemplate:
    def test_files_exist(self):
        assert TEMPLATE.is_file(), "EMAIL.template.md is missing"
        assert SCRIPT.is_file(), ".github/scripts/render-email.py is missing"

    def test_template_renders_with_every_placeholder_known(self, renderer):
        _, _, _, unknown = renderer.render(TEMPLATE.read_text(encoding="utf-8"), SAMPLE, lambda md: md)
        assert not unknown, f"Unknown placeholders in EMAIL.template.md: {sorted(unknown)}"

    def test_template_includes_the_report(self):
        text = re.sub(r"<!--.*?-->", "", TEMPLATE.read_text(encoding="utf-8"), flags=re.S)
        assert re.search(r"\{\{\s*REPORT\s*\}\}", text), "the body does not contain {{REPORT}}, so the email would not show the analysis"

    def test_rendered_email_contains_the_report_in_both_parts(self, renderer):
        _, plain, document, _ = renderer.render(TEMPLATE.read_text(encoding="utf-8"), SAMPLE, lambda md: md)
        assert "**Fit score: 80%**" in plain and "**Fit score: 80%**" in document

    def test_subject_is_one_nonempty_line(self, renderer):
        subject, *_ = renderer.render(TEMPLATE.read_text(encoding="utf-8"), SAMPLE, lambda md: md)
        assert subject and "\n" not in subject


class TestWorkflowEmailJob:
    def test_email_job_runs_after_analysis(self, workflow):
        assert workflow["jobs"]["email"]["needs"] == "analyze"

    def test_order_of_steps(self, email_steps):
        uses = [s.get("uses", "") for s in email_steps]
        assert uses[0].startswith("actions/checkout@")
        assert uses[1].startswith("actions/download-artifact@")
        assert [s.get("name") for s in email_steps[2:]] == ["Build the email", "Email the report"]

    def test_checkout_fetches_only_the_template_and_the_script(self, email_steps):
        options = email_steps[0]["with"]
        assert options["persist-credentials"] is False
        paths = options["sparse-checkout"].split()
        assert paths == ["EMAIL.template.md", ".github/scripts/render-email.py"]
        assert options["sparse-checkout-cone-mode"] is False

    def test_checkout_comes_before_the_download(self, email_steps):
        # Checkout cleans the workspace, so the report must be downloaded after it.
        assert email_steps[0]["uses"].startswith("actions/checkout@")
        assert email_steps[1]["with"]["name"] == "job-fit"

    def test_the_downloaded_artifact_is_the_one_the_analysis_uploads(self, workflow):
        upload = next(s for s in workflow["jobs"]["analyze"]["steps"] if s.get("uses", "").startswith("actions/upload-artifact@"))
        download = next(s for s in workflow["jobs"]["email"]["steps"] if s.get("uses", "").startswith("actions/download-artifact@"))
        assert upload["with"]["name"] == download["with"]["name"]

    def test_build_step_runs_the_script_with_all_inputs_from_env(self, email_steps):
        build = step_named(email_steps, "Build the email")
        assert build["run"].strip() == "python3 .github/scripts/render-email.py"
        assert set(build["env"]) == {"GH_TOKEN", "REPORT", "RUN_URL", "RUN_ID", "REPOSITORY", "JOB"}
        assert build["env"]["JOB"] == "${{ inputs.job }}"
        assert build["env"]["REPORT"] == "job-fit-analysis.md"

    def test_report_name_matches_the_file_the_action_writes(self, workflow, email_steps):
        # The action writes $RUNNER_TEMP/job-fit-analysis.md; the artifact keeps the file name.
        assert step_named(email_steps, "Build the email")["env"]["REPORT"] == "job-fit-analysis.md"

    def test_mail_step_sends_the_three_generated_files(self, email_steps):
        run = step_named(email_steps, "Email the report")["run"]
        assert "email-subject.txt" in run
        assert "email-body.md;type=text/plain" in run
        assert "email-body.html;type=text/html" in run
        assert "multipart/alternative" in run
        assert '-H "Subject: $subject"' in run

    def test_mail_step_gets_its_settings_from_secrets(self, email_steps):
        env = step_named(email_steps, "Email the report")["env"]
        assert set(env) == {"SMTP_URL", "SMTP_USERNAME", "SMTP_PASSWORD", "EMAIL_TO", "EMAIL_REPLY_TO"}
        assert all(value.startswith("${{ secrets.") for value in env.values())

    def test_user_input_never_appears_inside_a_run_script(self, workflow):
        # Passing inputs through env: keeps a pasted job posting from becoming shell code.
        for job in workflow["jobs"].values():
            for step in job["steps"]:
                assert "${{ inputs." not in step.get("run", ""), step.get("name")
                assert "${{ secrets." not in step.get("run", ""), step.get("name")

    def test_the_layout_is_not_in_the_workflow(self, workflow_text):
        for layout_marker in ("font-family", "<style", "<table", "border-collapse", "Workflow run:"):
            assert layout_marker not in workflow_text, f"{layout_marker!r} belongs in EMAIL.template.md"

    def test_workflow_permissions_stay_read_only(self, workflow):
        assert workflow["permissions"] == {"contents": "read"}


class TestWorkflowAnalysisJob:
    def test_analysis_output_is_uploaded_for_the_email_job(self, workflow):
        steps = workflow["jobs"]["analyze"]["steps"]
        analysis = next(s for s in steps if s.get("id") == "results")
        upload = next(s for s in steps if s.get("uses", "").startswith("actions/upload-artifact@"))
        assert upload["with"]["path"] == "${{ steps.results.outputs.report }}"
        assert analysis["with"]["job-description"] == "${{ inputs.job }}"
