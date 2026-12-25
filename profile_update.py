
import hashlib

from flask import Blueprint, request, jsonify, session

from db import get_db_connection
from msg91_service import (
    send_sms_otp,
    verify_sms_otp,
    normalize_phone
)

profile_update_bp = Blueprint("profile_update", __name__)


ACADEMIA_ROLES = [
    "Students",
    "Research Scholars",
    "Faculty Members",
    "Other Academic Staff"
]


# --------------------------------------------------
# GET LOGGED-IN USER PROFILE
# --------------------------------------------------

@profile_update_bp.route("/profile", methods=["GET"])
def get_profile():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                u.full_name,
                u.email,
                u.phone,
                u.role,
                p.country,
                p.house_address,
                p.locality,
                p.city,
                p.state,
                p.district,
                p.pin_code
            FROM users u
            LEFT JOIN user_profiles p
                ON u.user_id = p.user_id
            WHERE u.user_id = %s
            """,
            (user_id,)
        )

        profile = cursor.fetchone()

        if not profile:
            return jsonify({"message": "Profile not found."}), 404

        # --------------------------------------------------
        # LOAD ACADEMIA DETAILS
        # --------------------------------------------------

        role = str(profile.get("role") or "").strip()

        if role in ACADEMIA_ROLES:

            cursor.execute(
                """
                SELECT
                    academic_role,
                    institution_name,
                    college_name,
                    department,
                    area_of_interest,
                    student_id,
                    course,
                    study_year,
                    research_id,
                    programme,
                    research_topic,
                    supervisor_name,
                    completion_year,
                    qualification,
                    designation,
                    other_job_role,
                    skills,
                    expertise,
                    research_interest,
                    experience,
                    job_role
                FROM academic_profiles
                WHERE user_id = %s
                LIMIT 1
                """,
                (user_id,)
            )

            academic = cursor.fetchone() or {}

            profile.update({
                "college": (
                    academic.get("college_name")
                    or academic.get("institution_name")
                    or ""
                ),
                "department": academic.get("department") or "",
                "studentId": academic.get("student_id") or "",
                "course": academic.get("course") or "",
                "year": academic.get("study_year") or "",
                "researchId": academic.get("research_id") or "",
                "programme": academic.get("programme") or "",
                "researchTopic": academic.get("research_topic") or "",
                "supervisor": academic.get("supervisor_name") or "",
                "completionYear": academic.get("completion_year") or "",
                "qualification": academic.get("qualification") or "",
                "designation": academic.get("designation") or "",
                "otherJobRole": academic.get("other_job_role") or "",
                "skills": academic.get("skills") or "",
                "expertise": academic.get("expertise") or "",
                "interest": academic.get("area_of_interest") or "",
                "researchInterest": academic.get("research_interest") or "",
                "experience": academic.get("experience") or "",
                "jobRole": academic.get("job_role") or ""
            })

        return jsonify(profile), 200

    except Exception as e:
        print("Get profile error:", e)

        return jsonify({
            "message": "Unable to load profile details."
        }), 500

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# --------------------------------------------------
# SEND OTP TO NEW MOBILE NUMBER
# --------------------------------------------------

@profile_update_bp.route("/profile/mobile/send-otp", methods=["POST"])
def send_mobile_change_otp():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    data = request.get_json(silent=True) or {}

    try:
        phone = normalize_phone(
            str(data.get("phone") or "").strip()
        )
    except Exception:
        phone = None

    if not phone:
        return jsonify({
            "message": "Enter a valid 10-digit Indian mobile number."
        }), 400

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT phone
            FROM users
            WHERE user_id = %s
            """,
            (user_id,)
        )

        current_user = cursor.fetchone()

        if not current_user:
            return jsonify({
                "message": "User account not found."
            }), 404

        if current_user["phone"] == phone:
            return jsonify({
                "message": "This is already your registered mobile number."
            }), 400

        cursor.execute(
            """
            SELECT user_id
            FROM users
            WHERE phone = %s
              AND user_id != %s
            LIMIT 1
            """,
            (phone, user_id)
        )

        if cursor.fetchone():
            return jsonify({
                "message": "This mobile number is already registered to another account."
            }), 409

    except Exception as e:
        print("Mobile duplicate check error:", e)

        return jsonify({
            "message": "Unable to check this mobile number."
        }), 500

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    try:
        success, request_id = send_sms_otp(phone)

        if not success:
            return jsonify({
                "message": request_id or "Unable to send OTP."
            }), 400

        return jsonify({
            "message": "OTP sent successfully.",
            "request_id": request_id
        }), 200

    except Exception as e:
        print("Send mobile OTP error:", e)

        return jsonify({
            "message": "Unable to send OTP. Please try again."
        }), 500


