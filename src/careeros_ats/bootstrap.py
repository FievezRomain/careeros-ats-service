import logging
from typing import Literal

import httpx2
import jwt
from fastapi import FastAPI
from pydantic import AnyHttpUrl, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from careeros_ats.adapters.documents import DocumentText
from careeros_ats.adapters.http import create_app
from careeros_ats.adapters.matching import HttpRequirementEvidence
from careeros_ats.adapters.oidc import OidcVerifier
from careeros_ats.adapters.resume import HttpResumeArtifacts
from careeros_ats.application.extraction import ExtractText
from careeros_ats.application.relevance import AssessRelevance


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    oidc_issuer: AnyHttpUrl
    oidc_audience: str = Field(min_length=1)
    oidc_jwks_url: AnyHttpUrl
    resume_api_base_url: AnyHttpUrl
    matching_api_base_url: AnyHttpUrl | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("oidc_issuer", "oidc_jwks_url", "resume_api_base_url", "matching_api_base_url")
    @classmethod
    def trusted_address(cls, url: AnyHttpUrl | None) -> AnyHttpUrl | None:
        if url is None:
            return None
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("service URLs cannot contain credentials, queries or fragments")
        if url.scheme != "https" and url.host not in {"localhost", "127.0.0.1", "[::1]"}:
            raise ValueError("service URLs require HTTPS outside local development")
        return url


def create() -> FastAPI:
    config = Settings()
    logger = logging.getLogger("careeros.ats")
    logger.setLevel(config.log_level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.propagate = False
    logging.getLogger("pypdf").setLevel(logging.CRITICAL + 1)

    client = httpx2.Client(timeout=5, trust_env=False)
    artifacts = HttpResumeArtifacts(client, str(config.resume_api_base_url))
    verifier = OidcVerifier(
        jwt.PyJWKClient(str(config.oidc_jwks_url), timeout=5),
        str(config.oidc_issuer).rstrip("/"),
        config.oidc_audience,
    )
    relevance = (
        AssessRelevance(
            HttpRequirementEvidence(client, str(config.matching_api_base_url)), artifacts
        )
        if config.matching_api_base_url
        else None
    )
    return create_app(
        ExtractText(artifacts, DocumentText()), verifier, client.close, relevance=relevance
    )
