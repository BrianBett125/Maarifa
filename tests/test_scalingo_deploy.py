"""The manual Scalingo release trigger is a tested, narrow API client."""

import io
import json
from urllib.error import HTTPError

import pytest

from bin.deploy_scalingo import DeploymentError, deploy


SHA = "a" * 40


def response(payload):
    return io.BytesIO(json.dumps(payload).encode())


def test_deploy_triggers_the_requested_commit_and_waits_for_success():
    replies = iter([
        response({"deployment": {"id": "deploy-123"}}),
        response({"deployment": {"status": "building"}}),
        response({"deployment": {"status": "success"}}),
    ])
    requests = []
    elapsed = [0]

    def opener(request, *, timeout):
        requests.append(request)
        assert timeout == 30
        return next(replies)

    deployment_id = deploy(
        token="test-secret",
        app_name="maarifa",
        api_url="https://api.osc-fr1.scalingo.com",
        repository="BrianBett125/Maarifa",
        commit=SHA,
        opener=opener,
        sleeper=lambda seconds: elapsed.__setitem__(0, elapsed[0] + seconds),
        clock=lambda: elapsed[0],
    )

    assert deployment_id == "deploy-123"
    assert json.loads(requests[0].data) == {"deployment": {
        "git_ref": SHA,
        "source_url": f"https://github.com/BrianBett125/Maarifa/archive/{SHA}.tar.gz",
    }}
    assert requests[0].headers["Authorization"] == "Bearer test-secret"
    assert requests[1].full_url.endswith("/deployments/deploy-123")
    assert elapsed == [10]


def test_deploy_rejects_missing_or_malformed_config_before_network_use():
    def unexpected_request(*_args, **_kwargs):
        raise AssertionError("invalid deployment config must not make a request")

    with pytest.raises(DeploymentError, match="API_TOKEN"):
        deploy(
            token="", app_name="maarifa", api_url="https://api.example.test",
            repository="owner/repo", commit=SHA, opener=unexpected_request,
        )
    with pytest.raises(DeploymentError, match="APP_NAME"):
        deploy(
            token="secret", app_name="bad/name", api_url="https://api.example.test",
            repository="owner/repo", commit=SHA, opener=unexpected_request,
        )
    for invalid_name in ("short", "double--hyphen"):
        with pytest.raises(DeploymentError, match="APP_NAME"):
            deploy(
                token="secret", app_name=invalid_name,
                api_url="https://api.example.test", repository="owner/repo",
                commit=SHA, opener=unexpected_request,
            )
    with pytest.raises(DeploymentError, match="full commit SHA"):
        deploy(
            token="secret", app_name="maarifa", api_url="https://api.example.test",
            repository="owner/repo", commit="main", opener=unexpected_request,
        )


def test_deploy_fails_on_provider_error_without_leaking_token():
    def error(_request, **_kwargs):
        raise HTTPError("https://api.example.test", 403, "forbidden", {}, io.BytesIO(b"secret body"))

    with pytest.raises(DeploymentError, match="HTTPError") as raised:
        deploy(
            token="do-not-log-this", app_name="maarifa",
            api_url="https://api.example.test", repository="owner/repo",
            commit=SHA, opener=error,
        )
    assert "do-not-log-this" not in str(raised.value)
    assert "secret body" not in str(raised.value)


def test_deploy_fails_on_provider_build_error():
    replies = iter([
        response({"deployment": {"id": "deploy-456"}}),
        response({"deployment": {"status": "build-error"}}),
    ])
    with pytest.raises(DeploymentError, match="build-error"):
        deploy(
            token="secret", app_name="maarifa", api_url="https://api.example.test",
            repository="owner/repo", commit=SHA,
            opener=lambda *_args, **_kwargs: next(replies),
        )
