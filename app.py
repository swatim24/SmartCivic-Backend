import os
import hashlib
import time
from datetime import timedelta

from flask import Flask, request, jsonify, session
from flask_cors import CORS
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash

from email_service import configure_mail
from password_reset import password_reset_bp
from profile_update import profile_update_bp
from reports import report_bp
from collaboration import collaboration_bp
from citizen_inputs import citizen_inputs_bp
from reports import report_bp

from msg91_service import (
    send_sms_otp,
    resend_sms_otp,
    verify_sms_otp,
    normalize_phone
)

from db import get_db_connection


# --------------------------------------------------
# FLASK CONFIGURATION
# --------------------------------------------------

load_dotenv()

app = Flask(__name__)

app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY")

if not app.config["SECRET_KEY"]:
    raise RuntimeError("FLASK_SECRET_KEY is missing from .env")

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "None"
app.config["SESSION_COOKIE_SECURE"] = True
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=3650)
app.config["SESSION_REFRESH_EACH_REQUEST"] = True

CORS(
    app,
    origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "https://smartcivic-frontend-production.up.railway.app"
    ],
    supports_credentials=True
)

configure_mail(app)

# REGISTER BLUEPRINTS
app.register_blueprint(password_reset_bp)
app.register_blueprint(profile_update_bp)
app.register_blueprint(report_bp)
app.register_blueprint(collaboration_bp)
app.register_blueprint(citizen_inputs_bp)


# --------------------------------------------------
# OTP CONFIGURATION
# --------------------------------------------------

OTP_VALIDITY_SECONDS = 120
REGISTRATION_VERIFICATION_MINUTES = 30


# --------------------------------------------------
# CREATE USER SESSION
# --------------------------------------------------

def create_user_session(user_id):

    session.clear()
    session.permanent = True
    session["user_id"] = user_id


# --------------------------------------------------
# HOME ROUTE
# --------------------------------------------------

@app.route("/")
def home():

    return "Smart Civic Problem-Solving Platform Backend is Running!"


# --------------------------------------------------
# CHECK LOGIN SESSION
# --------------------------------------------------

