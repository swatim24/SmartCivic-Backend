
import os
import requests
from dotenv import load_dotenv

load_dotenv()

MSG91_AUTHKEY = os.getenv("MSG91_AUTHKEY")
MSG91_WIDGET_ID = os.getenv("MSG91_WIDGET_ID")
MSG91_TOKEN_AUTH = os.getenv("MSG91_TOKEN_AUTH")

BASE_URL = "https://api.msg91.com/api/v5/widget"


def get_headers(use_authkey=False):
    headers = {
        "Content-Type": "application/json"
    }

    if use_authkey and MSG91_AUTHKEY:
        headers["authkey"] = MSG91_AUTHKEY

    return headers


def normalize_phone(phone_number):
    if not phone_number:
        return None

    phone = str(phone_number).strip()

    for character in [" ", "-", "(", ")", "+"]:
        phone = phone.replace(character, "")

    if len(phone) == 10 and phone.isdigit():
        phone = "91" + phone

    if (
        len(phone) != 12
        or not phone.startswith("91")
        or not phone.isdigit()
    ):
        return None

    return phone


def check_settings():
    if not MSG91_WIDGET_ID:
        return False, "MSG91 Widget ID is missing."

    if not MSG91_TOKEN_AUTH:
        return False, "MSG91 Token Auth is missing."

    return True, None


def send_sms_otp(phone_number):
    valid, error = check_settings()

    if not valid:
        return False, error

    phone = normalize_phone(phone_number)

    if not phone:
        return False, "Enter a valid 10-digit Indian mobile number."

    try:
        response = requests.post(
            f"{BASE_URL}/sendOtp",
            headers=get_headers(),
            json={
                "widgetId": MSG91_WIDGET_ID,
                "identifier": phone,
                "tokenAuth": MSG91_TOKEN_AUTH
            },
            timeout=30
        )

        result = response.json()
        print("MSG91 SEND OTP:", response.status_code, result)

        if result.get("type") == "success":
            request_id = result.get("message")

            if not request_id:
                return False, "MSG91 did not return a request ID."

            return True, request_id

        return False, result.get(
            "message",
            "OTP sending failed."
        )

    except requests.RequestException as e:
        print("MSG91 send OTP error:", e)
        return False, "Could not connect to MSG91."

    except ValueError:
        return False, "Invalid response from MSG91."


def resend_sms_otp(phone_number, request_id):
    valid, error = check_settings()

    if not valid:
        return False, error

    phone = normalize_phone(phone_number)

    if not phone:
        return False, "Invalid mobile number."

    if not request_id:
        return False, "Please request OTP again."

    try:
        response = requests.post(
            f"{BASE_URL}/retryOtp",
            headers=get_headers(),
            json={
                "widgetId": MSG91_WIDGET_ID,
                "reqId": request_id,
                "tokenAuth": MSG91_TOKEN_AUTH
            },
            timeout=30
        )

        result = response.json()
        print("MSG91 RESEND OTP:", response.status_code, result)

        if result.get("type") == "success":
            return True, result.get("message", request_id)

        return False, result.get(
            "message",
            "OTP resend failed."
        )

    except requests.RequestException as e:
        print("MSG91 resend OTP error:", e)
        return False, "Could not connect to MSG91."

    except ValueError:
        return False, "Invalid response from MSG91."


def verify_sms_otp(phone_number, request_id, otp):
    valid, error = check_settings()

    if not valid:
        return False, error

    phone = normalize_phone(phone_number)

    if not phone:
        return False, "Invalid mobile number."

    if not request_id or not otp:
        return False, "Request ID and OTP are required."

    try:
        response = requests.post(
            f"{BASE_URL}/verifyOtp",
            headers=get_headers(),
            json={
                "widgetId": MSG91_WIDGET_ID,
                "reqId": request_id,
                "otp": str(otp).strip(),
                "tokenAuth": MSG91_TOKEN_AUTH
            },
            timeout=30
        )

        result = response.json()
        print("MSG91 VERIFY OTP:", response.status_code, result)

        if result.get("type") != "success":
            return False, result.get(
                "message",
                "Incorrect OTP."
            )

        access_token = result.get("message")

        if not access_token:
            return False, "MSG91 verification token is missing."

        if not MSG91_AUTHKEY:
            return False, "MSG91 Authkey is required to verify the access token."

        verify_response = requests.post(
            f"{BASE_URL}/verifyAccessToken",
            headers=get_headers(use_authkey=True),
            json={
                "access-token": access_token
            },
            timeout=30
        )

        verified_result = verify_response.json()
        print(
            "MSG91 VERIFY ACCESS TOKEN:",
            verify_response.status_code,
            verified_result
        )

        if verified_result.get("type") == "success":
            verified_phone = str(
                verified_result.get("message", "")
            ).strip()

            if normalize_phone(verified_phone) == phone:
                return True, "Mobile number verified successfully."

            return False, "Verified mobile number does not match."

        return False, verified_result.get(
            "message",
            "Access token verification failed."
        )

    except requests.RequestException as e:
        print("MSG91 verification error:", e)
        return False, "Could not connect to MSG91."

    except ValueError:
        return False, "Invalid response from MSG91."
