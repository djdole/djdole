{{FULL_NAME}}
{{EMAIL}} · {{PHONE}} · {{LINKEDIN}} · {{GITHUB}} · {{PORTFOLIO}}

SUMMARY
{{PROFESSIONAL_SUMMARY}}

{{SKILLS_HEADING}}
<!-- Repeat this line once per skill category, in the order given in the data. -->
{{CATEGORY_NAME}}: {{COMMA_SEPARATED_SKILLS}}

WORK EXPERIENCE
<!-- Repeat this whole block once per job, in the order given in the data (most recent first). Separate each job block from the next with exactly one blank line. Use " | " (space-pipe-space) exactly as the separator on the header line - this is parsed by code afterward, so the delimiter must be exact. -->
<!-- Contract jobs only (employment_type starts with "contract via "): write the company field as "{{COMPANY}}, contract (via {{AGENCY}})", where {{AGENCY}} is the text after "contract via ". For every other employment_type, or none, write {{COMPANY}} alone. Never add another " | " to the header line. -->
{{JOB_TITLE}} | {{COMPANY}} | {{START_MONTH_YEAR}} to {{END_MONTH_YEAR}}
{{TEAM_CONTEXT_ITEM}}, {{TEAM_CONTEXT_ITEM}}, ...
● {{BULLET}}
● {{BULLET}}
<!-- Bullet limit: at most 5 "● {{BULLET}}" lines for each of the first 3 jobs listed, and at most 2 for each later job. These are maximums: never pad or invent bullets to reach them. Keep the bullets most relevant to the job description, or if there is none, the first ones listed. Never use two versions of the same bullet, and never merge bullets to get around the limit. Keep every job, even when limiting its bullets. -->

<!-- Omit the team-context line entirely for a job with no team_context. -->

EDUCATION
<!-- Repeat once per education entry, one per line, in the order given in the data (degrees first, then certifications/training), using " | " exactly as the separator. For a certification, put the certification name in {{DEGREE}}, the issuing organization in {{INSTITUTION}}, and the issue date in {{GRADUATION_DATE}}. Include every entry; do not omit any. -->
{{DEGREE}} | {{INSTITUTION}} | {{GRADUATION_DATE}}