@app.route("/auth/status", methods=["GET"])
def auth_status():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "authenticated": False,
            "message": "Please log in."
        }), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT user_id, full_name, role, email, phone
            FROM users
            WHERE user_id = %s
            """,
            (user_id,)
        )

        user = cursor.fetchone()

        if not user:

            session.clear()

            return jsonify({
                "authenticated": False,
                "message": "User account not found."
            }), 401

        return jsonify({
            "authenticated": True,
            "user_id": user["user_id"],
            "full_name": user["full_name"],
            "role": user["role"],
            "email": user["email"],
            "phone": user["phone"]
        }), 200

    except Exception as e:

        print("Session check error:", e)

        return jsonify({
            "message": "Unable to verify login session."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# --------------------------------------------------
# LOGOUT
# --------------------------------------------------

@app.route("/logout", methods=["POST"])
def logout_user():

    session.clear()

    return jsonify({
        "message": "You have successfully logged out."
    }), 200


# --------------------------------------------------
# CHECK WHETHER MOBILE NUMBER IS REGISTERED
# --------------------------------------------------

def mobile_number_exists(cursor, phone):

    cursor.execute(
        """
        SELECT user_id, phone
        FROM users
        """
    )

    users = cursor.fetchall()

    for user in users:

        existing_phone = normalize_phone(
            str(user["phone"] or "")
        )

        if existing_phone == phone:
            return True

    return False


# --------------------------------------------------
# SEND REGISTRATION OTP
# MOBILE NUMBER ONLY
# --------------------------------------------------

@app.route("/send-otp", methods=["POST"])
def send_otp():

    data = request.get_json(silent=True) or {}

    identifier = str(
        data.get("identifier")
        or data.get("phone")
        or ""
    ).strip()

    phone = normalize_phone(identifier)

    if not phone:

        return jsonify({
            "message": "Enter a valid 10-digit Indian mobile number."
        }), 400

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        if mobile_number_exists(cursor, phone):

            return jsonify({
                "message": "This number is already registered. Please log in.",
                "already_registered": True
            }), 409

    except Exception as e:

        print("Duplicate mobile check error:", e)

        return jsonify({
            "message": "Unable to check your mobile number."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()

    # SEND OTP THROUGH MSG91

    success, result = send_sms_otp(phone)

    if not success:

        return jsonify({
            "message": result
        }), 400

    # SAVE PENDING OTP DETAILS IN SESSION

    session["registration_otp"] = {
        "phone": phone,
        "request_id": result,
        "expires_at": time.time() + OTP_VALIDITY_SECONDS
    }

    session.modified = True

    return jsonify({
        "message": "OTP sent successfully to your mobile.",
        "identifier_type": "phone",
        "request_id": result,
        "expires_in": OTP_VALIDITY_SECONDS
    }), 200


# --------------------------------------------------
# RESEND REGISTRATION OTP
# CREATE A NEW OTP REQUEST
# --------------------------------------------------

@app.route("/resend-otp", methods=["POST"])
def resend_otp():

    data = request.get_json(silent=True) or {}

    phone = normalize_phone(
        str(data.get("identifier") or data.get("phone") or "")
    )

    otp_data = session.get("registration_otp")

    if not otp_data:

        return jsonify({
            "message": "Please request OTP first."
        }), 400

    if not phone or phone != otp_data.get("phone"):

        return jsonify({
            "message": "Mobile number does not match the OTP request."
        }), 400

    old_request_id = otp_data.get("request_id")

    # REQUEST A FRESH OTP
    success, new_request_id = resend_sms_otp(
        phone,
        old_request_id
    )

    if not success:

        return jsonify({
            "message": new_request_id
        }), 400

    # REPLACE OLD REQUEST ID WITH NEW REQUEST ID
    session["registration_otp"] = {
        "phone": phone,
        "request_id": new_request_id,
        "expires_at": time.time() + OTP_VALIDITY_SECONDS
    }

    session.modified = True

    return jsonify({
        "message": "A new OTP has been sent successfully.",
        "identifier_type": "phone",
        "request_id": new_request_id,
        "expires_in": OTP_VALIDITY_SECONDS
    }), 200


# --------------------------------------------------
# VERIFY REGISTRATION MOBILE OTP
# --------------------------------------------------

@app.route("/verify-otp", methods=["POST"])
def verify_mobile_otp():

    data = request.get_json(silent=True) or {}

    phone = normalize_phone(
        str(data.get("identifier") or data.get("phone") or "")
    )

    entered_otp = str(data.get("otp") or "").strip()

    request_id = str(data.get("request_id") or "").strip()

    if not phone or not entered_otp or not request_id:

        return jsonify({
            "message": "Mobile number, OTP and request ID are required."
        }), 400

    otp_data = session.get("registration_otp")

    if not otp_data:

        return jsonify({
            "message": "Please request OTP again."
        }), 400

    if (
        phone != otp_data.get("phone")
        or request_id != otp_data.get("request_id")
    ):

        return jsonify({
            "message": "OTP request does not match. Please request OTP again."
        }), 400

    # CHECK TWO-MINUTE EXPIRY

    if time.time() > otp_data.get("expires_at", 0):

        session.pop("registration_otp", None)

        return jsonify({
            "message": "OTP has expired. Please resend OTP."
        }), 400

    # VERIFY WITH MSG91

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

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        # REMOVE OLD REGISTRATION VERIFICATION RECORDS

        cursor.execute(
            """
            DELETE FROM otp_verifications
            WHERE identifier = %s
              AND purpose = 'Registration'
            """,
            (phone,)
        )

        request_hash = hashlib.sha256(
            ("MSG91:" + request_id).encode()
        ).hexdigest()

        # STORE SUCCESSFUL VERIFICATION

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
            VALUES (
                %s,
                %s,
                'Registration',
                DATE_ADD(NOW(), INTERVAL 30 MINUTE),
                NOW(),
                0
            )
            """,
            (phone, request_hash)
        )

        connection.commit()

        session.pop("registration_otp", None)
        session["registration_verified_phone"] = phone
        session.modified = True

        return jsonify({
            "message": "Mobile number verified successfully.",
            "verified": True,
            "identifier_type": "phone"
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Mobile OTP verification error:", e)

        return jsonify({
            "message": "Unable to complete mobile verification."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# --------------------------------------------------
# LOGIN USING MOBILE NUMBER ONLY
# --------------------------------------------------

@app.route("/login", methods=["POST"])
def login_user():

    data = request.get_json(silent=True) or {}

    identifier = str(
        data.get("identifier")
        or data.get("phone")
        or ""
    ).strip()

    password = data.get("password", "")

    phone = normalize_phone(identifier)

    if not phone or not password:

        return jsonify({
            "message": "Mobile number and password are required."
        }), 400

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT user_id, phone, password, full_name, role
            FROM users
            """
        )

        users = cursor.fetchall()

        user = None

        for item in users:

            existing_phone = normalize_phone(
                str(item["phone"] or "")
            )

            if existing_phone == phone:
                user = item
                break

        if not user or not check_password_hash(
            user["password"],
            password
        ):

            return jsonify({
                "message": "Incorrect password. Please try again."
            }), 401

        create_user_session(user["user_id"])

        return jsonify({
            "message": "Login successful!",
            "user_id": user["user_id"],
            "full_name": user["full_name"],
            "role": user["role"]
        }), 200

    except Exception as e:

        print("Login error:", e)

        return jsonify({
            "message": "Unable to login. Please try again."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# --------------------------------------------------
# REGISTER USER
# MOBILE OTP VERIFICATION ONLY
# EMAIL IS ENTERED MANUALLY
# --------------------------------------------------

@app.route("/register", methods=["POST"])
def register_user():

    data = request.get_json(silent=True)

    if not data:

        return jsonify({
            "message": "Registration details are required."
        }), 400

    email = str(data.get("email") or "").strip().lower()
    raw_phone = str(data.get("phone") or "").strip()

    password = data.get("password", "")
    full_name = str(data.get("fullName") or "").strip()
    role = str(data.get("role") or "").strip()

    registration_contact = str(
        data.get("registrationContact") or ""
    ).strip()

    registration_identifier_type = str(
        data.get("registrationIdentifierType") or ""
    ).strip().lower()

    # BASIC VALIDATION

    if not email or not raw_phone:

        return jsonify({
            "message": "Email address and mobile number are required."
        }), 400

    if "@" not in email or "." not in email.rsplit("@", 1)[-1]:

        return jsonify({
            "message": "Enter a valid email address."
        }), 400

    phone = normalize_phone(raw_phone)

    if not phone:

        return jsonify({
            "message": "Enter a valid 10-digit Indian mobile number."
        }), 400

    if not password or not full_name or not role:

        return jsonify({
            "message": "Password, full name and role are required."
        }), 400

    if len(password) < 8:

        return jsonify({
            "message": "Password must contain at least 8 characters."
        }), 400

    allowed_roles = [
        "Citizen",
        "Students",
        "Research Scholars",
        "Faculty Members",
        "Other Academic Staff",
        "Industry",
        "Government"
    ]

    if role not in allowed_roles:

        return jsonify({
            "message": "Invalid role selected."
        }), 400

    # MOBILE VERIFICATION ONLY

    if registration_identifier_type != "phone":

        return jsonify({
            "message": "Registration must be verified using a mobile OTP."
        }), 400

    verified_registration_phone = normalize_phone(
        registration_contact
    )

    if (
        not verified_registration_phone
        or verified_registration_phone != phone
    ):

        return jsonify({
            "message": "The mobile number must match the verified registration number."
        }), 400

    # ADDRESS VALIDATION

    required_address_fields = [
        "houseAddress",
        "locality",
        "city",
        "state",
        "district",
        "pinCode"
    ]

    for field in required_address_fields:

        if not str(data.get(field) or "").strip():

            return jsonify({
                "message": "Please complete all required address details."
            }), 400

    house_address = str(data.get("houseAddress")).strip()
    locality = str(data.get("locality")).strip()
    city = str(data.get("city")).strip()
    state = str(data.get("state")).strip()
    district = str(data.get("district")).strip()
    pin_code = str(data.get("pinCode")).strip()

    if not pin_code.isdigit() or len(pin_code) != 6:

        return jsonify({
            "message": "Enter a valid 6-digit PIN code."
        }), 400

    # INDUSTRY VALIDATION

    if role == "Industry":

        if not str(data.get("company") or "").strip():

            return jsonify({
                "message": "Company name is required."
            }), 400

        if not str(data.get("skills") or "").strip():

            return jsonify({
                "message": "Technical skills are required."
            }), 400

    # GOVERNMENT VALIDATION

    if role == "Government":

        if not str(data.get("govDepartment") or "").strip():

            return jsonify({
                "message": "Government department is required."
            }), 400

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        # CHECK VERIFIED MOBILE OTP

        cursor.execute(
            """
            SELECT otp_id
            FROM otp_verifications
            WHERE identifier = %s
              AND purpose = 'Registration'
              AND verified_at IS NOT NULL
              AND expires_at > NOW()
            ORDER BY verified_at DESC
            LIMIT 1
            """,
            (phone,)
        )

        verified_record = cursor.fetchone()

        if not verified_record:

            return jsonify({
                "message": (
                    "Mobile OTP verification has expired or is missing. "
                    "Please verify your mobile number again."
                )
            }), 400

        otp_id = verified_record["otp_id"]

        # CHECK DUPLICATE EMAIL

        cursor.execute(
            """
            SELECT user_id
            FROM users
            WHERE LOWER(TRIM(email)) = %s
            LIMIT 1
            """,
            (email,)
        )

        if cursor.fetchone():

            return jsonify({
                "message": "This email address is already registered. Please use another email."
            }), 409

        # CHECK DUPLICATE MOBILE

        if mobile_number_exists(cursor, phone):

            return jsonify({
                "message": "This number is already registered. Please log in.",
                "already_registered": True
            }), 409

        # HASH PASSWORD

        password_hash = generate_password_hash(password)

        # CREATE USER ACCOUNT

        cursor.execute(
            """
            INSERT INTO users
            (email, phone, password, full_name, role)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                email,
                phone,
                password_hash,
                full_name,
                role
            )
        )

        user_id = cursor.lastrowid

        # SAVE GENERAL PROFILE AND ADDRESS

        cursor.execute(
            """
            INSERT INTO user_profiles
            (
                user_id,
                country,
                state,
                district,
                locality,
                house_address,
                city,
                pin_code
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                user_id,
                "India",
                state,
                district,
                locality,
                house_address,
                city,
                pin_code
            )
        )

        # SAVE ACADEMIA PROFILE

        academia_roles = [
            "Students",
            "Research Scholars",
            "Faculty Members",
            "Other Academic Staff"
        ]

        if role in academia_roles:

            cursor.execute(
                """
                INSERT INTO academic_profiles (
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
                    role,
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
            )

        # SAVE INDUSTRY PROFILE

        elif role == "Industry":

            cursor.execute(
                """
                INSERT INTO industry_profiles (
                    user_id,
                    company_name,
                    company_email,
                    employee_id,
                    industry_type,
                    designation,
                    department,
                    expertise,
                    technical_skills,
                    experience
                )
                VALUES (%s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    data.get("company"),
                    data.get("companyEmail") or None,
                    data.get("employeeId") or None,
                    data.get("industryType") or None,
                    data.get("designation") or None,
                    data.get("department") or None,
                    data.get("expertise") or None,
                    data.get("skills"),
                    data.get("experience") or None
                )
            )

        # SAVE GOVERNMENT PROFILE

        elif role == "Government":

            expertise_parts = []

            if data.get("expertise"):

                expertise_parts.append(
                    "Expertise: " + str(data.get("expertise")).strip()
                )

            if data.get("skills"):

                expertise_parts.append(
                    "Skills: " + str(data.get("skills")).strip()
                )

            expertise_skills = "\n".join(expertise_parts) or None

            cursor.execute(
                """
                INSERT INTO government_profiles (
                    user_id,
                    government_department,
                    office_name,
                    official_email,
                    employee_id,
                    designation,
                    division,
                    area_of_responsibility,
                    expertise_skills,
                    experience
                )
                VALUES (%s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    data.get("govDepartment"),
                    data.get("office") or None,
                    data.get("officialEmail") or None,
                    data.get("employeeId") or None,
                    data.get("designation") or None,
                    data.get("division") or None,
                    data.get("responsibility") or None,
                    expertise_skills,
                    data.get("experience") or None
                )
            )

        # CONSUME VERIFIED OTP

        cursor.execute(
            """
            DELETE FROM otp_verifications
            WHERE otp_id = %s
            """,
            (otp_id,)
        )

        # COMMIT ALL DATABASE CHANGES

        connection.commit()

        create_user_session(user_id)

        return jsonify({
            "message": "Registration completed successfully!",
            "user_id": user_id,
            "full_name": full_name,
            "role": role
        }), 201

    except Exception as e:

        if connection:
            connection.rollback()

        print("Registration error:", e)

        return jsonify({
            "message": "Registration failed. Please try again."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# --------------------------------------------------
# RUN FLASK SERVER
# --------------------------------------------------

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(
        host="0.0.0.0",
        port=port,
        debug=False
    )