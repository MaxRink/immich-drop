"""The app imports with a throwaway state DB and serves its pages."""
import os
import tempfile

os.environ.setdefault("STATE_DB", os.path.join(tempfile.mkdtemp(), "state.db"))
os.environ.setdefault("SESSION_SECRET", "test")

from fastapi.testclient import TestClient  # noqa: E402

import app.app as drop  # noqa: E402


def test_pages():
    client = TestClient(drop.app)
    assert client.get("/login").status_code == 200
    assert client.get("/menu", follow_redirects=False).status_code in (302, 307)
    assert "chunked_uploads_enabled" in client.get("/api/config").json()
