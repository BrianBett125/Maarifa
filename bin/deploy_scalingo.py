#!/usr/bin/env python3
"""Trigger and monitor a tested commit deployment through Scalingo's API."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


class DeploymentError(RuntimeError):
    """A configuration, API, or deployment failure safe to print in CI logs."""


def deploy(
    *, token: str, app_name: str, api_url: str, repository: str, commit: str,
    opener=urlopen, sleeper=time.sleep, clock=time.monotonic,
    timeout_seconds: int = 30 * 60, poll_seconds: int = 10,
) -> str:
    if not token:
        raise DeploymentError("SCALINGO_API_TOKEN is required")
    if (
        not 6 <= len(app_name) <= 48
        or "--" in app_name
        or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{4,46}[a-z0-9])", app_name)
    ):
        raise DeploymentError("SCALINGO_APP_NAME is invalid")
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", api_url):
        raise DeploymentError("SCALINGO_API_URL must be an HTTPS API host")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise DeploymentError("GITHUB_REPOSITORY is invalid")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise DeploymentError("GITHUB_SHA must be a full commit SHA")

    base = f"{api_url.rstrip('/')}/v1/apps/{quote(app_name, safe='')}/deployments"
    source_url = (
        f"https://github.com/{repository}/archive/{commit}.tar.gz"
    )
    body = json.dumps({"deployment": {
        "git_ref": commit, "source_url": source_url,
    }}).encode()
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }

    def request(url: str, *, data: bytes | None = None):
        req = Request(url, data=data, headers=headers, method="POST" if data else "GET")
        try:
            with opener(req, timeout=30) as response:
                return json.loads(response.read())
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            # Do not print response bodies or request headers; they can contain
            # provider details and credentials must stay out of workflow logs.
            raise DeploymentError(f"Scalingo API request failed ({type(exc).__name__})") from exc

    created = request(base, data=body)
    deployment_id = created.get("deployment", {}).get("id")
    if not isinstance(deployment_id, str) or not deployment_id:
        raise DeploymentError("Scalingo did not return a deployment ID")

    status_url = f"{base}/{quote(deployment_id, safe='')}"
    deadline = clock() + timeout_seconds
    while clock() < deadline:
        status = request(status_url).get("deployment", {}).get("status")
        if status == "success":
            return deployment_id
        if not isinstance(status, str):
            raise DeploymentError("Scalingo returned an invalid deployment status")
        if status == "aborted" or status.endswith("-error"):
            raise DeploymentError(f"Scalingo deployment failed with status {status}")
        sleeper(poll_seconds)
    raise DeploymentError("Scalingo deployment did not finish before the 30-minute timeout")


def main() -> int:
    try:
        deployment_id = deploy(
            token=os.environ.get("SCALINGO_API_TOKEN", ""),
            app_name=os.environ.get("SCALINGO_APP_NAME", ""),
            api_url=os.environ.get("SCALINGO_API_URL", ""),
            repository=os.environ.get("GITHUB_REPOSITORY", ""),
            commit=os.environ.get("GITHUB_SHA", ""),
        )
    except DeploymentError as exc:
        print(f"Deployment failed: {exc}", file=sys.stderr)
        return 1
    print(f"Scalingo deployment succeeded: {deployment_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
