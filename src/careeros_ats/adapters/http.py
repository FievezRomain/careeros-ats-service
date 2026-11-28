import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Literal, Protocol, cast
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, SecretStr

from careeros_ats.application.extraction import (
    Actor,
    ArtifactNotFound,
    ArtifactTooLarge,
    ArtifactUnavailable,
    Denied,
    ExtractText,
)
from careeros_ats.application.relevance import (
    REQUIREMENTS_READ,
    AssessRelevance,
    EvidenceNotFound,
    EvidenceUnavailable,
)
from careeros_ats.domain.artifact import (
    MAX_VERSION,
    ArtifactFormat,
    ArtifactRef,
    Contract,
    Extracted,
    Inconclusive,
)
from careeros_ats.domain.relevance import OfferRef, RelevanceEvaluated, RelevanceInconclusive
from careeros_ats.domain.structure import Evaluated, StructureInconclusive, assess_structure

logger = logging.getLogger("careeros.ats")
bearer = HTTPBearer(auto_error=False)
Result = Annotated[Extracted | Inconclusive, Field(discriminator="status")]
StructureResult = Annotated[Evaluated | StructureInconclusive, Field(discriminator="status")]
RelevanceResult = Annotated[
    RelevanceEvaluated | RelevanceInconclusive, Field(discriminator="status")
]
ARTIFACT_PATH = "/v1/resumes/{resume_id}/versions/{version}/artifacts/{format}"


class TokenVerifier(Protocol):
    def verify(self, token: str) -> Actor: ...


class Identity(Contract):
    actor: Actor
    credential: SecretStr


class Health(Contract):
    status: Literal["ok", "ready"]


class Problem(Contract):
    type: str
    title: str
    status: int
    correlation_id: UUID


PROBLEMS = {
    401: ("authentication-required", "Authentication required"),
    403: ("access-denied", "Access denied"),
    404: ("artifact-not-found", "Artifact not found"),
    422: ("invalid-extraction-request", "Invalid extraction request"),
    503: ("artifact-unavailable", "Artifact service unavailable"),
}
SPECIFIC_PROBLEMS = {
    (422, "artifact-too-large"): "Artifact exceeds the size limit",
    (404, "offer-evidence-not-found"): "Offer evidence not found",
    (503, "requirements-unavailable"): "Offer requirement evidence unavailable",
}
ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    status: {
        "model": Problem,
        "content": {
            "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
        },
        "description": title,
    }
    for status, (_, title) in PROBLEMS.items()
}


def _problem(request: Request, status: int, code: str, title: str) -> JSONResponse:
    body = Problem(
        type=f"urn:careeros:problem:{code}",
        title=title,
        status=status,
        correlation_id=cast(UUID, request.state.correlation_id),
    )
    return JSONResponse(
        body.model_dump(mode="json", by_alias=True),
        status_code=status,
        media_type="application/problem+json",
        headers={"WWW-Authenticate": "Bearer"} if status == 401 else None,
    )


def create_app(
    use_case: ExtractText,
    verifier: TokenVerifier,
    close: Callable[[], None] | None = None,
    *,
    relevance: AssessRelevance | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if close is not None:
                close()

    app = FastAPI(title="CareerOS ATS Service", version="1", lifespan=lifespan)

    @app.middleware("http")
    async def record(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        try:
            correlation = UUID(request.headers.get("X-Correlation-ID", ""))
        except ValueError:
            correlation = uuid4()
        request.state.correlation_id = correlation
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = str(correlation)
        response.headers["Cache-Control"] = "no-store"
        logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "correlationId": str(correlation),
                    "status": response.status_code,
                }
            )
        )
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, str) and (
            title := SPECIFIC_PROBLEMS.get((exc.status_code, exc.detail))
        ):
            return _problem(request, exc.status_code, exc.detail, title)
        code, title = PROBLEMS.get(exc.status_code, ("request-failed", "Request failed"))
        return _problem(request, exc.status_code, code, title)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _problem(request, 422, *PROBLEMS[422])

    @app.get("/healthz")
    def health() -> Health:
        return Health(status="ok")

    @app.get("/readyz")
    def readiness() -> Health:
        return Health(status="ready")

    def authenticate(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Identity:
        if credentials is None:
            raise HTTPException(401)
        token = credentials.credentials
        try:
            return Identity(actor=verifier.verify(token), credential=SecretStr(token))
        except ValueError:
            raise HTTPException(401) from None

    def relevance_identity(identity: Annotated[Identity, Depends(authenticate)]) -> Identity:
        if REQUIREMENTS_READ not in identity.actor.scopes:
            raise HTTPException(403)
        return identity

    @app.get(
        ARTIFACT_PATH + "/extraction",
        response_model=Result,
        responses=ERROR_RESPONSES,
    )
    def extract(
        request: Request,
        resume_id: UUID,
        version: Annotated[int, Path(gt=0, le=MAX_VERSION)],
        format: ArtifactFormat,
        identity: Annotated[Identity, Depends(authenticate)],
    ) -> Result:
        try:
            return use_case.execute(
                identity.actor,
                ArtifactRef(resume_id=resume_id, version=version, format=format),
                identity.credential,
                cast(UUID, request.state.correlation_id),
            )
        except Denied:
            raise HTTPException(403) from None
        except ArtifactNotFound:
            raise HTTPException(404) from None
        except ArtifactTooLarge:
            raise HTTPException(422, "artifact-too-large") from None
        except ArtifactUnavailable:
            raise HTTPException(503) from None

    @app.get(
        ARTIFACT_PATH + "/structure", response_model=StructureResult, responses=ERROR_RESPONSES
    )
    def structure(
        extraction: Annotated[Extracted | Inconclusive, Depends(extract)],
    ) -> StructureResult:
        return assess_structure(extraction)

    @app.get(
        ARTIFACT_PATH + "/relevance", response_model=RelevanceResult, responses=ERROR_RESPONSES
    )
    def evaluate_relevance(
        request: Request,
        identity: Annotated[Identity, Depends(relevance_identity)],
        extraction: Annotated[Extracted | Inconclusive, Depends(extract)],
        opportunity_group_id: Annotated[UUID, Query(alias="opportunityGroupId")],
        opportunity_version_id: Annotated[UUID, Query(alias="opportunityVersionId")],
    ) -> RelevanceResult:
        if relevance is None:
            raise HTTPException(503, "requirements-unavailable")
        try:
            return relevance.execute(
                identity.actor,
                extraction,
                OfferRef(
                    opportunity_group_id=opportunity_group_id,
                    opportunity_version_id=opportunity_version_id,
                ),
                identity.credential,
                cast(UUID, request.state.correlation_id),
            )
        except Denied:
            raise HTTPException(403) from None
        except EvidenceNotFound:
            raise HTTPException(404, "offer-evidence-not-found") from None
        except EvidenceUnavailable:
            raise HTTPException(503, "requirements-unavailable") from None

    return app
