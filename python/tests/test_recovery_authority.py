"""Authenticated authority boundary, release transitions and stale grant rejection."""

import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest
import test_recovery_admin as policy

from elevenvector_quantitative import recovery_admin as admin
from elevenvector_quantitative import recovery_authority as authority

signing_owner = policy.signing_owner


def records(sha="a" * 40, did="dpl_releaseA"):
    alias = {"alias": authority.ALIAS, "projectId": authority.PROJECT, "deploymentId": did}
    deployment = {
        "id": did,
        "projectId": authority.PROJECT,
        "readyState": "READY",
        "target": "production",
        "alias": [authority.ALIAS],
        "aliasError": None,
        "meta": {"githubCommitSha": sha},
        "gitSource": {"sha": sha},
    }
    return alias, deployment


def install(monkeypatch, alias, deployment, second=None):
    calls = []

    def get(path):
        calls.append(path)
        if path.startswith("/v13/"):
            return deployment
        return alias if len(calls) % 3 == 1 else (second if second is not None else alias)

    monkeypatch.setattr(authority, "_get", get)
    return calls


def test_abc_transition_and_old_grants(monkeypatch, signing_owner):
    monkeypatch.setattr(admin, "resolve_release", authority.resolve_release)
    previous = None
    for n, sha in enumerate(
        (
            "e4674f983d93a2e6edd59cf8c2ecdf17d0941270",
            "30a1fb25175e45e77039867df22f7a045fedccd8",
            "c" * 40,
        )
    ):
        alias, deployment = records(sha, "dpl_release" + str(n))
        calls = install(monkeypatch, alias, deployment)
        assert authority.resolve_release().sha == sha
        if previous:
            with pytest.raises(admin.AuthorizationError, match="SCOPE"):
                admin.verify_authorization(previous)
        previous = signing_owner()
        assert admin.verify_authorization(previous)["production_sha"] == sha
        assert len(calls) >= 3  # No cached identity between operations.


@pytest.mark.parametrize(
    "failure",
    [
        "project",
        "alias",
        "deployment",
        "ready",
        "target",
        "sha",
        "git_sha",
        "ambiguous",
        "promoted",
        "deployment_project",
        "malformed",
    ],
)
def test_metadata_mismatch_fails(monkeypatch, failure):
    a, d = records()
    second = None
    if failure == "project":
        a["projectId"] = "other"
    if failure == "alias":
        a["alias"] = "other.vercel.app"
    if failure == "deployment":
        d["id"] = "dpl_other"
    if failure == "ready":
        d["readyState"] = "BUILDING"
    if failure == "target":
        d["target"] = "preview"
    if failure == "sha":
        d["meta"]["githubCommitSha"] = "not-a-sha"
    if failure == "git_sha":
        d["gitSource"]["sha"] = "b" * 40
    if failure == "ambiguous":
        d["alias"].append(authority.ALIAS)
    if failure == "promoted":
        second = {**a, "deploymentId": "dpl_new"}
    if failure == "deployment_project":
        d["projectId"] = "other"
    if failure == "malformed":
        d = []
    install(monkeypatch, a, d, second)
    with pytest.raises(authority.AuthorityError):
        authority.resolve_release()


def test_no_environment_identity_or_absent_authority(monkeypatch):
    monkeypatch.delenv("ELEVENVECTOR_RECOVERY_VERCEL_TOKEN", raising=False)
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "a" * 40)
    monkeypatch.setenv("ELEVENVECTOR_CODE_COMMIT", "a" * 40)
    with pytest.raises(authority.AuthorityError, match="UNAVAILABLE"):
        authority.resolve_release()


@pytest.mark.parametrize("failure", ["stale", "age", "status", "oversize", "invalid", "tls"])
def test_authenticated_transport_fails_closed(monkeypatch, failure):
    monkeypatch.setenv("ELEVENVECTOR_RECOVERY_VERCEL_TOKEN", "test-only-not-a-real-token")

    class Response:
        status = 403 if failure == "status" else 200

        def getheader(self, name, default=None):
            return {
                "Date": format_datetime(
                    datetime.now(UTC) - timedelta(minutes=5 if failure == "stale" else 0)
                ),
                "Age": "60" if failure == "age" else "0",
                "Content-Type": "application/json",
            }.get(name, default)

        def read(self, limit):
            assert limit == authority.MAX_BYTES + 1
            if failure == "oversize":
                return b" " * limit
            return b"invalid" if failure == "invalid" else json.dumps({}).encode()

    class Connection:
        def __init__(self, host, **kwargs):
            assert host == "api.vercel.com" and kwargs["timeout"] == 5

        def request(self, method, path, headers):
            assert method == "GET" and headers["Cache-Control"] == "no-cache, no-store"
            if failure == "tls":
                raise OSError("untrusted remote text")

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(authority.http.client, "HTTPSConnection", Connection)
    with pytest.raises(authority.AuthorityError, match="RESPONSE_UNVERIFIED"):
        authority.resolve_release()
