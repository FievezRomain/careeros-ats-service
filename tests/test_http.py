from collections.abc import Iterator
from io import BytesIO
from uuid import UUID
from zipfile import ZipFile

import httpx2
import pytest
from fastapi.testclient import TestClient

from careeros_ats.adapters.documents import DocumentText
from careeros_ats.adapters.http import create_app
from careeros_ats.adapters.resume import HttpResumeArtifacts
from careeros_ats.application.extraction import Actor, ExtractText
from careeros_ats.domain.artifact import MEDIA_TYPES

RESUME = UUID(int=10)
CORRELATION = str(UUID(int=20))
ARTIFACT_PATH = f"/v1/resumes/{RESUME}/versions/1/artifacts/docx"
HEADERS = {"Authorization": "Bearer synthetic-session", "X-Correlation-ID": CORRELATION}


class Verifier:
    def verify(self, token: str) -> Actor:
        if token != "synthetic-session":
            raise ValueError("invalid")
        return Actor(
            account_id=UUID(int=1),
            tenant_id=UUID(int=2),
            scopes=("ats:extractions:read", "resume:versions:read"),
        )


@pytest.fixture
def client() -> Iterator[tuple[TestClient, list[httpx2.Request]]]:
    stream = BytesIO()
    with ZipFile(stream, "w") as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        package.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Synthetic final content</w:t></w:r></w:p></w:body>"
            "</w:document>",
        )
    calls: list[httpx2.Request] = []

    def upstream(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        if request.url.path != ARTIFACT_PATH:
            return httpx2.Response(307, headers={"Location": "https://unexpected.example.invalid"})
        return httpx2.Response(
            200, headers={"Content-Type": MEDIA_TYPES["docx"]}, content=stream.getvalue()
        )

    with httpx2.Client(transport=httpx2.MockTransport(upstream)) as resume:
        artifacts = HttpResumeArtifacts(resume, "https://resume.example.invalid")
        with TestClient(create_app(ExtractText(artifacts, DocumentText()), Verifier())) as app:
            yield app, calls


def test_health_and_openapi(client: tuple[TestClient, list[httpx2.Request]]) -> None:
    app, calls = client
    assert app.get("/healthz").json() == {"status": "ok"}
    assert app.get("/readyz").json() == {"status": "ready"}
    path = "/v1/resumes/{resume_id}/versions/{version}/artifacts/{format}/extraction"
    route = app.get("/openapi.json").json()["paths"][path]["get"]
    assert route["security"] == [{"HTTPBearer": []}]
    assert "application/problem+json" in route["responses"]["422"]["content"]
    result = route["responses"]["200"]["content"]["application/json"]["schema"]
    assert result["discriminator"]["propertyName"] == "status"
    structure = app.get("/openapi.json").json()["paths"][path.replace("/extraction", "/structure")][
        "get"
    ]
    assert structure["security"] == route["security"]
    assert structure["responses"]["422"] == route["responses"]["422"]
    relevance = app.get("/openapi.json").json()["paths"][path.replace("/extraction", "/relevance")][
        "get"
    ]
    assert relevance["security"] == route["security"]
    queries = {
        parameter["name"] for parameter in relevance["parameters"] if parameter["in"] == "query"
    }
    assert queries == {"opportunityGroupId", "opportunityVersionId"}
    assert not calls


def test_authentication_validation_and_redirect(
    client: tuple[TestClient, list[httpx2.Request]],
) -> None:
    app, calls = client
    result = app.get(f"{ARTIFACT_PATH}/extraction")
    assert result.status_code == 401 and result.headers["WWW-Authenticate"] == "Bearer"
    assert (
        app.get(
            f"{ARTIFACT_PATH}/extraction", headers={"Authorization": "Bearer wrong"}
        ).status_code
        == 401
    )
    malformed = app.get(
        f"/v1/resumes/{RESUME}/versions/0/artifacts/pdf/extraction", headers=HEADERS
    )
    assert malformed.status_code == 422
    assert malformed.headers["Content-Type"] == "application/problem+json"
    assert malformed.json()["correlationId"] == CORRELATION
    assert not calls
    redirected = app.get(
        f"/v1/resumes/{RESUME}/versions/2/artifacts/docx/extraction", headers=HEADERS
    )
    assert redirected.status_code == 503
    assert len(calls) == 1 and calls[0].url.host == "resume.example.invalid"


def test_correlation_and_redaction(
    client: tuple[TestClient, list[httpx2.Request]], caplog: pytest.LogCaptureFixture
) -> None:
    app, calls = client
    with caplog.at_level("INFO", logger="careeros.ats"):
        result = app.get(f"{ARTIFACT_PATH}/extraction", headers=HEADERS)
    assert result.status_code == 200
    assert result.json()["text"] == "Synthetic final content"
    assert result.headers["X-Correlation-ID"] == CORRELATION
    assert result.headers["Cache-Control"] == "no-store"
    assert calls[0].headers["X-Correlation-ID"] == CORRELATION
    assert calls[0].headers["Authorization"] == HEADERS["Authorization"]
    assert CORRELATION in caplog.text
    assert "Synthetic final content" not in caplog.text and "synthetic-session" not in caplog.text
