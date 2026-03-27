"""
Phase 2 — LOCAL_MODE Subscription Bypass
Tests for AC-03: all can_user_* functions return (True, None) when LOCAL_MODE=true.
"""
import os
import sys
from unittest.mock import MagicMock, patch

import pytest


def _get_limits_module(local_mode: str = "true"):
    """Reload subscription_limits with LOCAL_MODE set."""
    with patch.dict(os.environ, {"LOCAL_MODE": local_mode}, clear=False):
        for key in list(sys.modules.keys()):
            if "subscription_limits" in key:
                del sys.modules[key]
        import app.helpers.subscription_limits as m
        return m


FUNCTIONS_UNDER_TEST = [
    "can_user_upload_paper",
    "can_user_create_audio_overview",
    "can_user_create_project",
    "can_user_access_knowledge_base",
    "can_user_create_data_table_job",
    "can_user_run_discover_search",
]


@pytest.mark.parametrize("fn_name", FUNCTIONS_UNDER_TEST)
def test_can_user_returns_true_none_when_local_mode(fn_name):
    """AC-03: every can_user_* returns (True, None) when LOCAL_MODE=true."""
    m = _get_limits_module("true")
    fn = getattr(m, fn_name)
    db = MagicMock()
    user = MagicMock()
    result = fn(db, user)
    assert result == (True, None), (
        f"{fn_name} returned {result!r}, expected (True, None) when LOCAL_MODE=true"
    )
    # DB should NOT have been queried
    db.query.assert_not_called()


@pytest.mark.parametrize("fn_name", FUNCTIONS_UNDER_TEST)
def test_can_user_queries_db_when_local_mode_false(fn_name):
    """Regression: functions still query DB when LOCAL_MODE is not set."""
    m = _get_limits_module("false")
    fn = getattr(m, fn_name)
    db = MagicMock()
    user = MagicMock()
    # Should not short-circuit — will call into DB/crud and likely raise or return something
    # We just confirm it does NOT immediately return (True, None) without touching db
    with patch.object(m, "get_user_subscription_plan", return_value=MagicMock()) as mock_plan:
        try:
            fn(db, user)
        except Exception:
            pass
        mock_plan.assert_called_once()
