
import os
import uuid

from flask import (
    Blueprint,
    request,
    jsonify,
    session,
    send_from_directory
)
from werkzeug.utils import secure_filename

from db import get_db_connection


collaboration_bp = Blueprint("collaboration", __name__)

EDIT_LIMIT_MINUTES = 30
DELETE_EVERYONE_LIMIT_MINUTES = 15

# =====================================
# FILE UPLOAD SETTINGS
# =====================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

UPLOAD_FOLDER = os.path.join(
    BASE_DIR,
    "static",
    "uploads",
    "collaboration"
)

ALLOWED_EXTENSIONS = {
    "pdf",
    "doc",
    "docx",
    "txt",
    "jpg",
    "jpeg",
    "png"
}

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB


def allowed_file(filename):

    return (
        "." in filename and
        filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def save_attachment(file):

    if not file or not file.filename:
        return None, None

    original_name = secure_filename(file.filename)

    if not original_name:
        raise ValueError("Invalid file name.")

    if not allowed_file(original_name):
        raise ValueError(
            "Only PDF, DOC, DOCX, TXT, JPG, JPEG and PNG files are allowed."
        )

    file.stream.seek(0, os.SEEK_END)
    file_size = file.stream.tell()
    file.stream.seek(0)

    if file_size == 0:
        raise ValueError("The selected file is empty.")

    if file_size > MAX_FILE_SIZE:
        raise ValueError("File size cannot exceed 10 MB.")

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)

    extension = original_name.rsplit(".", 1)[1].lower()

    unique_name = f"{uuid.uuid4().hex}.{extension}"

    file_path = os.path.join(
        UPLOAD_FOLDER,
        unique_name
    )

    file.save(file_path)

    relative_path = os.path.join(
        "uploads",
        "collaboration",
        unique_name
    ).replace("\\", "/")

    return relative_path, file_path


def remove_attachment_file(attachment_path):

    if not attachment_path:
        return

    filename = os.path.basename(
        attachment_path.replace("\\", "/")
    )

    file_path = os.path.join(
        UPLOAD_FOLDER,
        filename
    )

    try:
        if os.path.isfile(file_path):
            os.remove(file_path)

    except OSError as e:
        print("Attachment deletion error:", e)


# =====================================
# CREATE HIDDEN MESSAGES TABLE
# =====================================

