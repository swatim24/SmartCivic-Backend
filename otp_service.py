
import secrets
import hashlib
from datetime import datetime, timedelta
from db import get_db_connection


def generate_otp():
    return str(secrets.randbelow(900000) + 100000)


def hash_otp(otp):
    return hashlib.sha256(otp.encode()).hexdigest()


def get_otp_expiry():
    return datetime.now() + timedelta(minutes=5)


def save_otp(identifier, otp, purpose="Registration"):
    connection = get_db_connection()
    cursor = connection.cursor()

    otp_hashed = hash_otp(otp)
    expiry = get_otp_expiry()

    try:
        cursor.execute(
            """
            INSERT INTO otp_verifications
            (identifier, otp_hash, purpose, expires_at, attempts)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (identifier, otp_hashed, purpose, expiry, 0)
        )
        connection.commit()

    finally:
        cursor.close()
        connection.close()


def verify_otp(identifier, entered_otp, purpose="Registration"):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute(
            """
            SELECT * FROM otp_verifications
            WHERE identifier = %s
            AND purpose = %s
            AND verified_at IS NULL
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (identifier, purpose)
        )

        record = cursor.fetchone()

        if not record:
            return False, "OTP not found."

        if record["expires_at"] < datetime.now():
            return False, "OTP has expired."

        if record["attempts"] >= 5:
            return False, "Too many attempts."

        if hash_otp(entered_otp) != record["otp_hash"]:
            cursor.execute(
                "UPDATE otp_verifications SET attempts = attempts + 1 WHERE otp_id = %s",
                (record["otp_id"],)
            )
            connection.commit()
            return False, "Incorrect OTP."

        cursor.execute(
            "UPDATE otp_verifications SET verified_at = NOW() WHERE otp_id = %s",
            (record["otp_id"],)
        )
        connection.commit()

        return True, "OTP verified successfully."

    finally:
        cursor.close()
        connection.close()
