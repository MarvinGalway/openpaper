"""
Pytest configuration: ensure tests always use an in-memory SQLite DB
regardless of any DATABASE_URL set in .env.
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
# Force SQLite even if .env already set a PostgreSQL URL
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