# --------------------------------------------------
# VERIFY NEW MOBILE NUMBER OTP
# --------------------------------------------------

@profile_update_bp.route("/profile/mobile/verify-otp", methods=["POST"])
def verify_mobile_change_otp():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    data = request.get_json(silent=True) or {}

    try:
        phone = normalize_phone(
            str(data.get("phone") or "").strip()
        )
    except Exception:
        phone = None

    entered_otp = str(data.get("otp") or "").strip()
    request_id = str(data.get("request_id") or "").strip()

    if not phone or not entered_otp or not request_id:
        return jsonify({
            "message": "Mobile number, OTP and request ID are required."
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
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT user_id
            FROM users
            WHERE phone = %s
              AND user_id != %s
            LIMIT 1
            """,
            (phone, user_id)
        )

        if cursor.fetchone():
            return jsonify({
                "message": "This mobile number is already registered.",
                "verified": False
            }), 409

        request_hash = hashlib.sha256(
            ("MSG91:" + request_id).encode()
        ).hexdigest()

        cursor.execute(
            """
            INSERT INTO otp_verifications
            (
                identifier,
                otp_hash,
                purpose,
                expires_at,
                verified_at,
                attempts
            )
            VALUES
            (
                %s,
                %s,
                'MobileChange',
                DATE_ADD(NOW(), INTERVAL 30 MINUTE),
                NOW(),
                0
            )
            """,
            (phone, request_hash)
        )

        connection.commit()

        return jsonify({
            "message": "New mobile number verified successfully.",
            "verified": True
        }), 200

    except Exception as e:
        if connection:
            connection.rollback()

        print("Mobile OTP verification error:", e)

        return jsonify({
            "message": "Unable to verify the mobile number."
        }), 500

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# --------------------------------------------------
# UPDATE LOGGED-IN USER PROFILE
# --------------------------------------------------

@profile_update_bp.route("/profile", methods=["PUT"])
def update_profile():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    data = request.get_json(silent=True) or {}

    full_name = str(data.get("fullName") or "").strip()
    country = str(data.get("country") or "").strip()
    house_address = str(data.get("houseAddress") or "").strip()
    locality = str(data.get("locality") or "").strip()
    city = str(data.get("city") or "").strip()
    state = str(data.get("state") or "").strip()
    district = str(data.get("district") or "").strip()
    pin_code = str(data.get("pinCode") or "").strip()

    try:
        new_phone = normalize_phone(
            str(data.get("phone") or "").strip()
        )
    except Exception:
        new_phone = None

    if not all([
        full_name,
        country,
        house_address,
        locality,
        city,
        state,
        district,
        pin_code
    ]):
        return jsonify({
            "message": "Please complete all required personal and address details."
        }), 400

    if not pin_code.isdigit() or len(pin_code) != 6:
        return jsonify({
            "message": "Enter a valid 6-digit PIN code."
        }), 400

    if not new_phone:
        return jsonify({
            "message": "Enter a valid mobile number."
        }), 400

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT user_id, phone, role
            FROM users
            WHERE user_id = %s
            """,
            (user_id,)
        )

        user = cursor.fetchone()

        if not user:
            session.clear()

            return jsonify({
                "message": "User account not found."
            }), 404

        # --------------------------------------------------
        # MOBILE NUMBER UPDATE - EXISTING OTP VALIDATION
        # --------------------------------------------------

        if new_phone != user["phone"]:

            cursor.execute(
                """
                SELECT identifier
                FROM otp_verifications
                WHERE identifier = %s
                  AND purpose = 'MobileChange'
                  AND verified_at IS NOT NULL
                  AND verified_at >= NOW() - INTERVAL 30 MINUTE
                ORDER BY verified_at DESC
                LIMIT 1
                """,
                (new_phone,)
            )

            if not cursor.fetchone():
                return jsonify({
                    "message": "Please verify your new mobile number using OTP before saving."
                }), 400

            cursor.execute(
                """
                SELECT user_id
                FROM users
                WHERE phone = %s
                  AND user_id != %s
                LIMIT 1
                """,
                (new_phone, user_id)
            )

            if cursor.fetchone():
                return jsonify({
                    "message": "This mobile number is already registered."
                }), 409

            cursor.execute(
                """
                UPDATE users
                SET phone = %s
                WHERE user_id = %s
                """,
                (new_phone, user_id)
            )

            cursor.execute(
                """
                DELETE FROM otp_verifications
                WHERE identifier = %s
                  AND purpose = 'MobileChange'
                """,
                (new_phone,)
            )

        # --------------------------------------------------
        # UPDATE PERSONAL DETAILS
        # --------------------------------------------------

        cursor.execute(
            """
            UPDATE users
            SET full_name = %s
            WHERE user_id = %s
            """,
            (full_name, user_id)
        )

        # --------------------------------------------------
        # UPDATE ADDRESS DETAILS
        # --------------------------------------------------

        cursor.execute(
            """
            SELECT user_id
            FROM user_profiles
            WHERE user_id = %s
            """,
            (user_id,)
        )

        existing_profile = cursor.fetchone()

        if existing_profile:

            cursor.execute(
                """
                UPDATE user_profiles
                SET
                    country = %s,
                    house_address = %s,
                    locality = %s,
                    city = %s,
                    state = %s,
                    district = %s,
                    pin_code = %s
                WHERE user_id = %s
                """,
                (
                    country,
                    house_address,
                    locality,
                    city,
                    state,
                    district,
                    pin_code,
                    user_id
                )
            )

        else:

            cursor.execute(
                """
                INSERT INTO user_profiles
                (
                    user_id,
                    country,
                    house_address,
                    locality,
                    city,
                    state,
                    district,
                    pin_code
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    country,
                    house_address,
                    locality,
                    city,
                    state,
                    district,
                    pin_code
                )
            )

        # --------------------------------------------------
        # UPDATE ACADEMIA DETAILS
        # --------------------------------------------------

        role = str(user.get("role") or "").strip()

        if role in ACADEMIA_ROLES:

            academic_values = (
                data.get("college") or None,
                data.get("college") or None,
                data.get("department") or None,
                data.get("interest") or None,
                data.get("studentId") or None,
                data.get("course") or None,
                data.get("year") or None,
                data.get("researchId") or None,
                data.get("programme") or None,
                data.get("researchTopic") or None,
                data.get("supervisor") or None,
                data.get("completionYear") or None,
                data.get("qualification") or None,
                data.get("designation") or None,
                data.get("otherJobRole") or None,
                data.get("skills") or None,
                data.get("expertise") or None,
                data.get("researchInterest") or None,
                data.get("experience") or None,
                data.get("jobRole") or None
            )

            cursor.execute(
                """
                SELECT user_id
                FROM academic_profiles
                WHERE user_id = %s
                LIMIT 1
                """,
                (user_id,)
            )

            existing_academic = cursor.fetchone()

            if existing_academic:

                cursor.execute(
                    """
                    UPDATE academic_profiles
                    SET
                        institution_name = %s,
                        college_name = %s,
                        department = %s,
                        area_of_interest = %s,
                        student_id = %s,
                        course = %s,
                        study_year = %s,
                        research_id = %s,
                        programme = %s,
                        research_topic = %s,
                        supervisor_name = %s,
                        completion_year = %s,
                        qualification = %s,
                        designation = %s,
                        other_job_role = %s,
                        skills = %s,
                        expertise = %s,
                        research_interest = %s,
                        experience = %s,
                        job_role = %s
                    WHERE user_id = %s
                    """,
                    academic_values + (user_id,)
                )

            else:

                cursor.execute(
                    """
                    INSERT INTO academic_profiles
                    (
                        user_id,
                        academic_role,
                        institution_name,
                        college_name,
                        department,
                        area_of_interest,
                        student_id,
                        course,
                        study_year,
                        research_id,
                        programme,
                        research_topic,
                        supervisor_name,
                        completion_year,
                        qualification,
                        designation,
                        other_job_role,
                        skills,
                        expertise,
                        research_interest,
                        experience,
                        job_role
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s
                    )
                    """,
                    (
                        user_id,
                        role
                    ) + academic_values
                )

        connection.commit()

        return jsonify({
            "message": "Profile updated successfully."
        }), 200

    except Exception as e:
        if connection:
            connection.rollback()

        print("Update profile error:", e)

        return jsonify({
            "message": "Unable to update profile. Please try again."
        }), 500

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()
