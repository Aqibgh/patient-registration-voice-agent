import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app import config, db


def create(client, patient, **changes):
    response = client.post("/patients", json={**patient, **changes})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def test_create_cleans_and_returns_the_record(client, patient):
    response = client.post("/patients", json=patient)
    body = response.json()
    assert response.status_code == 201 and body["error"] is None
    data = body["data"]
    assert uuid.UUID(data["patient_id"])
    assert (data["phone_number"], data["state"], data["date_of_birth"]) == ("5551234567", "TX", "03/05/1990")
    assert data["preferred_language"] == "English" and data["email"] is None
    assert datetime.fromisoformat(data["created_at"]).utcoffset() == timedelta(0)


def test_record_survives_a_restart(client, patient):
    created = create(client, patient)
    db.get_engine().dispose()
    db.get_engine.cache_clear()
    assert client.get(f"/patients/{created['patient_id']}").json()["data"] == created


@pytest.mark.parametrize("field, value", [
    ("first_name", ""), ("first_name", "J4ne"), ("first_name", "a" * 51), ("last_name", "-"),
    ("date_of_birth", (datetime.now(UTC) + timedelta(days=2)).strftime("%m/%d/%Y")),
    ("date_of_birth", "02/30/1990"), ("date_of_birth", "sometime"), ("date_of_birth", 5), ("date_of_birth", "01/01/1899"),
    ("sex", "yes"), ("phone_number", "555"), ("phone_number", "15551234"), ("phone_number", "0551234567"),
    ("email", "jane@"), ("email", "jane@x..com"), ("state", "ZZ"), ("zip_code", "787"), ("zip_code", "787011"),
    ("city", ""), ("city", "a" * 101), ("address_line_1", "   "), ("insurance_member_id", "AB*1"),
    ("emergency_contact_phone", "12345"), ("made_up_field", "x"), ("patient_id", str(uuid.uuid4())),
])
def test_bad_values_name_the_field(client, patient, field, value):
    response = client.post("/patients", json={**patient, field: value})
    body = response.json()
    assert response.status_code == 422 and body["data"] is None
    assert [f["field"] for f in body["error"]["fields"]] == [field]


@pytest.mark.parametrize("field, value, stored", [
    ("last_name", "O\u2019Brien", "O'Brien"), ("last_name", "Smith-Jones", "Smith-Jones"), ("last_name", "De La Cruz", "De La Cruz"),
    ("first_name", "José", "José"), ("phone_number", "+1 555-123-4567", "5551234567"), ("zip_code", "787011234", "78701-1234"),
    ("sex", "decline to answer", "Decline to Answer"), ("date_of_birth", "1990-03-05", "03/05/1990"), ("email", "", None),
    ("state", "D.C.", "DC"), ("preferred_language", "", "English"), ("preferred_language", None, "English"),
    ("insurance_member_id", "abc-123 4", "ABC1234"),
])
def test_reasonable_values_are_accepted(client, patient, field, value, stored):
    assert create(client, patient, **{field: value})[field] == stored


@pytest.mark.parametrize("field", ["first_name", "last_name", "date_of_birth", "sex", "phone_number",
                                   "address_line_1", "city", "state", "zip_code"])
def test_required_fields(client, patient, field):
    del patient[field]
    response = client.post("/patients", json=patient)
    assert response.status_code == 422
    assert response.json()["error"]["fields"] == [{"field": field, "message": "is required"}]


def test_filters(client, patient):
    create(client, patient)
    create(client, patient, first_name="Sam", last_name="Lee", phone_number="5559876543", date_of_birth="01/02/1980")

    def names(**params):
        return [p["first_name"] for p in client.get("/patients", params=params).json()["data"]]

    assert sorted(names()) == ["Jane", "Sam"]
    assert names(last_name="davis") == ["Jane"]
    assert names(date_of_birth="01/02/1980") == names(date_of_birth="1980-01-02") == ["Sam"]
    assert names(phone_number="(555) 987-6543") == ["Sam"]
    assert names(last_name="Lee", phone_number="5551234567") == []
    assert len(names(last_name="", phone_number="")) == 2
    assert len(names(limit=1)) == 1
    assert client.get("/patients", params={"date_of_birth": "nope"}).status_code == 422


def test_partial_update(client, patient):
    created = create(client, patient, email="jane@example.com")
    url = f"/patients/{created['patient_id']}"
    data = client.put(url, json={"city": "Dallas", "email": None}).json()["data"]
    assert (data["city"], data["email"], data["first_name"]) == ("Dallas", None, "Jane")
    assert data["created_at"] == created["created_at"] and data["updated_at"] > created["updated_at"]
    for bad in ({}, {"first_name": None}, {"zip_code": "1"}, {"created_at": "2020-01-01"}):
        assert client.put(url, json=bad).status_code == 422, bad


def test_soft_delete(client, patient):
    from sqlalchemy import text
    url = f"/patients/{create(client, patient)['patient_id']}"
    assert client.delete(url).json()["data"]["deleted_at"]
    assert client.get("/patients").json()["data"] == []
    for response in (client.get(url), client.put(url, json={"city": "X"}), client.delete(url)):
        assert response.status_code == 404 and response.json()["data"] is None
    with db.get_engine().connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM patients WHERE deleted_at IS NOT NULL")).scalar() == 1


def test_other_errors_use_the_same_shape(client):
    bad_json = client.post("/patients", content="{oops", headers={"Content-Type": "application/json"})
    responses = {400: bad_json, 404: client.get("/nowhere"), 405: client.patch("/patients"), 422: client.get("/patients/not-a-uuid")}
    for status, response in responses.items():
        assert response.status_code == status
        assert response.json()["data"] is None and response.json()["error"]["message"]


def test_database_failure_is_a_clean_500(client, patient, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from app.services import patients

    def broken(*_, **__):
        raise OperationalError("INSERT secret", {}, Exception("down"))

    monkeypatch.setattr(patients, "add_patient", broken)
    response = client.post("/patients", json=patient)
    assert response.status_code == 500 and "secret" not in response.text and response.json()["data"] is None


def test_api_key_when_configured(client, monkeypatch):
    monkeypatch.setenv("API_KEY", "k1")
    config.get_settings.cache_clear()
    assert client.get("/patients").status_code == 401
    assert client.get("/patients", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/patients", headers={"X-API-Key": "k1"}).status_code == 200
    assert client.get("/dashboard").status_code == 401
    assert client.get("/dashboard", auth=("anyone", "k1")).status_code == 200


def test_dashboard_shows_patients_and_escapes_html(client, patient, agent, end_call):
    create(client, patient, address_line_1="<script>alert(1)</script>")
    agent("review_details", patient)
    end_call(transcript="<b>hello</b>")
    page = client.get("/dashboard").text
    assert "Jane Davis" in page and "Dropped before confirmation" in page
    assert "<script>" not in page and "<b>hello" not in page
    assert client.get("/", follow_redirects=False).headers["location"] == "/dashboard"
    assert client.get("/health").json()["data"] == {"status": "ok"}
