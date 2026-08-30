"""
SMS dispatch via Africa's Talking.

Runs in MOCK MODE by default (prints to console/log instead of sending a real
SMS) so you can develop and demo without live AT credentials. Set real
credentials via environment variables to send actual SMS.
"""
import os
import logging
from dotenv import load_dotenv
from pathlib import Path

# Load .env from repo root (two levels above this file)
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

logger = logging.getLogger("afyalink.sms")

AT_USERNAME = os.getenv("AT_USERNAME", "")
AT_API_KEY = os.getenv("AT_API_KEY", "")
MOCK_MODE = not (AT_USERNAME and AT_API_KEY)

_at_sms = None
if not MOCK_MODE:
    try:
        import africastalking

        africastalking.initialize(AT_USERNAME, AT_API_KEY)
        _at_sms = africastalking.SMS
    except Exception as e:
        logger.error("Failed to initialize Africa's Talking SDK: %s", e)
        MOCK_MODE = True


def send_sms(phone_number: str, message: str) -> dict:
    """
    Sends an SMS. Returns {"status": "sent"|"mock_sent"|"failed", "detail": ...}
    """
    # Sanitize/normalize phone number (trim spaces, ensure leading '+')
    if phone_number is None:
        phone_number = ""
    phone_number = phone_number.strip()
    if phone_number.startswith("0"):
        # convert local Kenyan format 07... -> +2547...
        phone_number = "+254" + phone_number[1:]
    elif phone_number.startswith("254"):
        phone_number = "+" + phone_number

    if MOCK_MODE:
        logger.info("[MOCK SMS] To: %s | Message: %s", phone_number, message)
        print(f"\n--- MOCK SMS ---\nTo: {phone_number}\nMessage: {message}\n----------------\n")
        return {"status": "mock_sent", "detail": "AT credentials not set — printed instead of sent."}

    try:
        response = _at_sms.send(message, [phone_number])
        logger.info("SMS sent via AT to %s: %s", phone_number, response)
        return {"status": "sent", "detail": str(response)}
    except Exception as e:
        logger.error("SMS send failed to %s: %s", phone_number, e)
        return {"status": "failed", "detail": str(e)}
