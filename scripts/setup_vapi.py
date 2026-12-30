"""Create or update the Vapi assistant, and connect a phone number to it.

    python -m scripts.setup_vapi                    update the assistant
    python -m scripts.setup_vapi --area-code 732    also get a free U.S. number, if there is none
    python -m scripts.setup_vapi --number-id ID     also connect a number you already have
"""
import argparse
import sys

import httpx

from app.agent.assistant import NAME, build_assistant
from app.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up the Vapi assistant.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--area-code", help="three-digit area code for a new free number")
    group.add_argument("--number-id", help="ID of an existing Vapi phone number to connect")
    options = parser.parse_args()

    settings = get_settings()
    missing = [n for n in ("vapi_api_key", "vapi_webhook_secret", "public_base_url") if not getattr(settings, n)]
    if missing:
        sys.exit("Set these in .env first: " + ", ".join(n.upper() for n in missing))

    headers = {"Authorization": f"Bearer {settings.vapi_api_key}"}
    with httpx.Client(base_url="https://api.vapi.ai", headers=headers, timeout=30) as client:

        def call(method: str, path: str, body: dict | None = None):
            response = client.request(method, path, json=body)
            if response.is_error:
                sys.exit(f"Vapi refused {method} {path} ({response.status_code}): {response.text[:600]}")
            return response.json()

        payload = build_assistant(settings.public_base_url, settings.vapi_webhook_secret)
        existing = next((a for a in call("GET", "/assistant") if a.get("name") == NAME), None)
        if existing:
            assistant = call("PATCH", f"/assistant/{existing['id']}", payload)
        else:
            assistant = call("POST", "/assistant", payload)
        print(f"Assistant {'updated' if existing else 'created'}: {assistant['id']}")

        numbers = call("GET", "/phone-number")
        connected = [n for n in numbers if n.get("assistantId") == assistant["id"]]
        if options.number_id:
            connected = [call("PATCH", f"/phone-number/{options.number_id}", {"provider": "vapi", "assistantId": assistant["id"]})]
        elif options.area_code and not connected:
            body = {"provider": "vapi", "name": NAME, "assistantId": assistant["id"], "numberDesiredAreaCode": options.area_code}
            connected = [call("POST", "/phone-number", body)]
        for number in connected:
            print(f"Phone number: {number.get('number') or 'being prepared, check the Vapi dashboard'}")
        if not connected:
            print("No phone number is connected. Numbers in this account:")
            for number in numbers:
                print(f"  {number['id']}  {number.get('number')}  in use: {bool(number.get('assistantId'))}")


if __name__ == "__main__":
    main()
