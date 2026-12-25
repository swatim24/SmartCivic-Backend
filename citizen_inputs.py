
from flask import Blueprint, request, jsonify, session
from db import get_db_connection

citizen_inputs_bp = Blueprint("citizen_inputs", __name__)


# =========================================
# GET LOGGED-IN USER
# =========================================

def get_logged_in_user(cursor):

    user_id = session.get("user_id")

    if not user_id:
        return None

    cursor.execute(
        """
        SELECT user_id, full_name, role
        FROM users
        WHERE user_id = %s
        """,
        (user_id,)
    )

    return cursor.fetchone()


# =========================================
# CREATE HIDDEN MESSAGES TABLE
# =========================================

def create_hidden_table(cursor):

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS citizen_input_hidden (
            hidden_id INT AUTO_INCREMENT PRIMARY KEY,
            input_id INT NOT NULL,
            user_id INT NOT NULL,
            hidden_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY unique_hidden_input_user (input_id, user_id)
        )
    """)


# =========================================
# GET ALL CITIZEN QUESTIONS AND SUGGESTIONS
# =========================================

@citizen_inputs_bp.route("/citizen-inputs", methods=["GET"])
def get_citizen_inputs():

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        user = get_logged_in_user(cursor)

        if not user:
            return jsonify({
                "success": False,
                "message": "Please log in."
            }), 401

        create_hidden_table(cursor)

        cursor.execute(
            """
            SELECT
                ci.input_id,
                ci.user_id,
                ci.issue_id,
                ci.input_type,
                ci.message,
                ci.created_at,
                u.full_name,
                u.role
            FROM citizen_inputs ci
            INNER JOIN users u
                ON ci.user_id = u.user_id
            WHERE NOT EXISTS (
                SELECT 1
                FROM citizen_input_hidden h
                WHERE h.input_id = ci.input_id
                  AND h.user_id = %s
            )
            ORDER BY ci.created_at DESC
            """,
            (user["user_id"],)
        )

        records = cursor.fetchall()

        for record in records:
            if record["created_at"]:
                record["created_at"] = record["created_at"].isoformat()

        return jsonify({
            "success": True,
            "inputs": records
        }), 200

    except Exception as e:

        print("Get citizen inputs error:", e)

        return jsonify({
            "success": False,
            "message": "Unable to load questions and suggestions."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =========================================
# SUBMIT CITIZEN QUESTION OR SUGGESTION
# =========================================

@citizen_inputs_bp.route("/citizen-inputs", methods=["POST"])
def submit_citizen_input():

    data = request.get_json(silent=True) or {}

    input_type = str(data.get("input_type") or "").strip()
    message = str(data.get("message") or "").strip()
    issue_id = data.get("issue_id")

    allowed_types = [
        "Suggestion / Question",
        "Question",
        "Suggestion"
    ]

    if input_type not in allowed_types:
        return jsonify({
            "success": False,
            "message": "Invalid input type."
        }), 400

    if not message:
        return jsonify({
            "success": False,
            "message": "Please enter your message."
        }), 400

    if issue_id in ("", None):
        issue_id = None
    else:
        try:
            issue_id = int(issue_id)

            if issue_id <= 0:
                raise ValueError

        except (ValueError, TypeError):
            return jsonify({
                "success": False,
                "message": "Invalid complaint ID."
            }), 400

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        user = get_logged_in_user(cursor)

        if not user:
            return jsonify({
                "success": False,
                "message": "Please log in."
            }), 401

        if user["role"] != "Citizen":
            return jsonify({
                "success": False,
                "message": "Only citizens can submit questions or suggestions."
            }), 403

        if issue_id is not None:

            cursor.execute(
                """
                SELECT issue_id
                FROM civic_issues
                WHERE issue_id = %s
                """,
                (issue_id,)
            )

            if not cursor.fetchone():
                return jsonify({
                    "success": False,
                    "message": "Selected complaint does not exist."
                }), 404

        cursor.execute(
            """
            INSERT INTO citizen_inputs
            (user_id, issue_id, input_type, message)
            VALUES (%s, %s, %s, %s)
            """,
            (
                user["user_id"],
                issue_id,
                input_type,
                message
            )
        )

        input_id = cursor.lastrowid
        connection.commit()

        return jsonify({
            "success": True,
            "message": "Question or suggestion submitted successfully.",
            "input_id": input_id
        }), 201

    except Exception as e:

        if connection:
            connection.rollback()

        print("Submit citizen input error:", e)

        return jsonify({
            "success": False,
            "message": "Unable to submit your message."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =========================================
# EDIT CITIZEN QUESTION OR SUGGESTION
# =========================================

@citizen_inputs_bp.route(
    "/citizen-inputs/<int:input_id>",
    methods=["PUT"]
)
def update_citizen_input(input_id):

    data = request.get_json(silent=True) or {}
    message = str(data.get("message") or "").strip()

    if not message:
        return jsonify({
            "success": False,
            "message": "Message cannot be empty."
        }), 400

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        user = get_logged_in_user(cursor)

        if not user:
            return jsonify({
                "success": False,
                "message": "Please log in."
            }), 401

        if user["role"] != "Citizen":
            return jsonify({
                "success": False,
                "message": "Only citizens can edit their messages."
            }), 403

        cursor.execute(
            """
            SELECT input_id
            FROM citizen_inputs
            WHERE input_id = %s
              AND user_id = %s
            """,
            (input_id, user["user_id"])
        )

        if not cursor.fetchone():
            return jsonify({
                "success": False,
                "message": "Message not found or you cannot edit it."
            }), 404

        cursor.execute(
            """
            UPDATE citizen_inputs
            SET message = %s
            WHERE input_id = %s
              AND user_id = %s
            """,
            (message, input_id, user["user_id"])
        )

        connection.commit()

        return jsonify({
            "success": True,
            "message": "Message updated successfully."
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Update citizen input error:", e)

        return jsonify({
            "success": False,
            "message": "Unable to update your message."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =========================================
# DELETE FOR ME - SAVE IN MYSQL
# =========================================

@citizen_inputs_bp.route(
    "/citizen-inputs/<int:input_id>/hide",
    methods=["POST"]
)
def hide_citizen_input(input_id):

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        user = get_logged_in_user(cursor)

        if not user:
            return jsonify({
                "success": False,
                "message": "Please log in."
            }), 401

        if user["role"] != "Citizen":
            return jsonify({
                "success": False,
                "message": "Only citizens can hide their messages."
            }), 403

        cursor.execute(
            """
            SELECT input_id
            FROM citizen_inputs
            WHERE input_id = %s
              AND user_id = %s
            """,
            (input_id, user["user_id"])
        )

        if not cursor.fetchone():
            return jsonify({
                "success": False,
                "message": "Message not found or you cannot hide it."
            }), 404

        create_hidden_table(cursor)

        cursor.execute(
            """
            INSERT IGNORE INTO citizen_input_hidden
            (input_id, user_id)
            VALUES (%s, %s)
            """,
            (input_id, user["user_id"])
        )

        connection.commit()

        return jsonify({
            "success": True,
            "message": "Message hidden successfully."
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Hide citizen input error:", e)

        return jsonify({
            "success": False,
            "message": "Unable to hide this message."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =========================================
# DELETE FOR EVERYONE
# =========================================

@citizen_inputs_bp.route(
    "/citizen-inputs/<int:input_id>",
    methods=["DELETE"]
)
def delete_citizen_input(input_id):

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        user = get_logged_in_user(cursor)

        if not user:
            return jsonify({
                "success": False,
                "message": "Please log in."
            }), 401

        if user["role"] != "Citizen":
            return jsonify({
                "success": False,
                "message": "Only citizens can delete their messages."
            }), 403

        cursor.execute(
            """
            DELETE FROM citizen_inputs
            WHERE input_id = %s
              AND user_id = %s
            """,
            (input_id, user["user_id"])
        )

        if cursor.rowcount == 0:
            return jsonify({
                "success": False,
                "message": "Message not found or you cannot delete it."
            }), 404

        connection.commit()

        return jsonify({
            "success": True,
            "message": "Message deleted successfully."
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Delete citizen input error:", e)

        return jsonify({
            "success": False,
            "message": "Unable to delete your message."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()
