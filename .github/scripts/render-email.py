#!/usr/bin/env python3
"""Builds the job-fit email from EMAIL.template.md.

Used by the "Build the email" step of analyze-job-fit.yml, so the layout of the
email can be changed by editing the template alone. Standard library only; the
GitHub CLI ("gh") is used to render Markdown to HTML.

Configured through environment variables (set by the workflow):
  REPORT          path of the Markdown report (required)
  JOB             the job posting URL or text
  RUN_URL, RUN_ID, REPOSITORY
  EMAIL_TEMPLATE  path of the template (default: EMAIL.template.md)
  OUT_DIR         where to write the results (default: .)
  GH_TOKEN        for "gh api markdown"

Writes to OUT_DIR:
  email-subject.txt  ready to use as a Subject header (one line, encoded if needed)
  email-body.md      the plain-text part
  email-body.html    the HTML part

If the template file does not exist, the built-in default (a copy of
templates/EMAIL.template.md) is used, so a missing file never breaks the workflow.
"""
import email.header
import html
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_TEMPLATE = r'''<!--
EMAIL.template.md: the layout of the job-fit email. Edit this file, not the workflow.
Everything inside an HTML comment like this one is removed before the email is built.

SUBJECT
  The first line that is not a comment, style block or blank must be "Subject: ...".
  Leave it out and the subject becomes "Job fit analysis: <workflow run URL>".

STYLE
  Put CSS in one <style> block anywhere in the file. It is used for the HTML email only,
  and removed from the plain-text email.

BODY
  Everything else is Markdown. The HTML email is that Markdown rendered by GitHub, so tables,
  headings, lists and links work. The plain-text email is the same Markdown, unrendered.

PLACEHOLDERS (written {{NAME}}; any other name is left as typed, with a warning in the log)
  {{REPORT}}      The whole job-fit report, as Markdown.
  {{JOB}}         The job posting URL or text you entered (may be many lines).
  {{JOB_SHORT}}   The first line of {{JOB}}, at most 80 characters. Safe in the subject.
  {{RUN_URL}}     Link to this workflow run.
  {{RUN_ID}}      Number of this workflow run.
  {{REPOSITORY}}  owner/name of the repository that ran the workflow.
  {{DATE}}        Date of the run, UTC, as YYYY-MM-DD.
-->
Subject: Job fit analysis: {{RUN_URL}}

<style>
body { font-family: Arial, sans-serif; line-height: 1.5; }
table { border-collapse: collapse; }
th, td { border: 1px solid #ccc; padding: 6px 10px; }
</style>

Workflow run: {{RUN_URL}}

**Job:** {{JOB}}

---

{{REPORT}}
'''

DEFAULT_SUBJECT = "Job fit analysis: {{RUN_URL}}"
DEFAULT_STYLE = (
    "body { font-family: Arial, sans-serif; line-height: 1.5; }\n"
    "table { border-collapse: collapse; }\n"
    "th, td { border: 1px solid #ccc; padding: 6px 10px; }"
)
JOB_SHORT_MAX = 80
SUBJECT_MAX = 200

PLACEHOLDER = re.compile(r"\{\{\s*([A-Z_]+)\s*\}\}")
COMMENT = re.compile(r"<!--.*?-->", re.S)
STYLE = re.compile(r"<style[^>]*>(.*?)</style>", re.S | re.I)
SUBJECT_LINE = re.compile(r"^[ \t]*Subject:[ \t]*(.*)$", re.I)


def parse_template(text: str):
    """Returns (subject_template, css, body_template)."""
    text = COMMENT.sub("", text.replace("\r\n", "\n"))
    css = "\n".join(m.strip() for m in STYLE.findall(text))
    text = STYLE.sub("", text).lstrip("\n")
    subject = DEFAULT_SUBJECT
    first, _, rest = text.partition("\n")
    match = SUBJECT_LINE.match(first)
    if match:
        subject = match.group(1).strip() or DEFAULT_SUBJECT
        text = rest
    return subject, css or DEFAULT_STYLE, text.strip("\n") + "\n"


