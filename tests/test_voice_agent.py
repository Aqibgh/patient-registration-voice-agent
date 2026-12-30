from sqlalchemy.exc import OperationalError

from app import config
from app.agent.assistant import PATIENT_FIELDS, build_assistant, load_prompt
from app.schemas import PatientCreate
from app.services import patients, registration


def records(client, **params):
    return client.get("/patients", params=params).json()["data"]


def test_full_registration(client, agent, end_call, patient):
    assert agent("find_patient", {"phone_number": "5551234567"})["status"] == "not_found"
    review = agent("review_details", patient, as_text=True)
    assert review["status"] == "ready_to_confirm"
    assert review["read_back"] == (
        "Jane Davis, spelled D-A-V-I-S. born March 5, 1990. sex: Female. phone number 5 5 5, 1 2 3, 4 5 6 7. "
        "address: 12 Oak Street, Austin, Texas, 7 8 7 0 1."
    )
    assert records(client) == []  # nothing is saved before the caller says yes
    assert agent("save_details")["first_name"] == "Jane"
    end_call()
    assert [r["last_name"] for r in records(client)] == ["Davis"]
    assert "Registered" in client.get("/dashboard").text


def test_only_the_bad_fields_are_asked_for_again(client, agent, patient):
    result = agent("review_details", {**patient, "phone_number": "555", "date_of_birth": "01/01/2090"})
    assert result["status"] == "needs_correction"
    assert len(result["problems"]) == 2
    assert any(p.startswith("phone number must be a 10-digit") for p in result["problems"])
    assert "date of birth cannot be in the future" in result["problems"]
    assert agent("save_details")["status"] == "nothing_to_save"


def test_correction_replaces_the_draft(client, agent, patient):
    agent("review_details", {**patient, "last_name": "Davies"})
    agent("review_details", patient)
    agent("save_details")
    assert [r["last_name"] for r in records(client)] == ["Davis"]


def test_only_the_correction_is_read_again(client, agent, patient):
    agent("review_details", patient)
    review = agent("review_details", {**patient, "zip_code": "78702"})
    assert review["read_back"] == "ZIP code: 7 8 7 0 2."
    start_over = {**patient, "first_name": "Ana", "last_name": "Diaz", "city": "Dallas", "zip_code": "75201"}
    assert "born March 5, 1990" in agent("review_details", start_over)["read_back"]


def test_optional_details_are_offered_before_the_read_back(client, agent, patient):
    review = agent("review_details", {**patient, "optional_details_offered": False})
    assert review["status"] == "offer_optional_details"
    assert agent("save_details")["status"] == "nothing_to_save"
    assert agent("review_details", {**patient, "optional_details_offered": True})["status"] == "ready_to_confirm"


def test_names_without_capitals_are_fixed(client, agent, patient):
    review = agent("review_details", {**patient, "first_name": "ana maria", "last_name": "McDonald"})
    assert review["read_back"].startswith("Ana Maria McDonald")


def test_saving_twice_creates_one_patient(client, agent, patient):
    agent("review_details", patient)
    assert agent("save_details")["status"] == agent("save_details")["status"] == "saved"
    assert len(records(client)) == 1


def test_two_family_members_on_one_call(client, agent, patient):
    for name in ("Jane", "Tom"):
        agent("review_details", {**patient, "first_name": name})
        agent("save_details")
    assert sorted(agent("find_patient", {"phone_number": "5551234567"})["names"]) == ["Jane Davis", "Tom Davis"]


def test_second_call_keeps_the_first_patient(client, agent, patient):
    agent("review_details", patient, call_id="a")
    agent("save_details", call_id="a")
    agent("review_details", {**patient, "first_name": "Sam", "phone_number": "5550001111"}, call_id="b")
    agent("save_details", call_id="b")
    assert len(records(client)) == 2


def test_returning_caller_updates_the_record(client, agent, patient):
    agent("review_details", patient, call_id="a")
    agent("save_details", call_id="a")
    found = agent("find_patient", {"phone_number": "555-123-4567"}, call_id="b")
    assert found["names"] == ["Jane Davis"] and "1990" not in str(found)
    on_file = {"existing_phone_number": "5551234567", "existing_date_of_birth": "03/05/1990"}
    review = agent("review_details", {**on_file, "city": "Dallas", "email": ""}, call_id="b")
    assert review["read_back"] == "city: Dallas."
    agent("save_details", call_id="b")
    [record] = records(client)
    assert (record["city"], record["first_name"]) == ("Dallas", "Jane")


def test_moving_house_clears_the_old_unit(client, agent, patient):
    client.post("/patients", json={**patient, "address_line_2": "Apt 4B"})
    agent("review_details", {"existing_phone_number": patient["phone_number"],
                             "existing_date_of_birth": patient["date_of_birth"], "address_line_1": "9 Elm Road"})
    agent("save_details")
    assert records(client)[0]["address_line_1"] == "9 Elm Road"
    assert records(client)[0]["address_line_2"] is None


