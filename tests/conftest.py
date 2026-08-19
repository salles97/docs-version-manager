"""Shared pytest configuration."""

import asyncio
import os
import sys

os.environ.setdefault("API_KEY", "test-key")
os.environ.setdefault("GITHUB_ORG", "acme")
os.environ.setdefault("GITHUB_REPOSITORY", "docs")

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
