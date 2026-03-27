"""
Phase 1 — De-SaaS
Tests for AC-03: get_required_user returns seeded local user; seed_local_user seeds correctly.
"""
import asyncio
import uuid
from unittest.mock import MagicMock, call

import pytest

from app.auth.dependencies import get_required_user
from app.database.seeding import seed_local_user


def test_get_required_user_returns_local_user():
    """AC-03: get_required_user returns the seeded user with no auth checks."""
    db = MagicMock()
    mock_user = MagicMock()
    mock_user.id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    mock_user.name = "Local User"
    db.query.return_value.first.return_value = mock_user

    result = asyncio.run(get_required_user(db))

    assert result.name == "Local User"
    assert result.id == mock_user.id


def test_seed_local_user_inserts_when_empty():
    """AC-03: seed inserts a user when the table is empty."""
    db = MagicMock()
    db.query.return_value.first.return_value = None

    seed_local_user(db)

    db.add.assert_called_once()
    db.commit.assert_called_once()
    added_user = db.add.call_args[0][0]
    assert added_user.name == "Local User"


def test_seed_local_user_skips_when_exists():
    """AC-03: seed does nothing when a user already exists."""
    db = MagicMock()
    db.query.return_value.first.return_value = MagicMock()

    seed_local_user(db)

    db.add.assert_not_called()
    db.commit.assert_not_called()