def test_update_needs_the_right_birth_date(client, agent, patient):
    client.post("/patients", json=patient)
    for birth_date in ("01/01/1980", "", "nonsense"):
        result = agent("review_details", {"existing_phone_number": "5551234567",
                                          "existing_date_of_birth": birth_date, "city": "Dallas"})
        assert result["status"] == "not_verified"
    assert agent("save_details")["status"] == "nothing_to_save"
    assert records(client)[0]["city"] == "Austin"


def test_identity_guesses_are_limited(client, agent, patient):
    client.post("/patients", json=patient)
    right = {"existing_phone_number": patient["phone_number"], "existing_date_of_birth": patient["date_of_birth"], "city": "Waco"}
    for day in ("01", "02", "03"):
        guess = {**right, "existing_date_of_birth": f"01/{day}/1990"}
        assert agent("review_details", guess)["status"] == "not_verified"
    assert agent("review_details", right)["status"] == "locked"
    assert agent("review_details", right, call_id="another-call")["status"] == "ready_to_confirm"


def test_save_needs_an_answer_after_the_read_back(client, agent, patient):
    agent("review_details", patient)
    history = [{"role": "user", "message": "My ZIP is 78701"}, {"role": "tool_call_result", "name": "review_details"},
               {"role": "bot", "message": "Is everything correct?"}]
    assert agent("save_details", history=history)["status"] == "not_confirmed"
    assert records(client) == []
    history.append({"role": "user", "message": "Yes"})
    assert agent("save_details", history=history)["status"] == "saved"


def register(agent, patient, call_id="call-1"):
    agent("review_details", patient, call_id=call_id)
    return agent("save_details", call_id=call_id)


def test_first_appointment(client, agent, patient):
    assert agent("book_appointment", {"slot_id": "2027-01-04T09:00"})["status"] == "not_registered"
    times = register(agent, patient)["times"]
    assert len({t["slot_id"][:10] for t in times}) == 3  # three different days
    assert agent("book_appointment", {"slot_id": times[0]["slot_id"]})["time"] == times[0]["say"]
    assert agent("book_appointment", {"slot_id": times[1]["slot_id"]})["status"] == "booked"  # changed their mind
    assert times[0]["slot_id"] in [t["slot_id"] for t in agent("save_details")["times"]]  # the first one is free again
    year, month, day = times[1]["slot_id"][:10].split("-")
    assert f"{month}/{day}/{year}" in client.get("/dashboard").text


def test_a_time_cannot_be_booked_twice(client, agent, patient):
    slot = register(agent, patient)["times"][0]["slot_id"]
    second = register(agent, {**patient, "first_name": "Tom"}, call_id="b")
    assert slot in [t["slot_id"] for t in second["times"]]
    assert agent("book_appointment", {"slot_id": slot})["status"] == "booked"
    refused = agent("book_appointment", {"slot_id": slot}, call_id="b")
    assert refused["status"] == "not_available" and slot not in [t["slot_id"] for t in refused["times"]]
    for bad in ("", "tomorrow", "2020-01-01T09:00"):
        assert agent("book_appointment", {"slot_id": bad}, call_id="b")["status"] == "not_available"


def test_database_failure_is_explained_and_can_be_retried(client, agent, patient, monkeypatch):
    agent("review_details", patient)
    real = patients.add_patient

    def broken(*_):
        raise OperationalError("INSERT", {}, Exception("down"))

    monkeypatch.setattr(patients, "add_patient", broken)
    result = agent("save_details")
    assert result["status"] == "failed" and "nothing was saved" in result["next"]
    monkeypatch.setattr(patients, "add_patient", real)
    assert agent("save_details")["status"] == "saved"
    assert len(records(client)) == 1


def test_dropped_call_saves_nothing_but_is_recorded(client, agent, end_call, patient):
    agent("review_details", patient)
    end_call()
    end_call()  # Vapi may deliver the same report twice
    assert records(client) == []
    assert client.get("/dashboard").text.count("Dropped before confirmation") == 1


def test_unknown_tool_or_broken_arguments_do_not_crash(client, agent):
    assert agent("no_such_tool")["status"] == "failed"
    assert agent("review_details", {"first_name": ["x"]})["status"] == "needs_correction"


def test_webhook_needs_the_secret(client, monkeypatch):
    body = {"message": {"type": "tool-calls", "call": {"id": "x"}, "toolCallList": []}}
    assert client.post("/vapi/webhook", json=body).status_code == 401
    assert client.post("/vapi/webhook", json=body, headers={"X-Vapi-Secret": "wrong"}).status_code == 401
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "")
    config.get_settings.cache_clear()
    assert client.post("/vapi/webhook", json=body, headers={"X-Vapi-Secret": ""}).status_code == 401


def test_assistant_matches_the_backend():
    assistant = build_assistant("https://example.com/", "s")
    names = {t["function"]["name"] for t in assistant["model"]["tools"] if t["type"] == "function"}
    assert names == set(registration.TOOLS)
    assert set(PATIENT_FIELDS) == set(PatientCreate.model_fields)
    assert assistant["server"]["url"] == "https://example.com/vapi/webhook"
    prompt = load_prompt()
    assert "<!--" not in prompt and all(f"`{name}`" in prompt for name in names)
