
import hashlib
import time

from flask import Blueprint, request, jsonify, session
from werkzeug.security import generate_password_hash

from db import get_db_connection
from msg91_service import (
    send_sms_otp,
    resend_sms_otp,
    verify_sms_otp,
    normalize_phone
)


password_reset_bp = Blueprint("password_reset", __name__)

OTP_VALIDITY_SECONDS = 120
PASSWORD_RESET_VALIDITY_MINUTES = 30


# --------------------------------------------------
# HELPER: CHECK USER ACCOUNT
# --------------------------------------------------

def account_exists(phone):

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        cursor.execute(
            "SELECT user_id FROM users WHERE phone = %s",
            (phone,)
        )

        return cursor.fetchone() is not None

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# --------------------------------------------------
# SEND PASSWORD RESET OTP
# --------------------------------------------------

@password_reset_bp.route("/forgot-password/send-otp", methods=["POST"])
def send_password_reset_otp():

    data = request.get_json(silent=True) or {}

    phone_input = str(data.get("identifier") or "").strip()

    phone = normalize_phone(phone_input)

    if not phone:

        return jsonify({
            "message": "Enter a valid 10-digit Indian mobile number."
        }), 400

    try:

        if not account_exists(phone):

            return jsonify({
                "message": "If an account exists for this number, an OTP has been sent."
            }), 200

        success, result = send_sms_otp(phone)

        if not success:

            return jsonify({
                "message": result or "Unable to send OTP. Please try again."
            }), 400

        # CLEAR PREVIOUS OTP AND VERIFICATION

        session.pop("forgot_password_otp", None)
        session.pop("forgot_password_verified", None)

        # SAVE NEW OTP REQUEST

        session["forgot_password_otp"] = {
            "phone": phone,
            "request_id": result,
            "expires_at": time.time() + OTP_VALIDITY_SECONDS
        }

        session.modified = True

        return jsonify({
            "message": "OTP sent successfully to your mobile number.",
            "request_id": result,
            "identifier_type": "phone",
            "expires_in": OTP_VALIDITY_SECONDS
        }), 200

    except Exception as e:

        print("Password reset OTP sending error:", e)

        return jsonify({
            "message": "Unable to send OTP. Please try again."
        }), 500


# --------------------------------------------------
# RESEND PASSWORD RESET OTP
# CREATE A FRESH OTP REQUEST
# --------------------------------------------------

@password_reset_bp.route("/forgot-password/resend-otp", methods=["POST"])
def resend_password_reset_otp():

    data = request.get_json(silent=True) or {}

    phone_input = str(data.get("identifier") or "").strip()

    phone = normalize_phone(phone_input)

    if not phone:

        return jsonify({
            "message": "Enter a valid 10-digit Indian mobile number."
        }), 400

    otp_data = session.get("forgot_password_otp")

    if not otp_data or otp_data.get("phone") != phone:

        return jsonify({
            "message": "Please request an OTP first."
        }), 400

    old_request_id = otp_data.get("request_id")

    if not old_request_id:

        return jsonify({
            "message": "OTP request expired. Please request a new OTP."
        }), 400

    try:

        # REQUEST A COMPLETELY NEW OTP
        success, new_request_id = resend_sms_otp(
            phone,
            old_request_id
        )

        if not success:

            return jsonify({
                "message": new_request_id or "Unable to resend OTP. Please try again."
            }), 400

        # REPLACE OLD REQUEST WITH NEW REQUEST ID

        session["forgot_password_otp"] = {
            "phone": phone,
            "request_id": new_request_id,
            "expires_at": time.time() + OTP_VALIDITY_SECONDS
        }

        # REMOVE ANY PREVIOUS VERIFICATION

        session.pop("forgot_password_verified", None)

        session.modified = True

        return jsonify({
            "message": "A new OTP has been sent successfully.",
            "request_id": new_request_id,
            "identifier_type": "phone",
            "expires_in": OTP_VALIDITY_SECONDS
        }), 200

    except Exception as e:

        print("Password reset OTP resend error:", e)

        return jsonify({
            "message": "Unable to resend OTP. Please try again."
        }), 500


# --------------------------------------------------
# VERIFY PASSWORD RESET OTP
# --------------------------------------------------

