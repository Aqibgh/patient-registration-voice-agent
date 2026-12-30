import pytest
from fastapi.testclient import TestClient

from app import config, db

SECRET = "test-secret"


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The app on a fresh database file. Environment variables win over any .env."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path.as_posix()}/test.db")
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("API_KEY", "")
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    from app.main import app

    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    db.get_engine().dispose()
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()


@pytest.fixture
def patient():
    return {
        "first_name": "Jane", "last_name": "Davis", "date_of_birth": "03/05/1990", "sex": "Female",
        "phone_number": "(555) 123-4567", "address_line_1": "12 Oak Street", "city": "Austin",
        "state": "Texas", "zip_code": "78701",
    }


@pytest.fixture
def agent(client):
    """Calls a tool the way Vapi does, and returns the parsed result."""
    import json

    def call(tool, args=None, call_id="call-1", as_text=False, history=None):
        arguments = args or {}
        body = {"message": {"type": "tool-calls", "call": {"id": call_id}, "toolCallList": [
            {"id": "t1", "type": "function",
             "function": {"name": tool, "arguments": json.dumps(arguments) if as_text else arguments}}]}}
        if history:
            body["message"]["artifact"] = {"messages": history}
        response = client.post("/vapi/webhook", json=body, headers={"X-Vapi-Secret": SECRET})
        assert response.status_code == 200
        [result] = response.json()["results"]
        assert result["toolCallId"] == "t1" and "\n" not in result["result"]
        return json.loads(result["result"])

    return call


@pytest.fixture
def end_call(client):
    def end(call_id="call-1", reason="customer-ended-call", transcript="AI: Hello\nUser: Hi"):
        body = {"message": {"type": "end-of-call-report", "call": {"id": call_id}, "endedReason": reason,
                            "endedAt": "2026-12-30T10:00:00.000Z", "artifact": {"transcript": transcript}}}
        assert client.post("/vapi/webhook", json=body, headers={"X-Vapi-Secret": SECRET}).status_code == 200

    return end
