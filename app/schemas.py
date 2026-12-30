"""Validation and clean-up for patient data.

The REST API and the voice agent both use these models, so there is one set of
rules. Error messages are written to be read by a person, or said by the agent.
"""
import re
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, PlainSerializer, model_validator,
)

STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "washington dc": "DC", "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY",
    "louisiana": "LA", "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI",
    "minnesota": "MN", "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE",
    "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA",
    "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "puerto rico": "PR", "guam": "GU", "american samoa": "AS", "us virgin islands": "VI",
    "northern mariana islands": "MP",
}
STATE_CODES = set(STATES.values())
SEXES = {
    "male": "Male", "m": "Male", "female": "Female", "f": "Female", "other": "Other",
    "decline to answer": "Decline to Answer", "decline": "Decline to Answer",
}
# Words joined by a single space, hyphen or apostrophe: O'Brien, Smith-Jones, De La Cruz.
NAME = re.compile(r"[^\W\d_]+(?:[ '\-][^\W\d_]+)*'?")
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@(?:[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}")


def clean(value: Any) -> Any:
    """Collapse spaces and treat blank text as not given."""
    if isinstance(value, str):
        return " ".join(value.replace("\u2019", "'").split()) or None
    return value


def check_name(value: str) -> str:
    if len(value) > 50 or not NAME.fullmatch(value):
        raise ValueError("must be 1 to 50 letters; hyphens and apostrophes are allowed")
    return value.title() if value.islower() else value  # speech-to-text sometimes drops capitals


def parse_date(value: Any) -> Any:
    if isinstance(value, str):
        for style in ("%m/%d/%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(value.strip(), style).date()
            except ValueError:
                continue
        raise ValueError("must be a real date in MM/DD/YYYY format")
    return value


def check_birth_date(value: date) -> date:
    if value > datetime.now(UTC).date():
        raise ValueError("cannot be in the future")
    if value.year < 1900:
        raise ValueError("must be in the year 1900 or later")
    return value


def check_phone(value: str) -> str:
    digits = re.sub(r"[\s().+\-]", "", value)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if not re.fullmatch(r"[2-9][0-9]{9}", digits):
        raise ValueError("must be a 10-digit U.S. phone number, including the area code")
    return digits


def check_sex(value: str) -> str:
    if value.lower() not in SEXES:
        raise ValueError("must be Male, Female, Other, or Decline to Answer")
    return SEXES[value.lower()]


def check_state(value: str) -> str:
    code = STATES.get(value.lower().replace(".", ""), value.upper().replace(".", ""))
    if code not in STATE_CODES:
        raise ValueError("must be a U.S. state, such as Texas or TX")
    return code


def check_zip(value: str) -> str:
    match = re.fullmatch(r"([0-9]{5})(?:[\- ]?([0-9]{4}))?", value)
    if not match:
        raise ValueError("must be a 5-digit ZIP code, or 9 digits for ZIP+4")
    return f"{match[1]}-{match[2]}" if match[2] else match[1]


def check_email(value: str) -> str:
    if len(value) > 254 or ".." in value or not EMAIL.fullmatch(value):
        raise ValueError("must be a valid email address, such as name@example.com")
    return value.lower()


def check_member_id(value: str) -> str:
    compact = re.sub(r"[\s\-]", "", value).upper()
    if not re.fullmatch(r"[A-Z0-9]{1,50}", compact):
        raise ValueError("must contain only letters and numbers")
    return compact


def text(limit: int):
    def check(value: str) -> str:
        if len(value) > limit:
            raise ValueError(f"must be {limit} characters or fewer")
        return value

    return Annotated[str, BeforeValidator(clean), AfterValidator(check)]


def field(check):
    return Annotated[str, BeforeValidator(clean), AfterValidator(check)]


Name = field(check_name)
Phone = field(check_phone)
Sex = field(check_sex)
State = field(check_state)
Zip = field(check_zip)
Email = field(check_email)
MemberId = field(check_member_id)
UsDate = Annotated[
    date,
    BeforeValidator(parse_date),
    PlainSerializer(lambda value: value.strftime("%m/%d/%Y"), when_used="json"),
]
BirthDate = Annotated[UsDate, AfterValidator(check_birth_date)]
Blank = BeforeValidator(clean)  # lets "" mean "not given" on optional fields


class PatientCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: Name
    last_name: Name
    date_of_birth: BirthDate
    sex: Sex
    phone_number: Phone
    email: Annotated[Email | None, Blank] = None
    address_line_1: text(200)
    address_line_2: Annotated[text(100) | None, Blank] = None
    city: text(100)
    state: State
    zip_code: Zip
    insurance_provider: Annotated[text(100) | None, Blank] = None
    insurance_member_id: Annotated[MemberId | None, Blank] = None
    preferred_language: text(50) = "English"
    emergency_contact_name: Annotated[text(100) | None, Blank] = None
    emergency_contact_phone: Annotated[Phone | None, Blank] = None

    @model_validator(mode="before")
    @classmethod
    def default_language(cls, data: Any) -> Any:
        if isinstance(data, dict) and clean(data.get("preferred_language")) is None:
            return {k: v for k, v in data.items() if k != "preferred_language"}
        return data


class PatientUpdate(BaseModel):
    """Partial update: only the fields that are sent change. Optional fields can be
    cleared with null; required ones cannot."""

    model_config = ConfigDict(extra="forbid")

    first_name: Name = None
    last_name: Name = None
    date_of_birth: BirthDate = None
    sex: Sex = None
    phone_number: Phone = None
    email: Annotated[Email | None, Blank] = None
    address_line_1: text(200) = None
    address_line_2: Annotated[text(100) | None, Blank] = None
    city: text(100) = None
    state: State = None
    zip_code: Zip = None
    insurance_provider: Annotated[text(100) | None, Blank] = None
    insurance_member_id: Annotated[MemberId | None, Blank] = None
    preferred_language: text(50) = None
    emergency_contact_name: Annotated[text(100) | None, Blank] = None
    emergency_contact_phone: Annotated[Phone | None, Blank] = None

    @model_validator(mode="after")
    def something_to_change(self) -> "PatientUpdate":
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        return self


class PatientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    patient_id: uuid.UUID
    first_name: str
    last_name: str
    date_of_birth: UsDate
    sex: str
    phone_number: str
    email: str | None
    address_line_1: str
    address_line_2: str | None
    city: str
    state: str
    zip_code: str
    insurance_provider: str | None
    insurance_member_id: str | None
    preferred_language: str
    emergency_contact_name: str | None
    emergency_contact_phone: str | None
    created_at: datetime
    updated_at: datetime


def field_errors(errors: list[dict]) -> list[dict[str, str]]:
    """Turn Pydantic errors into {field, message} pairs a person can act on."""
    result = []
    for error in errors:
        names = [str(p) for p in error["loc"] if p not in ("body", "query", "path")]
        message = error["msg"].removeprefix("Value error, ")
        if error["type"] == "extra_forbidden":
            message = "is not a known field"
        elif error["type"] == "missing" or error.get("input", "") in (None, ""):
            message = "is required"
        result.append({"field": names[0] if names else "body", "message": message})
    return result