@password_reset_bp.route("/forgot-password/verify-otp", methods=["POST"])
def verify_password_reset_otp():

    data = request.get_json(silent=True) or {}

    phone_input = str(data.get("identifier") or "").strip()
    entered_otp = str(data.get("otp") or "").strip()
    request_id = str(data.get("request_id") or "").strip()

    phone = normalize_phone(phone_input)

    if not phone or not entered_otp or not request_id:

        return jsonify({
            "message": "Mobile number, OTP and request ID are required.",
            "verified": False
        }), 400

    otp_data = session.get("forgot_password_otp")

    if not otp_data:

        return jsonify({
            "message": "Please request a new OTP.",
            "verified": False
        }), 400

    # ONLY THE LATEST REQUEST ID IS ACCEPTED

    if (
        otp_data.get("phone") != phone
        or otp_data.get("request_id") != request_id
    ):

        return jsonify({
            "message": "Invalid OTP request. Please use the latest OTP.",
            "verified": False
        }), 400

    # CHECK TWO-MINUTE EXPIRY

    if time.time() > otp_data.get("expires_at", 0):

        session.pop("forgot_password_otp", None)
        session.modified = True

        return jsonify({
            "message": "OTP expired. Please request a new OTP.",
            "verified": False
        }), 400

    connection = None
    cursor = None

    try:

        success, message = verify_sms_otp(
            phone,
            request_id,
            entered_otp
        )

        if not success:

            return jsonify({
                "message": message,
                "verified": False
            }), 400

        connection = get_db_connection()
        cursor = connection.cursor()

        request_hash = hashlib.sha256(
            ("MSG91:" + request_id).encode()
        ).hexdigest()

        # REMOVE OLDER PASSWORD RESET VERIFICATIONS

        cursor.execute(
            """
            DELETE FROM otp_verifications
            WHERE identifier = %s
              AND purpose = 'Password Reset'
            """,
            (phone,)
        )

        # SAVE CURRENT VERIFICATION

        cursor.execute(
            """
            INSERT INTO otp_verifications
                (identifier, otp_hash, purpose, expires_at, verified_at, attempts)
            VALUES
                (
                    %s,
                    %s,
                    'Password Reset',
                    DATE_ADD(NOW(), INTERVAL 30 MINUTE),
                    NOW(),
                    0
                )
            """,
            (phone, request_hash)
        )

        connection.commit()

        session["forgot_password_verified"] = {
            "phone": phone,
            "request_id": request_id
        }

        session.pop("forgot_password_otp", None)

        session.modified = True

        return jsonify({
            "message": "Mobile number verified successfully.",
            "verified": True,
            "identifier_type": "phone"
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Password reset OTP verification error:", e)

        return jsonify({
            "message": "Unable to verify OTP. Please try again.",
            "verified": False
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# --------------------------------------------------
# RESET PASSWORD AFTER OTP VERIFICATION
# --------------------------------------------------

@password_reset_bp.route("/forgot-password/reset", methods=["POST"])
def reset_password():

    data = request.get_json(silent=True) or {}

    phone_input = str(data.get("identifier") or "").strip()

    new_password = str(
        data.get("new_password") or data.get("password") or ""
    )

    confirm_password = str(data.get("confirm_password") or "")

    phone = normalize_phone(phone_input)

    if not phone:

        return jsonify({
            "message": "Enter a valid 10-digit Indian mobile number."
        }), 400

    if not new_password or not confirm_password:

        return jsonify({
            "message": "New password and confirm password are required."
        }), 400

    if len(new_password) < 8:

        return jsonify({
            "message": "Password must contain at least 8 characters."
        }), 400

    if new_password != confirm_password:

        return jsonify({
            "message": "Passwords do not match."
        }), 400

    # REQUIRE SUCCESSFUL OTP VERIFICATION

    verified_data = session.get("forgot_password_verified")

    if (
        not verified_data
        or verified_data.get("phone") != phone
        or not verified_data.get("request_id")
    ):

        return jsonify({
            "message": "Please verify your password reset OTP again."
        }), 400

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        request_hash = hashlib.sha256(
            ("MSG91:" + verified_data["request_id"]).encode()
        ).hexdigest()

        # VERIFY THE EXACT REQUEST THAT WAS VERIFIED

        cursor.execute(
            """
            SELECT otp_id
            FROM otp_verifications
            WHERE identifier = %s
              AND otp_hash = %s
              AND purpose = 'Password Reset'
              AND verified_at IS NOT NULL
              AND expires_at > NOW()
            ORDER BY verified_at DESC
            LIMIT 1
            """,
            (phone, request_hash)
        )

        verified_record = cursor.fetchone()

        if not verified_record:

            session.pop("forgot_password_verified", None)
            session.modified = True

            return jsonify({
                "message": "Password reset verification expired. Please verify OTP again."
            }), 400

        cursor.execute(
            """
            SELECT user_id
            FROM users
            WHERE phone = %s
            """,
            (phone,)
        )

        user = cursor.fetchone()

        if not user:

            return jsonify({
                "message": "Unable to find the account."
            }), 404

        password_hash = generate_password_hash(new_password)

        cursor.execute(
            """
            UPDATE users
            SET password = %s
            WHERE user_id = %s
            """,
            (password_hash, user["user_id"])
        )

        # DELETE VERIFICATION TO PREVENT OTP REUSE

        cursor.execute(
            """
            DELETE FROM otp_verifications
            WHERE identifier = %s
              AND purpose = 'Password Reset'
            """,
            (phone,)
        )

        connection.commit()

        session.pop("forgot_password_verified", None)
        session.pop("forgot_password_otp", None)

        session.modified = True

        return jsonify({
            "message": "Password reset successfully. You can now log in with your new password."
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Password reset error:", e)

        return jsonify({
            "message": "Unable to reset password. Please try again."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()
