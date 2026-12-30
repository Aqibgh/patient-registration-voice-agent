"""The Vapi assistant, defined in code so changes are reviewed and repeatable.
scripts/setup_vapi.py sends it to Vapi."""
import re
from pathlib import Path
from typing import Any

PROMPT_FILE = Path(__file__).with_name("prompt.md")
NAME = "Patient Registration"


def load_prompt() -> str:
    source = PROMPT_FILE.read_text(encoding="utf-8")
    return re.sub(r"<!--.*?-->\n?", "", source, flags=re.S).strip()


def text(description: str, **extra: Any) -> dict[str, Any]:
    return {"type": "string", "description": description, **extra}


PATIENT_FIELDS = {
    "first_name": text("First name, using the caller's spelling"),
    "last_name": text("Last name, using the caller's spelling"),
    "date_of_birth": text("MM/DD/YYYY"),
    "sex": text("As stated by the caller", enum=["Male", "Female", "Other", "Decline to Answer"]),
    "phone_number": text("Every digit the caller gave, digits only. Do not add or remove digits."),
    "address_line_1": text("Street number and street name"),
    "address_line_2": text("Apartment, suite or unit"),
    "city": text("City"),
    "state": text("Two-letter U.S. state code"),
    "zip_code": text("5 digits, or ZIP+4"),
    "email": text("Email address, written normally, such as name@example.com"),
    "insurance_provider": text("Insurance company"),
    "insurance_member_id": text("Member ID, letters and numbers only"),
    "preferred_language": text("Preferred language, in English, such as Spanish"),
    "emergency_contact_name": text("Emergency contact's full name"),
    "emergency_contact_phone": text("Emergency contact's phone number, digits only"),
}


def tool(name: str, description: str, properties: dict, required: list[str], waiting: tuple[str, str] | None = None) -> dict:
    result: dict[str, Any] = {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }
    if waiting:  # spoken while the tool runs, so the caller never hears silence
        english, spanish = waiting
        result["messages"] = [{"type": "request-start", "contents": [
            {"type": "text", "text": english, "language": "en"},
            {"type": "text", "text": spanish, "language": "es"},
        ]}]
    return result


def build_assistant(base_url: str, webhook_secret: str) -> dict[str, Any]:
    tools = [
        tool(
            "find_patient",
            "Check whether a phone number is already registered. Use it once, as soon as you have the number.",
            {"phone_number": PATIENT_FIELDS["phone_number"]},
            ["phone_number"],
        ),
        tool(
            "review_details",
            "Check the caller's details and get the text to read back. This does not save. Send every detail "
            "collected so far. Leave out anything the caller did not give. To update an existing record, send the "
            "two existing_ values plus only the details that change.",
            {
                **PATIENT_FIELDS,
                "optional_details_offered": {
                    "type": "boolean",
                    "description": "True only if you already offered insurance, emergency contact and preferred "
                                   "language in this call, or this is an update to an existing record",
                },
                "existing_phone_number": text("Only for updates: the phone number on file"),
                "existing_date_of_birth": text("Only for updates: the date of birth on file, MM/DD/YYYY"),
            },
            ["optional_details_offered"],
            ("Let me check those details.", "Permítame revisar esos datos."),
        ),
        tool(
            "save_details",
            "Save the details that were just read back. Only use it after the caller clearly says they are correct.",
            {},
            [],
            ("One moment while I save that.", "Un momento mientras lo guardo."),
        ),
        tool(
            "book_appointment",
            "Book the first appointment, after the registration is saved. Use a slot_id from the times you were given.",
            {"slot_id": text("The slot_id of the time the caller chose, such as 2027-01-04T09:00")},
            ["slot_id"],
        ),
        {"type": "endCall"},
    ]
    return {
        "name": NAME,
        "firstMessage": "Thanks for calling! This is Ava, the clinic's automated assistant. I can get you registered "
                        "as a patient in just a few minutes. Could I start with your first and last name?",
        "model": {
            "provider": "openai",
            "model": "gpt-4.1",
            "temperature": 0.3,
            "messages": [{"role": "system", "content": load_prompt()}],
            "tools": tools,
        },
        "voice": {"provider": "vapi", "voiceId": "Savannah"},
        # "multi" understands English and Spanish in the same call.
        "transcriber": {"provider": "deepgram", "model": "nova-3", "language": "multi"},
        # Answer quickly, except when the caller is reading out numbers or letters: people pause there.
        "startSpeakingPlan": {
            "waitSeconds": 0.2,
            "transcriptionEndpointingPlan": {
                "onPunctuationSeconds": 0.2, "onNoPunctuationSeconds": 0.8, "onNumberSeconds": 0.8,
            },
            "customEndpointingRules": [{
                "type": "assistant",
                "regex": "phone|spell|member|insurance|emergency|tel[eé]fono|deletre|seguro|emergencia",
                "regexOptions": [{"type": "ignore-case", "enabled": True}],
                "timeoutSeconds": 1.5,
            }],
        },
        "hooks": [
            {
                "on": "customer.speech.timeout",
                "options": {"timeoutSeconds": 12, "triggerMaxCount": 2, "triggerResetMode": "onUserSpeech"},
                "do": [{"type": "say", "exact": "Are you still there? Take your time."}],
            },
            {
                # Still silent after both check-ins: hang up instead of holding the line open.
                "on": "customer.speech.timeout",
                "options": {"timeoutSeconds": 30, "triggerMaxCount": 1, "triggerResetMode": "onUserSpeech"},
                "do": [{"type": "tool", "tool": {"type": "endCall"}}],
            },
        ],
        "backgroundSound": "off",
        "maxDurationSeconds": 600,
        "server": {
            "url": f"{base_url.rstrip('/')}/vapi/webhook",
            "headers": {"X-Vapi-Secret": webhook_secret},
            "timeoutSeconds": 20,
        },
        "serverMessages": ["tool-calls", "end-of-call-report"],
    }
