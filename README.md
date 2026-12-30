# Patient Registration Voice Agent

Call a U.S. phone number, talk to an AI intake coordinator, and your details are saved as a patient record. A REST API and a small dashboard show what was saved.

| | |
|---|---|
| **Phone number** | Shared with the reviewer directly, to protect the demo's call credit |
| **API base URL** | https://patient-registration-voice-agent.vercel.app |
| **Dashboard** | https://patient-registration-voice-agent.vercel.app/dashboard |

This is a demo. Please use made-up details only.

## How it works

```
Caller <-> Vapi (phone line, speech-to-text, GPT-4.1, voice)
                |  webhook, protected by a shared secret
                v
         FastAPI  app/api/vapi.py       phone webhook
                  app/api/patients.py   REST API
                  app/api/dashboard.py  dashboard
                |
         app/services/                  the only code that touches records
                |
             PostgreSQL
```

| Part | Where |
|---|---|
| Voice agent prompt, with comments | `app/agent/prompt.md` |
| Agent settings: tools, voice, timing | `app/agent/assistant.py` |
| Call logic: review, confirm, save | `app/services/registration.py` |
| First appointments | `app/services/appointments.py` |
| Validation rules | `app/schemas.py` |
| Tables and constraints | `app/models.py` |

### The main design decision

**The language model never writes to the database.** It has four tools:

1. `find_patient` checks whether a phone number is already registered.
2. `review_details` validates everything, stores a draft, and returns the text to read back.
3. `save_details` takes no patient data. It saves the stored draft, and refuses if the caller has not spoken since the read-back.
4. `book_appointment` books one of the times the backend offered, after the registration is saved.

The backend writes the read-back from the same draft it later saves, so a detail cannot change between the caller's "yes" and the database. The phone agent and the REST API share the same validation and service code.

## API

Responses always look like `{"data": ..., "error": null}` or `{"data": null, "error": {"message": ..., "fields": [...]}}`.

| Method | Path | Notes |
|---|---|---|
| GET | `/patients` | Filters: `last_name`, `date_of_birth`, `phone_number`. Paging: `limit` (default 100), `offset` |
| GET | `/patients/{id}` | |
| POST | `/patients` | Returns 201 |
| PUT | `/patients/{id}` | Partial update. Send `null` to clear an optional field |
| DELETE | `/patients/{id}` | Soft delete, sets `deleted_at` |
| GET | `/health` | Also checks the database |

Status codes: 400 for broken JSON, 401 for a missing key when one is set, 404 not found, 422 for invalid fields, 500 for server errors. Interactive docs are at `/docs`.

```bash
curl -X POST "$BASE_URL/patients" -H "Content-Type: application/json" -d '{
  "first_name": "Jane", "last_name": "Davis", "date_of_birth": "03/05/1990", "sex": "Female",
  "phone_number": "5551234567", "address_line_1": "12 Oak Street", "city": "Austin",
  "state": "TX", "zip_code": "78701"}'
curl "$BASE_URL/patients?last_name=Davis"
```

## Run it locally

Needs Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install ".[dev]"
cp .env.example .env
python -m scripts.seed           # optional: two made-up patients
uvicorn app.main:app --reload
pytest
```

With no changes to `.env`, it uses a local SQLite file.

## Deploy it

1. Create a PostgreSQL database and copy its pooled connection URL.
2. Deploy to Vercel with `DATABASE_URL` and `VAPI_WEBHOOK_SECRET` set. Tables are created on first start.
3. In your local `.env`, set `VAPI_API_KEY`, `PUBLIC_BASE_URL` and the same `VAPI_WEBHOOK_SECRET`. Then run:

```bash
python -m scripts.setup_vapi --area-code 732
```

This creates the assistant and a free U.S. number. Run it again without the option after changing the prompt.

| Variable | Needed for | Meaning |
|---|---|---|
| `DATABASE_URL` | App | PostgreSQL or SQLite URL |
| `VAPI_WEBHOOK_SECRET` | App and setup script | Shared secret; webhooks are refused without it |
| `API_KEY` | Optional | Locks the API (`X-API-Key` header) and the dashboard (as the password) |
| `VAPI_API_KEY` | Setup script only | Vapi private key |
| `PUBLIC_BASE_URL` | Setup script only | Address of the deployed app |

## Why these tools

- **Vapi** handles the phone line, speech and interruptions, which left more time for the conversation and the backend.
- **GPT-4.1** follows multi-step instructions and calls tools reliably, and is quick enough for a phone call.
- **Deepgram Nova-3, multilingual** understands English and Spanish in the same call.
- **FastAPI and Pydantic** give one set of validation rules for both the API and the agent.
- **PostgreSQL** keeps the data safe across restarts and enforces the constraints as a second check.

## When things go wrong

| Situation | What happens |
|---|---|
| Invalid date, phone number or other detail | The backend names the bad fields and the agent asks only for those |
| Caller corrects something after the read-back | The draft is replaced, and only the correction is read back and confirmed |
| Caller wants to start over | The agent begins again; nothing was saved |
| Call drops before the caller confirms | No patient is created. The dashboard shows "Dropped before confirmation" |
| Database write fails | The transaction is undone, and the caller is told and offered another try |
| The model or Vapi repeats a save | The same result is returned, with no second patient |
| Caller keeps giving the wrong date of birth | After three tries, that call can no longer change an existing record |
| Two callers want the same appointment | A database constraint lets one have it; the other is offered new times |
| Caller goes silent | The agent checks in twice, then ends the call |

## Extras included

- Recognizes returning callers by phone number and updates their record after checking their date of birth
- A first appointment after registration, on a made-up clinic schedule
- Spanish
- A transcript stored for each call
- Dashboard
- Automated tests for the API and the call logic

## Known limits and choices

- **Not HIPAA compliant.** The final details are logged to stdout, as the task asked. A real system must not do that.
- **The API is open unless `API_KEY` is set**, to make review easy.
- **Phone numbers can be shared**, because families often share one. The date of birth tells records apart.
- **Phone validation checks the length and first digit**, not whether the number really exists. This allows common test numbers such as 555-123-4567.
- **Names may contain spaces**, for names such as "De La Cruz". The original rule listed letters, hyphens and apostrophes only.
- **Identity checks are limited per call, not per phone number.** Someone could call again and guess more.
- **The agent judges what counts as a "yes".** The backend checks only that the caller spoke after the read-back.
- **Appointments are a mock schedule** with three times each working day. There is no cancelling or time zone handling.

## Next steps

1. Limit identity checks across calls, and add request rate limits.
2. Let a caller resume after a dropped call.
3. Add automated conversation tests that run simulated callers against the prompt.
4. Use database migrations instead of creating tables at startup.
5. Connect appointments to a real clinic calendar.
