import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Literal, Protocol, cast
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Path, Request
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
from careeros_ats.domain.artifact import (
    MAX_VERSION,
    ArtifactFormat,
    ArtifactRef,
    Contract,
    Extracted,
    Inconclusive,
)
from careeros_ats.domain.structure import Evaluated, StructureInconclusive, assess_structure

logger = logging.getLogger("careeros.ats")
bearer = HTTPBearer(auto_error=False)
Result = Annotated[Extracted | Inconclusive, Field(discriminator="status")]
StructureResult = Annotated[Evaluated | StructureInconclusive, Field(discriminator="status")]
ARTIFACT_PATH = "/v1/resumes/{resume_id}/versions/{version}/artifacts/{format}"


class TokenVerifier(Protocol):
    def verify(self, token: str) -> Actor: ...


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
    use_case: ExtractText, verifier: TokenVerifier, close: Callable[[], None] | None = None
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
        if exc.status_code == 422 and exc.detail == "artifact-too-large":
            return _problem(request, 422, "artifact-too-large", "Artifact exceeds the size limit")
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
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Result:
        if credentials is None:
            raise HTTPException(401)
        token = credentials.credentials
        try:
            actor = verifier.verify(token)
        except ValueError:
            raise HTTPException(401) from None
        try:
            return use_case.execute(
                actor,
                ArtifactRef(resume_id=resume_id, version=version, format=format),
                SecretStr(token),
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

    return app
