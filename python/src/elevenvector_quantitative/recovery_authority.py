"""Fresh authenticated Vercel authority; no identity files, overrides or cache."""

import http.client
import json
import os
import re
import ssl
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote

PROJECT = "prj_CAf2pQ1AnNar5SAiDg8FwYeD2Xu3"
TEAM = "team_McZSQvsPpuiGnQEANRvps05w"
ALIAS = "elevenvector.vercel.app"
MAX_BYTES = 32_768


class AuthorityError(ValueError):
    """Safe authority refusal, never containing credentials or remote bodies."""


@dataclass(frozen=True)
class Release:
    deployment_id: str
    sha: str


def _get(path):
    token = os.environ.get("ELEVENVECTOR_RECOVERY_VERCEL_TOKEN")
    if not token:
        raise AuthorityError("RECOVERY_VERCEL_AUTHORITY_UNAVAILABLE")
    connection = http.client.HTTPSConnection(
        "api.vercel.com", timeout=5, context=ssl.create_default_context()
    )
    started = time.monotonic()
    try:
        connection.request(
            "GET",
            path + "?teamId=" + TEAM + ("&withGitRepoInfo=true" if "/v13/" in path else ""),
            headers={"Authorization": "Bearer " + token, "Cache-Control": "no-cache, no-store"},
        )
        response = connection.getresponse()
        raw = response.read(MAX_BYTES + 1)
        stamp = parsedate_to_datetime(response.getheader("Date", ""))
        if (
            response.status != 200
            or len(raw) > MAX_BYTES
            or response.getheader("Age", "0") != "0"
            or response.getheader("Content-Type", "").split(";")[0] != "application/json"
            or stamp.tzinfo is None
            or abs((datetime.now(UTC) - stamp).total_seconds()) > 30
            or time.monotonic() - started > 10
        ):
            raise AuthorityError("RECOVERY_VERCEL_RESPONSE_UNVERIFIED")
        return json.loads(raw)
    except AuthorityError:
        raise
    except (OSError, ValueError, TypeError, http.client.HTTPException):
        # Network/TLS/JSON diagnostics must not expose bearer material or bodies.
        raise AuthorityError("RECOVERY_VERCEL_RESPONSE_UNVERIFIED") from None
    finally:
        connection.close()


def resolve_release():
    """Alias -> exact deployment -> alias again; each call performs fresh TLS reads."""
    first = _get("/v4/aliases/" + ALIAS)
    if (
        not isinstance(first, dict)
        or first.get("alias") != ALIAS
        or first.get("projectId") != PROJECT
        or not re.fullmatch(r"dpl_[A-Za-z0-9]+", str(first.get("deploymentId", "")))
    ):
        raise AuthorityError("RECOVERY_VERCEL_ALIAS_UNVERIFIED")
    did = first["deploymentId"]
    deployment = _get("/v13/deployments/" + quote(did, safe=""))
    second = _get("/v4/aliases/" + ALIAS)
    if (
        not isinstance(second, dict)
        or any(second.get(k) != first.get(k) for k in ("alias", "projectId", "deploymentId"))
        or not isinstance(deployment, dict)
        or deployment.get("id") != did
        or deployment.get("projectId") != PROJECT
        or deployment.get("readyState") != "READY"
        or deployment.get("target") != "production"
        or deployment.get("aliasError") is not None
        or not isinstance(deployment.get("alias"), list)
        or deployment["alias"].count(ALIAS) != 1
    ):
        raise AuthorityError("RECOVERY_VERCEL_DEPLOYMENT_UNVERIFIED")
    sha = deployment.get("meta", {}).get("githubCommitSha")
    if (
        not isinstance(sha, str)
        or not re.fullmatch(r"[0-9a-f]{40}", sha)
        or deployment.get("gitSource", {}).get("sha") != sha
    ):
        raise AuthorityError("RECOVERY_VERCEL_SHA_UNVERIFIED")
    return Release(did, sha)
