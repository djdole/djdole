<!--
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
