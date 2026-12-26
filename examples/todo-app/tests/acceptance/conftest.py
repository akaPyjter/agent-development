import os

import httpx2
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """The running application when AGENT_DEV_URL is set, otherwise one inside the test."""
    url = os.environ.get("AGENT_DEV_URL")
    if url:
        with httpx2.Client(base_url=url, follow_redirects=True, trust_env=False) as remote:
            yield remote
    else:
        from app import app

        with TestClient(app) as local:
            yield local
