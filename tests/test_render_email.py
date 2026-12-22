"""Tests for .github/scripts/render-email.py, which builds the job-fit email from
EMAIL.template.md.

This file works unchanged in the LLM-Career-Coach repository (against examples/client) and in a
client repository (against its own root): the script is found relative to this file.
"""

import importlib.util
import os
import runpy
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "render-email.py"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("render_email", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fake_html(markdown: str) -> str:
    return "<div>" + markdown + "</div>"


VALUES = {
    "REPORT": "# Job Fit Analysis\n\n**Fit score: 80%**",
    "JOB": "Senior SDET",
    "JOB_SHORT": "Senior SDET",
    "RUN_URL": "https://github.com/o/r/actions/runs/1",
    "RUN_ID": "1",
    "REPOSITORY": "o/r",
    "DATE": "2026-12-19",
}


def make_gh(directory: Path, body: str) -> None:
    """Puts a stand-in `gh` first on PATH. body is the shell script's content."""
    gh = directory / "gh"
    gh.write_text("#!/usr/bin/env bash\n" + body + "\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)


# A gh that checks how it is called, then "renders" the Markdown file it is given.
FAKE_GH_OK = r'''
[ "$1 $2 $3 $4 $5 $6" = "api --method POST markdown -f mode=markdown" ] || { echo "bad args: $*" >&2; exit 2; }
file="${@: -1}"; file="${file#text=@}"
printf '<p>%s</p>' "$(tr '\n' ' ' < "$file")"
'''


class TestParseTemplate:
    def test_subject_style_and_body_are_separated(self, mod):
        subject, css, body = mod.parse_template(
            "<!-- note -->\nSubject: Hi {{JOB_SHORT}}\n\n<style>p { color: red; }</style>\n\nBody {{REPORT}}\n"
        )
        assert subject == "Hi {{JOB_SHORT}}"
        assert css == "p { color: red; }"
        assert body == "Body {{REPORT}}\n"

    def test_comments_are_removed_even_when_multiline(self, mod):
        _, _, body = mod.parse_template("<!--\nSubject: no\n{{REPORT}}\n-->\nHello\n")
        assert body == "Hello\n"

    def test_subject_keyword_is_case_insensitive(self, mod):
        subject, _, body = mod.parse_template("SUBJECT:   Loud  \n\nbody\n")
        assert subject == "Loud" and body == "body\n"

    def test_missing_subject_uses_default(self, mod):
        subject, _, body = mod.parse_template("Just a body\n")
        assert subject == mod.DEFAULT_SUBJECT and body == "Just a body\n"

    def test_empty_subject_uses_default_and_line_is_not_body(self, mod):
        subject, _, body = mod.parse_template("Subject:\n\nbody\n")
        assert subject == mod.DEFAULT_SUBJECT and body == "body\n"

    def test_subject_must_come_first(self, mod):
        subject, _, body = mod.parse_template("Intro\nSubject: not a header\n")
        assert subject == mod.DEFAULT_SUBJECT
        assert "Subject: not a header" in body

    def test_subject_after_style_block_still_counts_as_first(self, mod):
        subject, _, _ = mod.parse_template("<style>a{}</style>\nSubject: After style\n\nbody\n")
        assert subject == "After style"

    def test_missing_style_uses_default_css(self, mod):
        _, css, _ = mod.parse_template("Subject: s\n\nbody\n")
        assert css == mod.DEFAULT_STYLE

    def test_several_style_blocks_are_joined_in_order(self, mod):
        _, css, body = mod.parse_template("<style>a{}</style>\nx\n<STYLE type=\"text/css\">b{}</STYLE>\n")
        assert css == "a{}\nb{}" and body == "x\n"

    def test_crlf_template(self, mod):
        subject, _, body = mod.parse_template("Subject: s\r\n\r\nbody\r\n")
        assert subject == "s" and body == "body\n"

    def test_empty_template(self, mod):
        subject, css, body = mod.parse_template("")
        assert subject == mod.DEFAULT_SUBJECT and css == mod.DEFAULT_STYLE and body == "\n"


class TestFill:
    def test_replaces_placeholders_with_optional_spaces(self, mod):
        assert mod.fill("{{RUN_ID}} / {{ RUN_ID }}", {"RUN_ID": "7"}) == "7 / 7"

    def test_values_are_not_expanded_again(self, mod):
        # A job posting that happens to contain "{{REPORT}}" must stay literal.
        assert mod.fill("{{JOB}} {{REPORT}}", {"JOB": "{{REPORT}}", "REPORT": "R"}) == "{{REPORT}} R"

    def test_unknown_names_are_kept_and_reported(self, mod):
        unknown = set()
        assert mod.fill("a {{NOPE}} b", {}, unknown) == "a {{NOPE}} b"
        assert unknown == {"NOPE"}

    def test_unknown_names_are_kept_when_not_collecting(self, mod):
        assert mod.fill("a {{NOPE}} b", {}) == "a {{NOPE}} b"

    def test_lowercase_names_are_not_placeholders(self, mod):
        assert mod.fill("{{job}}", {"JOB": "x"}) == "{{job}}"


class TestHelpers:
    def test_one_line_collapses_all_whitespace(self, mod):
        assert mod.one_line(" a \n\t b\r\nc ") == "a b c"

    def test_job_short_takes_first_nonblank_line(self, mod):
        assert mod.job_short("\n\n  Engineer   II \nmore") == "Engineer II"

    def test_job_short_truncates_long_lines(self, mod):
        short = mod.job_short("x" * 200)
        assert len(short) == mod.JOB_SHORT_MAX and short.endswith("...")

    def test_job_short_keeps_a_line_of_exactly_the_maximum(self, mod):
        line = "y" * mod.JOB_SHORT_MAX
        assert mod.job_short(line) == line

    def test_job_short_of_nothing_is_empty(self, mod):
        assert mod.job_short("") == "" and mod.job_short(" \n \n") == ""

    def test_subject_is_a_single_line(self, mod):
        assert mod.encode_subject("a\r\nBcc: evil@example.com") == "a Bcc: evil@example.com"

    def test_subject_is_cut_to_the_maximum(self, mod):
        assert len(mod.encode_subject("s" * 1000)) == mod.SUBJECT_MAX

    def test_non_ascii_subject_is_encoded_on_one_line(self, mod):
        encoded = mod.encode_subject("Ingénieur logiciel " * 6)
        assert "\n" not in encoded and encoded.isascii()
        assert encoded.startswith("=?utf-8?")

    def test_build_values_covers_every_placeholder(self, mod):
        values = mod.build_values(
            {"JOB": "  Dev\nmore  ", "RUN_URL": "u", "RUN_ID": "3", "REPOSITORY": "o/r"}, "\nREPORT TEXT\n\n"
        )
        assert values["REPORT"] == "REPORT TEXT"
        assert values["JOB"] == "Dev\nmore" and values["JOB_SHORT"] == "Dev"
        assert (values["RUN_URL"], values["RUN_ID"], values["REPOSITORY"]) == ("u", "3", "o/r")
        assert len(values["DATE"]) == 10 and values["DATE"][4] == "-"

    def test_build_values_with_an_empty_environment(self, mod):
        values = mod.build_values({}, "")
        assert values["JOB"] == "" and values["JOB_SHORT"] == "" and values["RUN_URL"] == ""
        assert set(values) == set(VALUES)


class TestRender:
    TEMPLATE = (
        "Subject: Fit for {{JOB_SHORT}}\n\n<style>b { color: blue; }</style>\n\n"
        "Run: {{RUN_URL}}\n\n**Job:** {{JOB}}\n\n{{REPORT}}\n"
    )

    def test_plain_text_part(self, mod):
        subject, plain, _, unknown = mod.render(self.TEMPLATE, VALUES, fake_html)
        assert subject == "Fit for Senior SDET"
        assert plain.startswith("Run: https://github.com/o/r/actions/runs/1\n")
        assert "**Fit score: 80%**" in plain
        assert "<style>" not in plain and not unknown

    def test_html_part_has_style_and_rendered_body(self, mod):
        _, _, doc, _ = mod.render(self.TEMPLATE, VALUES, fake_html)
        assert doc.startswith("<!DOCTYPE html>") and doc.endswith("</body></html>\n")
        assert "b { color: blue; }" in doc
        assert "<div>Run: https://github.com/o/r/actions/runs/1" in doc

    def test_job_text_is_escaped_in_html_but_not_in_plain(self, mod):
        values = dict(VALUES, JOB="<script>alert(1)</script> & more")
        _, plain, doc, _ = mod.render(self.TEMPLATE, values, fake_html)
        assert "<script>alert(1)</script> & more" in plain
        assert "<script>" not in doc
        assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in doc

    def test_multiline_job_does_not_leak_into_subject(self, mod):
        values = dict(VALUES, JOB="Line one\nBcc: x@example.com", JOB_SHORT="Line one")
        subject, _, _, _ = mod.render("Subject: {{JOB}}\n\n{{REPORT}}\n", values, fake_html)
        assert subject == "Line one Bcc: x@example.com"

    def test_unknown_placeholder_reported(self, mod):
        *_, unknown = mod.render("Subject: s\n\n{{TYPO}}\n", VALUES, fake_html)
        assert unknown == {"TYPO"}

    def test_unknown_placeholder_in_subject_reported(self, mod):
        *_, unknown = mod.render("Subject: {{TYPO}}\n\nbody\n", VALUES, fake_html)
        assert unknown == {"TYPO"}

    def test_default_template_renders_without_unknowns(self, mod):
        subject, plain, doc, unknown = mod.render(mod.DEFAULT_TEMPLATE, VALUES, fake_html)
        assert subject == "Job fit analysis: https://github.com/o/r/actions/runs/1"
        assert "Fit score: 80%" in plain and "Fit score: 80%" in doc and not unknown


class TestGithubMarkdownToHtml:
    def test_calls_gh_with_the_markdown_in_a_file_and_removes_it(self, mod, monkeypatch):
        seen = {}

        def fake_run(cmd, **kwargs):
            seen["cmd"], seen["kwargs"] = cmd, kwargs
            path = cmd[-1].removeprefix("text=@")
            seen["path"], seen["content"] = path, Path(path).read_text(encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="<h1>Hi</h1>", stderr="")

        monkeypatch.setattr(mod.subprocess, "run", fake_run)
        assert mod.github_markdown_to_html("# Hi ünï") == "<h1>Hi</h1>"
        assert seen["cmd"][:7] == ["gh", "api", "--method", "POST", "markdown", "-f", "mode=markdown"]
        assert seen["cmd"][7] == "-F"
        assert seen["content"] == "# Hi ünï"
        assert seen["kwargs"]["check"] is True
        assert not Path(seen["path"]).exists()

    def test_temp_file_is_removed_when_gh_fails(self, mod, monkeypatch):
        paths = []

        def failing_run(cmd, **kwargs):
            paths.append(cmd[-1].removeprefix("text=@"))
            raise subprocess.CalledProcessError(1, cmd, stderr="nope")

        monkeypatch.setattr(mod.subprocess, "run", failing_run)
        with pytest.raises(subprocess.CalledProcessError):
            mod.github_markdown_to_html("x")
        assert not Path(paths[0]).exists()

    def test_with_a_real_subprocess(self, mod, tmp_path, monkeypatch):
        make_gh(tmp_path, FAKE_GH_OK)
        monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
        assert mod.github_markdown_to_html("# Hello\n\nthere") == "<p># Hello  there</p>"


class TestMain:
    def env(self, tmp_path, **extra):
        report = tmp_path / "job-fit-analysis.md"
        report.write_text("# Job Fit Analysis\n\nBody\n", encoding="utf-8")
        return {"REPORT": str(report), "JOB": "https://example.com/job", "RUN_URL": "https://x/1",
                "RUN_ID": "1", "REPOSITORY": "o/r", "OUT_DIR": str(tmp_path / "out"),
                "EMAIL_TEMPLATE": str(tmp_path / "EMAIL.template.md"), **extra}

    def test_uses_the_repository_template_when_present(self, mod, tmp_path, capsys):
        (tmp_path / "EMAIL.template.md").write_text("Subject: Mine {{RUN_ID}}\n\nHello\n\n{{REPORT}}\n")
        assert mod.main(self.env(tmp_path), fake_html) == 0
        out = tmp_path / "out"
        assert (out / "email-subject.txt").read_text() == "Mine 1\n"
        assert (out / "email-body.md").read_text().startswith("Hello\n")
        assert "<div>Hello" in (out / "email-body.html").read_text()
        printed = capsys.readouterr().out
        assert "Using " in printed and "Subject: Mine 1" in printed

    def test_falls_back_to_builtin_default(self, mod, tmp_path, capsys):
        assert mod.main(self.env(tmp_path), fake_html) == 0
        assert "built-in default" in capsys.readouterr().out
        assert (tmp_path / "out" / "email-subject.txt").read_text() == "Job fit analysis: https://x/1\n"

    def test_unknown_placeholders_warn_but_still_send(self, mod, tmp_path, capsys):
        (tmp_path / "EMAIL.template.md").write_text("Subject: s\n\n{{ZED}} {{ALPHA}}\n\n{{REPORT}}\n")
        assert mod.main(self.env(tmp_path), fake_html) == 0
        out = capsys.readouterr().out
        assert out.index("{{ALPHA}}") < out.index("{{ZED}}")  # reported in sorted order
        assert out.count("::warning::Unknown placeholder") == 2

    def test_creates_the_output_folder(self, mod, tmp_path):
        assert mod.main(self.env(tmp_path, OUT_DIR=str(tmp_path / "a" / "b")), fake_html) == 0
        assert (tmp_path / "a" / "b" / "email-body.html").is_file()

    def test_out_dir_defaults_to_the_current_folder(self, mod, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        env = self.env(tmp_path)
        del env["OUT_DIR"]
        assert mod.main(env, fake_html) == 0
        assert (tmp_path / "email-subject.txt").is_file()

    def test_template_path_defaults_to_email_template_in_the_current_folder(self, mod, tmp_path, monkeypatch, capsys):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "EMAIL.template.md").write_text("Subject: Default path\n\n{{REPORT}}\n")
        env = self.env(tmp_path)
        del env["EMAIL_TEMPLATE"]
        assert mod.main(env, fake_html) == 0
        assert (tmp_path / "out" / "email-subject.txt").read_text() == "Default path\n"

    def test_reads_the_real_environment_when_none_is_given(self, mod, tmp_path, monkeypatch):
        for key, value in self.env(tmp_path).items():
            monkeypatch.setenv(key, value)
        make_gh(tmp_path, FAKE_GH_OK)
        monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
        assert mod.main() == 0
        assert (tmp_path / "out" / "email-body.html").read_text().count("<p>") == 1

    @pytest.mark.parametrize("report", [None, "", "does-not-exist.md"])
    def test_missing_report_fails_with_an_error_annotation(self, mod, tmp_path, capsys, report):
        env = self.env(tmp_path)
        if report is None:
            del env["REPORT"]
        else:
            env["REPORT"] = str(tmp_path / report) if report else ""
        assert mod.main(env, fake_html) == 1
        assert "::error::REPORT must be the path of the report" in capsys.readouterr().out
        assert not (tmp_path / "out").exists()

    def test_gh_failure_is_reported_as_an_error_not_a_traceback(self, mod, tmp_path, capsys, monkeypatch):
        make_gh(tmp_path, 'echo "HTTP 401: Bad credentials" >&2; exit 1')
        monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
        assert mod.main(self.env(tmp_path)) == 1
        out = capsys.readouterr().out
        assert "::error::Could not convert the email to HTML" in out and "Bad credentials" in out
        assert not (tmp_path / "out" / "email-body.html").exists()

    def test_gh_missing_is_reported_as_an_error(self, mod, tmp_path, capsys, monkeypatch):
        monkeypatch.setenv("PATH", str(tmp_path))  # an empty folder: no gh
        assert mod.main(self.env(tmp_path)) == 1
        assert "::error::Could not convert the email to HTML" in capsys.readouterr().out

    def test_gh_error_text_is_one_line_and_bounded(self, mod, tmp_path, capsys):
        def to_html(_markdown):
            raise subprocess.CalledProcessError(1, "gh", stderr="line one\n" + "z" * 2000)

        assert mod.main(self.env(tmp_path), to_html) == 1
        error_line = [l for l in capsys.readouterr().out.splitlines() if l.startswith("::error::Could not")]
        assert len(error_line) == 1
        assert len(error_line[0]) < 700


class TestRunAsScript:
    def test_exit_status_is_main_result(self, tmp_path, monkeypatch):
        report = tmp_path / "r.md"
        report.write_text("# R\n", encoding="utf-8")
        make_gh(tmp_path, FAKE_GH_OK)
        monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
        for key, value in {"REPORT": str(report), "JOB": "j", "RUN_URL": "u", "RUN_ID": "1",
                           "REPOSITORY": "o/r", "OUT_DIR": str(tmp_path / "out")}.items():
            monkeypatch.setenv(key, value)
        monkeypatch.delenv("EMAIL_TEMPLATE", raising=False)
        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(str(SCRIPT), run_name="__main__")
        assert exit_info.value.code == 0
        assert (tmp_path / "out" / "email-subject.txt").read_text() == "Job fit analysis: u\n"

    def test_exit_status_is_one_when_the_report_is_missing(self, tmp_path, monkeypatch):
        monkeypatch.setenv("REPORT", str(tmp_path / "nope.md"))
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(str(SCRIPT), run_name="__main__")
        assert exit_info.value.code == 1
