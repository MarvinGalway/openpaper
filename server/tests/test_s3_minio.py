"""
Phase 1 — MinIO Storage
Tests for AC-01 and AC-02.
"""
import importlib
import os
import sys
from unittest.mock import MagicMock, patch

import pytest


def _reload_s3_module(env: dict):
    """Reload s3.py with a given environment so module-level constants are re-evaluated."""
    with patch.dict(os.environ, env, clear=False):
        # Remove cached module so module-level code re-runs
        for key in list(sys.modules.keys()):
            if "app.helpers.s3" in key:
                del sys.modules[key]
        import app.helpers.s3 as s3_mod

        return s3_mod


class TestAC01BotoClientReceivesEndpointUrl:
    """AC-01: boto3 client receives endpoint_url when AWS_ENDPOINT_URL is set."""

    def test_boto3_client_called_with_endpoint_url_when_env_set(self):
        endpoint = "http://localhost:9000"
        with patch.dict(os.environ, {"AWS_ENDPOINT_URL": endpoint}, clear=False):
            with patch("boto3.client") as mock_boto:
                mock_boto.return_value = MagicMock()
                # Force reload so __init__ picks up the env var
                for key in list(sys.modules.keys()):
                    if "app.helpers.s3" in key:
                        del sys.modules[key]
                import app.helpers.s3  # noqa: F401 — side effect: instantiates S3Service

                call_kwargs = mock_boto.call_args[1]
                assert call_kwargs.get("endpoint_url") == endpoint, (
                    f"Expected endpoint_url={endpoint!r} in boto3.client call, got {call_kwargs}"
                )

    def test_boto3_client_has_no_endpoint_url_when_env_not_set(self):
        env_without = {k: v for k, v in os.environ.items() if k != "AWS_ENDPOINT_URL"}
        with patch.dict(os.environ, {}, clear=True):
            # Restore everything except AWS_ENDPOINT_URL
            os.environ.update(env_without)
            with patch("boto3.client") as mock_boto:
                mock_boto.return_value = MagicMock()
                for key in list(sys.modules.keys()):
                    if "app.helpers.s3" in key:
                        del sys.modules[key]
                import app.helpers.s3  # noqa: F401

                call_kwargs = mock_boto.call_args[1]
                assert "endpoint_url" not in call_kwargs, (
                    f"endpoint_url should not be passed when AWS_ENDPOINT_URL is unset, got {call_kwargs}"
                )


class TestAC02FileUrlUsesHttpInLocalMode:
    """AC-02: file_url uses http:// pointing to MinIO when AWS_ENDPOINT_URL is set."""

    def test_build_file_url_returns_minio_url_when_endpoint_set(self):
        endpoint = "http://localhost:9000"
        bucket = "openpaper"
        with patch.dict(
            os.environ,
            {"AWS_ENDPOINT_URL": endpoint, "S3_BUCKET_NAME": bucket},
            clear=False,
        ):
            with patch("boto3.client", return_value=MagicMock()):
                for key in list(sys.modules.keys()):
                    if "app.helpers.s3" in key:
                        del sys.modules[key]
                import app.helpers.s3 as s3_mod

                svc = s3_mod.S3Service()
                url = svc._build_file_url("uploads/abc-test.pdf")
                assert url.startswith("http://"), f"Expected http:// URL, got {url}"
                assert "localhost:9000" in url, f"Expected MinIO host in URL, got {url}"
                assert "uploads/abc-test.pdf" in url

    def test_build_file_url_returns_cloudflare_url_when_no_endpoint(self):
        env_without = {k: v for k, v in os.environ.items() if k != "AWS_ENDPOINT_URL"}
        cloudflare_bucket = "my-cf-bucket.example.com"
        with patch.dict(
            os.environ,
            {"CLOUDFLARE_BUCKET_NAME": cloudflare_bucket},
            clear=True,
        ):
            os.environ.update(env_without)
            os.environ["CLOUDFLARE_BUCKET_NAME"] = cloudflare_bucket
            if "AWS_ENDPOINT_URL" in os.environ:
                del os.environ["AWS_ENDPOINT_URL"]
            with patch("boto3.client", return_value=MagicMock()):
                for key in list(sys.modules.keys()):
                    if "app.helpers.s3" in key:
                        del sys.modules[key]
                import app.helpers.s3 as s3_mod

                svc = s3_mod.S3Service()
                url = svc._build_file_url("uploads/abc-test.pdf")
                assert url.startswith("https://"), f"Expected https:// URL, got {url}"
                assert cloudflare_bucket in url
