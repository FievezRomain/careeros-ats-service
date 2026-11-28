# CareerOS ATS Service

Validate final resume artifacts for extractability, structure, readability and job relevance.

## Scope

- **Owns:** Versioned validation reports and internal compatibility scores.
- **Inputs:** Final PDF/DOCX artifact, profile version and job version.
- **Outputs:** Blocking findings, warnings and evidence-based recommendations.
- **Dependencies:** resume, profile and job services.

## Safety baseline

This public repository must never contain secrets, real resumes, real applications or personal data. External communication and application submission always require explicit user approval.

## Documentation

See [docs/overview.md](docs/overview.md) and the central [CareerOS workspace](https://github.com/FievezRomain/careeros-workspace).

## Status

V1-030 exposes text extraction for an owned, immutable resume export.
V1-031 adds documented structural checks and a versioned CareerOS technical score.

For local development, configure the values from `.env.example`, install the
locked environment and run:

```shell
uv sync --locked --all-groups
uv run uvicorn careeros_ats.bootstrap:create --factory --no-access-log
uv run pytest
```

## License

Apache-2.0.
