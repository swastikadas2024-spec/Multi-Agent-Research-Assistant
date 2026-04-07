"""SMS verification service using Twilio."""
import os
from dotenv import load_dotenv
from twilio.rest import Client

load_dotenv()

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER", "")


class SMSService:
    """Service for sending SMS verification codes."""
    
    def __init__(self):
        if TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN:
            self.client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
            self.enabled = True
        else:
            self.enabled = False
            self.client = None
    
    def send_verification_code(self, phone_number: str, code: str) -> bool:
        """Send SMS verification code to phone number."""
        if not self.enabled:
            print(f"[DEMO MODE] SMS to {phone_number}: Your verification code is {code}")
            return True
        
        try:
            message = self.client.messages.create(
                body=f"Your research agent verification code is: {code}. Valid for 10 minutes.",
                from_=TWILIO_PHONE_NUMBER,
                to=phone_number
            )
            return True
        except Exception as e:
            print(f"Failed to send SMS: {e}")
            return False
    
    def is_demo_mode(self) -> bool:
        """Check if running in demo mode (Twilio not configured)."""
        return not self.enabled


# Global instance
sms_service = SMSService()
