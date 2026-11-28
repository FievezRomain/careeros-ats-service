# CareerOS ATS Service â€” service overview

## Responsibility

Validate final resume artifacts for extractability, structure, readability and job relevance.

## Data ownership

Versioned validation reports and internal compatibility scores.

## Interfaces

- Inputs: Final PDF/DOCX artifact, profile version and job version.
- Outputs: Blocking findings, warnings and evidence-based recommendations.
- Dependencies: resume, profile and job services.

## Contract rules

- APIs and events are versioned.
- Consumers must be idempotent where retries are possible.
- Correlation identifiers are propagated without logging sensitive payloads.
- Authorization and ownership are checked at the service boundary.

## V1 final artifact extraction

`GET /v1/resumes/{resume_id}/versions/{version}/artifacts/{format}/extraction`
accepts a resume UUID, a positive version number and `pdf` or `docx`. It
requires an OIDC bearer with `ats:extractions:read` and `resume:versions:read`.
ATS delegates the caller's token to the configured Resume API, which enforces
owner and tenant access and verifies the stored artifact before returning bytes.
The response uses `Cache-Control: no-store`. Extraction text is held in memory
for the request and logging records status and correlation only.

The response identifies `resumeId`, `version`, `format`, `artifactSha256`
and `extractorVersion`. Status `extracted` includes text, with PDF pages
read in page order and DOCX text read from main-body paragraphs and tables.
Status `inconclusive` includes a reason of `no_text`, `unreadable` or
`limits_exceeded`. Image-only PDFs are inconclusive under text extraction.
The artifact download is bounded at 8 MiB, PDFs at 20 pages, individual
document parts at 2 MiB and the complete result at 200,000 characters.

Problems use `application/problem+json` with a stable type and correlation ID.
The API returns 401 for invalid authentication, 403 for insufficient scopes,
404 for unavailable or inaccessible artifacts, 422 for invalid parameters
or oversized downloads, and 503 for an unavailable or invalid upstream
response. `/healthz` and `/readyz` report process health and initialization.

Configure `RESUME_API_BASE_URL` with the Resume service origin and set
`OIDC_ISSUER`, `OIDC_AUDIENCE` and `OIDC_JWKS_URL` to the shared CareerOS
token settings.

## V1 structural assessment

`GET /v1/resumes/{resume_id}/versions/{version}/artifacts/{format}/structure`
uses the extraction route's scopes, ownership checks, parameters and errors.
It returns the exact resume version, format, digest, extractor version and
rubric version. The evaluation is computed from the final export on each request.

The `structure-v1` rubric publishes these checks:

| Rule | Points | Condition |
| --- | ---: | --- |
| `text_integrity` | 40 | Extracted lines use readable text characters. Replacement glyphs and characters in Unicode categories Cc, Co and Cs require attention. Tabs and line breaks are accepted. |
| `section_headings` | 35 | At least one recognized heading has nonempty text beneath it before the next recognized heading. |
| `experience_dates` | 25 | Each populated recognized experience section contains at least one standalone four-digit year from 1900 to 2099. This check applies when a populated experience section exists. |

Heading matching uses full extracted lines, ignores case, accents, whitespace
differences and one trailing colon. The experience labels are Experience,
Experiences, Work Experience, Professional Experience, Expérience professionnelle
and Expériences professionnelles. Other labels are Education, Formation, Skills,
Technical Skills, Compétences, Projects, Projets, Certifications, Languages,
Langues, Summary and Profil.

Each check has a rule ID, status, weight and, when available, a one-based
extracted line and concrete correction. A null line indicates document scope.
`technicalScore` is 100 times earned points divided by applicable points,
rounded to the nearest integer with halves rounded up. A passed check earns
its weight. A check that does not apply is excluded from the denominator.
The scope of the score is document structure under the published CareerOS rubric.
An inconclusive extraction produces an inconclusive assessment with its
reason and artifact identity.

## V1 offer relevance assessment

`GET /v1/resumes/{resume_id}/versions/{version}/artifacts/{format}/relevance`
uses the extraction route's bearer and adds `matching:recommendations:read`.
The required query parameters `opportunityGroupId` and `opportunityVersionId`
select the exact offer. ATS reads the owned group's existing evidence via
Matching's `GET /v1/recommendations/{group_id}/extraction`, with the caller's
credential and correlation ID. Set `MATCHING_API_BASE_URL` to enable this read.

The response identifies the resume digest, offer version and relevance version
`mentions-v1`. An evaluated response also identifies the requirements extractor,
the digest of the modeled evidence and its completeness. A term is retained
when it occurs in a quoted source excerpt. ATS compares normalized, case-folded
tokens on one extracted resume line, preserving characters significant to terms
like C++ and .NET. A finding locates the first mention with its exact wording and
bounded context, or marks the term `not_mentioned` with a correction conditional
on verified experience. The comparison measures wording. Levels, experience
duration, alternative qualifications and employer screening rules require
separate evidence. The structural score remains available at `/structure`.

Link-only offers, missing verified suggestions, changed offer versions and
inconclusive resume extraction return an inconclusive report with a reason.
The Matching read exposes the current evidence for the group, so changed
versions are identified before any comparison. An inaccessible group or
unavailable evidence with no Matching snapshot returns 404. A failed or invalid
Matching response, or missing configuration, returns 503. Excerpts are
returned only to the authorized caller and the response uses `Cache-Control: no-store`.

### Qualification findings

The relevance report can also include `qualificationAssessment` for the owned
Matching evaluation whose opportunity version and profile snapshot match the
request and the immutable Resume version registry entry. ATS verifies the
artifact digest against the registry before using that profile snapshot.

Each finding exposes the offer statement, required and confirmed values with
their unit, and the confirmed fact identifier when available. A proven
shortfall against an explicit mandatory minimum is an `error` that can affect
eligibility. Optional shortfalls and unknown facts are `warning` findings.
An offer or profile version mismatch suppresses qualification findings and
reports the mismatch. The evaluation identifies CareerOS evidence for a
potential eligibility risk. The employer controls the actual hiring decision.

## Non-goals

This service does not absorb responsibilities owned by another CareerOS service. Cross-service workflows are coordinated through explicit contracts rather than shared databases.

## Security and privacy

Persist the minimum data required, record provenance, define retention, redact logs and use synthetic examples in this public repository.
