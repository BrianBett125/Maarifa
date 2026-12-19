"""Eval the G5.4 verified-email policy over provider and verification cases."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from accounts.adapters import MaarifaSocialAccountAdapter


@pytest.mark.eval
def test_oauth_email_policy_corpus():
    cases = json.loads(
        (Path(__file__).with_name("g54_oauth_policy.json")).read_text()
    )["cases"]
    adapter = MaarifaSocialAccountAdapter()
    for case in cases:
        login = SimpleNamespace(provider=SimpleNamespace(id=case["provider"]))
        with patch.object(
            adapter,
            "is_email_verified",
            return_value=case["email_verified"],
        ):
            actual = adapter.can_authenticate_by_email(login, "person@example.com")
        assert actual is case["may_authenticate"], case
