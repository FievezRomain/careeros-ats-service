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

## Non-goals

This service does not absorb responsibilities owned by another CareerOS service. Cross-service workflows are coordinated through explicit contracts rather than shared databases.

## Security and privacy

Persist the minimum data required, record provenance, define retention, redact logs and use synthetic examples in this public repository.
