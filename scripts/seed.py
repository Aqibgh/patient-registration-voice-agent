"""Add two made-up patients, if they are not there already: python -m scripts.seed"""
from sqlalchemy.orm import Session

from app.db import create_tables, get_engine
from app.schemas import PatientCreate
from app.services import patients

SEED = [
    PatientCreate(
        first_name="Jane", last_name="Doe", date_of_birth="04/12/1988", sex="Female", phone_number="2025550143",
        address_line_1="120 Maple Street", address_line_2="Apt 4B", city="Somerset", state="NJ", zip_code="08873",
        insurance_provider="Example Health", insurance_member_id="EXH123456",
    ),
    PatientCreate(
        first_name="Miguel", last_name="Santos", date_of_birth="09/30/1975", sex="Male", phone_number="2025550178",
        address_line_1="58 Ocean Avenue", city="Tampa", state="FL", zip_code="33602", preferred_language="Spanish",
        emergency_contact_name="Rosa Santos", emergency_contact_phone="2025550179",
    ),
]


def main() -> None:
    create_tables()
    with Session(get_engine()) as session:
        for patient in SEED:
            if patients.list_patients(session, phone_number=patient.phone_number):
                print(f"Already there: {patient.first_name} {patient.last_name}")
            else:
                patients.add_patient(session, patient)
                print(f"Added: {patient.first_name} {patient.last_name}")
        session.commit()


if __name__ == "__main__":
    main()
