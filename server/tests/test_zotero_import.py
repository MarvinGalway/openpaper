"""
Phase 3 — Zotero Import Script
Tests for AC-05: SHA-256 dedup logic, skip/import output, summary line.

These tests import the script module directly (not via subprocess) to validate
pure logic: hash computation, output formatting, dedup decision.
"""
import hashlib
import os
import sys
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


def _import_script():
    """Import the import_zotero module from server/scripts/."""
    scripts_path = str(Path(__file__).parent.parent / "scripts")
    if scripts_path not in sys.path:
        sys.path.insert(0, scripts_path)
    import importlib
    import import_zotero
    importlib.reload(import_zotero)
    return import_zotero


class TestSha256Dedup:
    """AC-05: SHA-256 hash is correctly computed and used for dedup."""

    def test_compute_hash_returns_hex_string(self):
        m = _import_script()
        data = b"hello world pdf content"
        result = m.compute_sha256(data)
        expected = hashlib.sha256(data).hexdigest()
        assert result == expected

    def test_same_content_yields_same_hash(self):
        m = _import_script()
        data = b"some pdf bytes" * 100
        assert m.compute_sha256(data) == m.compute_sha256(data)

    def test_different_content_yields_different_hash(self):
        m = _import_script()
        assert m.compute_sha256(b"aaa") != m.compute_sha256(b"bbb")


class TestOutputFormat:
    """AC-05: Output per file is [IMPORTED] or [SKIPPED], summary line is correct."""

    def test_imported_line_format(self):
        m = _import_script()
        line = m.format_result("IMPORTED", "myfile.pdf")
        assert line == "[IMPORTED] myfile.pdf"

    def test_skipped_line_format(self):
        m = _import_script()
        line = m.format_result("SKIPPED", "already_there.pdf", reason="already exists")
        assert line == "[SKIPPED] already_there.pdf (already exists)"

    def test_failed_line_format(self):
        m = _import_script()
        line = m.format_result("FAILED", "broken.pdf", reason="HTTP 500")
        assert line == "[FAILED] broken.pdf (HTTP 500)"

    def test_summary_line_format(self):
        m = _import_script()
        summary = m.format_summary(imported=3, skipped=5, failed=1)
        assert summary == "Imported: 3 | Skipped: 5 | Failed: 1"


class TestDedupDecision:
    """AC-05: Script skips PDFs already in DB (hash already registered)."""

    def test_skip_when_hash_exists(self):
        m = _import_script()
        # Simulate check_hash_exists returning True
        with patch.object(m, "check_hash_exists", return_value=True):
            result = m.decide_action(
                file_hash="abc123",
                api_url="http://localhost:8000",
            )
        assert result == "skip"

    def test_upload_when_hash_not_exists(self):
        m = _import_script()
        with patch.object(m, "check_hash_exists", return_value=False):
            result = m.decide_action(
                file_hash="abc123",
                api_url="http://localhost:8000",
            )
        assert result == "upload"