def create_hidden_table(cursor):

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS collaboration_message_hidden (
            hidden_id INT AUTO_INCREMENT PRIMARY KEY,
            message_id INT NOT NULL,
            user_id INT NOT NULL,
            hidden_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY unique_hidden_message_user (message_id, user_id)
        )
    """)


# =====================================
# GET LOGGED-IN USER
# =====================================

def get_current_user(cursor, user_id):

    cursor.execute("""
        SELECT user_id, full_name, role
        FROM users
        WHERE user_id = %s
    """, (user_id,))

    return cursor.fetchone()


# =====================================
# CHECK REPORT
# =====================================

def report_exists(cursor, issue_id):

    cursor.execute("""
        SELECT issue_id
        FROM civic_issues
        WHERE issue_id = %s
    """, (issue_id,))

    return cursor.fetchone() is not None


# =====================================
# GET: FETCH DISCUSSION MESSAGES
# =====================================

@collaboration_bp.route(
    "/collaboration/<int:issue_id>/messages",
    methods=["GET"]
)
def get_messages(issue_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        create_hidden_table(cursor)

        if not report_exists(cursor, issue_id):
            return jsonify({"message": "Report not found."}), 404

        cursor.execute("""
            SELECT
                cm.message_id,
                cm.issue_id,
                cm.user_id,
                cm.message,
                cm.attachment_path,
                cm.is_edited,
                cm.is_deleted,
                cm.created_at,
                cm.updated_at,
                u.full_name,
                u.role
            FROM collaboration_messages cm
            LEFT JOIN users u
                ON cm.user_id = u.user_id
            LEFT JOIN collaboration_message_hidden h
                ON h.message_id = cm.message_id
                AND h.user_id = %s
            WHERE cm.issue_id = %s
                AND h.hidden_id IS NULL
            ORDER BY cm.created_at ASC, cm.message_id ASC
        """, (user_id, issue_id))

        rows = cursor.fetchall()

        messages = []

        for row in rows:

            is_deleted = bool(row[6])

            if is_deleted:
                content = "This message was deleted"
                attachment_path = None
                attachment_name = ""

            else:
                content = row[3] or ""
                attachment_path = row[4]

                attachment_name = (
                    attachment_path.replace("\\", "/").split("/")[-1]
                    if attachment_path else ""
                )

            messages.append({
                "id": row[0],
                "issue_id": row[1],
                "user_id": row[2],
                "content": content,
                "attachment_path": attachment_path,
                "attachmentName": attachment_name,
                "downloadUrl": (
                    f"/collaboration/attachments/{row[0]}/download"
                    if attachment_path and not is_deleted else None
                ),
                "edited": bool(row[5]),
                "deleted": is_deleted,
                "createdAt": (
                    row[7].isoformat() if row[7] else None
                ),
                "updatedAt": (
                    row[8].isoformat() if row[8] else None
                ),
                "author": row[9] or "Unknown",
                "role": row[10] or "User"
            })

        return jsonify({"messages": messages}), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Fetch collaboration messages error:", e)

        return jsonify({
            "message": "Unable to fetch discussion messages."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# POST: SEND A NEW MESSAGE + ATTACHMENT
# =====================================

@collaboration_bp.route(
    "/collaboration/<int:issue_id>/messages",
    methods=["POST"]
)
def send_message(issue_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None
    saved_file_path = None

    try:

        # Accept both JSON and multipart form data.

        if request.content_type and "multipart/form-data" in request.content_type:
            message = str(request.form.get("message") or "").strip()
            attachment = request.files.get("attachment")

        else:
            data = request.get_json(silent=True) or {}
            message = str(data.get("message") or "").strip()
            attachment = None

        if not message and not (
            attachment and attachment.filename
        ):
            return jsonify({
                "message": "Please enter a message or select a file."
            }), 400

        connection = get_db_connection()
        cursor = connection.cursor()

        user = get_current_user(cursor, user_id)

        if not user:
            return jsonify({
                "message": "User account not found."
            }), 404

        role = str(user[2] or "").strip().lower()

        if role == "citizen":
            return jsonify({
                "message": "Citizens cannot send collaboration messages."
            }), 403

        if not report_exists(cursor, issue_id):
            return jsonify({
                "message": "Report not found."
            }), 404

        attachment_path = None

        if attachment and attachment.filename:

            attachment_path, saved_file_path = save_attachment(attachment)

        cursor.execute("""
            INSERT INTO collaboration_messages
            (
                issue_id,
                user_id,
                message,
                attachment_path,
                is_edited,
                is_deleted
            )
            VALUES (%s, %s, %s, %s, 0, 0)
        """, (
            issue_id,
            user_id,
            message or None,
            attachment_path
        ))

        message_id = cursor.lastrowid

        connection.commit()

        return jsonify({
            "message": "Message sent successfully.",
            "data": {
                "id": message_id,
                "issue_id": issue_id,
                "user_id": user_id,
                "content": message,
                "author": user[1] or "Unknown",
                "role": user[2] or "User",
                "edited": False,
                "deleted": False,
                "attachment_path": attachment_path,
                "attachmentName": (
                    os.path.basename(attachment_path)
                    if attachment_path else ""
                ),
                "downloadUrl": (
                    f"/collaboration/attachments/{message_id}/download"
                    if attachment_path else None
                )
            }
        }), 201

    except ValueError as e:

        if saved_file_path and os.path.isfile(saved_file_path):
            os.remove(saved_file_path)

        if connection:
            connection.rollback()

        return jsonify({"message": str(e)}), 400

    except Exception as e:

        if saved_file_path and os.path.isfile(saved_file_path):
            os.remove(saved_file_path)

        if connection:
            connection.rollback()

        print("Send collaboration message error:", e)

        return jsonify({
            "message": "Unable to send your message."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# GET: DOWNLOAD ATTACHMENT
# =====================================

@collaboration_bp.route(
    "/collaboration/attachments/<int:message_id>/download",
    methods=["GET"]
)
def download_attachment(message_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        cursor.execute("""
            SELECT attachment_path, is_deleted
            FROM collaboration_messages
            WHERE message_id = %s
        """, (message_id,))

        item = cursor.fetchone()

        if not item:
            return jsonify({
                "message": "Message not found."
            }), 404

        attachment_path = item[0]
        is_deleted = bool(item[1])

        if is_deleted or not attachment_path:
            return jsonify({
                "message": "Attachment is no longer available."
            }), 404

        filename = os.path.basename(
            attachment_path.replace("\\", "/")
        )

        if not filename:
            return jsonify({
                "message": "Invalid attachment."
            }), 404

        if not os.path.isfile(
            os.path.join(UPLOAD_FOLDER, filename)
        ):
            return jsonify({
                "message": "Attachment file not found."
            }), 404

        return send_from_directory(
            UPLOAD_FOLDER,
            filename,
            as_attachment=True
        )

    except Exception as e:

        print("Download collaboration attachment error:", e)

        return jsonify({
            "message": "Unable to download the attachment."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# PUT: EDIT A MESSAGE
# =====================================

@collaboration_bp.route(
    "/collaboration/messages/<int:message_id>",
    methods=["PUT"]
)
def edit_message(message_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        data = request.get_json(silent=True) or {}

        new_message = str(data.get("message") or "").strip()

        if not new_message:
            return jsonify({
                "message": "Message cannot be empty."
            }), 400

        connection = get_db_connection()
        cursor = connection.cursor()

        cursor.execute("""
            SELECT
                user_id,
                is_deleted,
                TIMESTAMPDIFF(SECOND, created_at, NOW())
            FROM collaboration_messages
            WHERE message_id = %s
            FOR UPDATE
        """, (message_id,))

        item = cursor.fetchone()

        if not item:
            return jsonify({
                "message": "Message not found."
            }), 404

        if int(item[0]) != int(user_id):
            return jsonify({
                "message": "You can edit only your own messages."
            }), 403

        if item[1]:
            return jsonify({
                "message": "Deleted messages cannot be edited."
            }), 400

        if (
            item[2] is None or
            int(item[2]) > EDIT_LIMIT_MINUTES * 60
        ):
            return jsonify({
                "message": "The 30-minute edit time has expired."
            }), 400

        cursor.execute("""
            UPDATE collaboration_messages
            SET
                message = %s,
                is_edited = 1
            WHERE message_id = %s
                AND user_id = %s
        """, (new_message, message_id, user_id))

        connection.commit()

        return jsonify({
            "message": "Message updated successfully.",
            "message_id": message_id,
            "content": new_message,
            "edited": True
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Edit collaboration message error:", e)

        return jsonify({
            "message": "Unable to edit the message."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# POST: DELETE MESSAGE FOR ME
# =====================================

@collaboration_bp.route(
    "/collaboration/messages/<int:message_id>/hide",
    methods=["POST"]
)
def hide_message(message_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        create_hidden_table(cursor)

        cursor.execute("""
            SELECT message_id
            FROM collaboration_messages
            WHERE message_id = %s
        """, (message_id,))

        if not cursor.fetchone():
            return jsonify({
                "message": "Message not found."
            }), 404

        cursor.execute("""
            INSERT IGNORE INTO collaboration_message_hidden
            (message_id, user_id)
            VALUES (%s, %s)
        """, (message_id, user_id))

        connection.commit()

        return jsonify({
            "message": "Message deleted for you.",
            "message_id": message_id
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Hide collaboration message error:", e)

        return jsonify({
            "message": "Unable to delete the message for you."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# DELETE: DELETE MESSAGE FOR EVERYONE
# =====================================

@collaboration_bp.route(
    "/collaboration/messages/<int:message_id>/delete",
    methods=["DELETE"]
)
def delete_message_for_everyone(message_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None
    attachment_path = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        cursor.execute("""
            SELECT
                user_id,
                is_deleted,
                attachment_path,
                TIMESTAMPDIFF(SECOND, created_at, NOW())
            FROM collaboration_messages
            WHERE message_id = %s
            FOR UPDATE
        """, (message_id,))

        item = cursor.fetchone()

        if not item:
            return jsonify({
                "message": "Message not found."
            }), 404

        if int(item[0]) != int(user_id):
            return jsonify({
                "message": "You can delete only your own messages."
            }), 403

        if item[1]:
            return jsonify({
                "message": "Message is already deleted."
            }), 400

        if (
            item[3] is None or
            int(item[3]) > DELETE_EVERYONE_LIMIT_MINUTES * 60
        ):
            return jsonify({
                "message": "The 15-minute delete time has expired."
            }), 400

        attachment_path = item[2]

        cursor.execute("""
            UPDATE collaboration_messages
            SET
                is_deleted = 1,
                message = NULL,
                attachment_path = NULL
            WHERE message_id = %s
                AND user_id = %s
        """, (message_id, user_id))

        connection.commit()

        # Remove the physical attachment after successful DB update.

        remove_attachment_file(attachment_path)

        return jsonify({
            "message": "Message deleted for everyone.",
            "message_id": message_id,
            "deleted": True,
            "content": "This message was deleted"
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Delete collaboration message error:", e)

        return jsonify({
            "message": "Unable to delete the message."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()