def fill(text: str, values: dict, unknown: set = None) -> str:
    """Replaces {{NAME}} in one pass, so a value that itself contains
    something like {{X}} (a job posting, say) is never expanded again."""
    def sub(match):
        name = match.group(1)
        if name in values:
            return values[name]
        if unknown is not None:
            unknown.add(name)
        return match.group(0)
    return PLACEHOLDER.sub(sub, text)


def one_line(text: str) -> str:
    return " ".join(text.split())


def job_short(job: str) -> str:
    line = next((l for l in job.splitlines() if l.strip()), "")
    line = one_line(line)
    return line if len(line) <= JOB_SHORT_MAX else line[: JOB_SHORT_MAX - 3].rstrip() + "..."


def encode_subject(subject: str) -> str:
    """One header line with no line breaks (so no header injection); non-ASCII is
    encoded as RFC 2047 words."""
    subject = one_line(subject)[:SUBJECT_MAX]
    try:
        subject.encode("ascii")
        return subject
    except UnicodeEncodeError:
        return email.header.Header(subject, "utf-8").encode(linesep=" ")


def build_values(env: dict, report: str) -> dict:
    job = env.get("JOB", "")
    return {
        "REPORT": report.strip("\n"),
        "JOB": job.strip(),
        "JOB_SHORT": job_short(job),
        "RUN_URL": env.get("RUN_URL", ""),
        "RUN_ID": env.get("RUN_ID", ""),
        "REPOSITORY": env.get("REPOSITORY", ""),
        "DATE": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }


def render(template_text: str, values: dict, to_html):
    """Returns (subject, plain_text, html_document, unknown_placeholder_names).
    to_html turns Markdown into an HTML fragment."""
    subject_tpl, css, body_tpl = parse_template(template_text)
    unknown = set()
    plain = fill(body_tpl, values, unknown).strip("\n") + "\n"
    subject = encode_subject(fill(subject_tpl, {k: one_line(v) for k, v in values.items()}, unknown))
    # The job may be pasted text with < and &, so escape it for the HTML version.
    html_values = dict(values, JOB=html.escape(values["JOB"], quote=False))
    fragment = to_html(fill(body_tpl, html_values))
    document = (
        '<!DOCTYPE html><html><head><meta charset="utf-8"><style>\n'
        + css + "\n</style></head><body>\n" + fragment.strip() + "\n</body></html>\n"
    )
    return subject, plain, document, unknown


def github_markdown_to_html(markdown: str) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as f:
        f.write(markdown)
        path = f.name
    try:
        result = subprocess.run(
            ["gh", "api", "--method", "POST", "markdown", "-f", "mode=markdown", "-F", f"text=@{path}"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        return result.stdout
    finally:
        os.unlink(path)


def main(env=None, to_html=github_markdown_to_html) -> int:
    env = os.environ if env is None else env
    report_path = env.get("REPORT")
    if not report_path or not Path(report_path).is_file():
        print(f"::error::REPORT must be the path of the report (got {report_path!r}).")
        return 1
    template_path = Path(env.get("EMAIL_TEMPLATE") or "EMAIL.template.md")
    if template_path.is_file():
        template_text = template_path.read_text(encoding="utf-8")
        print(f"Using {template_path}")
    else:
        template_text = DEFAULT_TEMPLATE
        print(f"::notice::No {template_path} in this repository; using the built-in default layout.")
    values = build_values(env, Path(report_path).read_text(encoding="utf-8"))
    try:
        subject, plain, document, unknown = render(template_text, values, to_html)
    except (subprocess.CalledProcessError, OSError) as e:
        detail = one_line(getattr(e, "stderr", None) or str(e))[:500]
        print(f"::error::Could not convert the email to HTML with the GitHub CLI (gh): {detail}")
        return 1
    for name in sorted(unknown):
        print(f"::warning::Unknown placeholder {{{{{name}}}}} in the email template; left as typed.")
    out = Path(env.get("OUT_DIR") or ".")
    out.mkdir(parents=True, exist_ok=True)
    (out / "email-subject.txt").write_text(subject + "\n", encoding="utf-8")
    (out / "email-body.md").write_text(plain, encoding="utf-8")
    (out / "email-body.html").write_text(document, encoding="utf-8")
    print(f"Subject: {subject}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
