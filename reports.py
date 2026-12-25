
import os
import base64
import uuid
import binascii
import secrets
import json

from flask import Blueprint, request, jsonify, session
from db import get_db_connection

from ai_service import (
    analyze_civic_report,
    extract_report_skills,
    rank_reports_for_academia,
    detect_duplicate_civic_report,
    get_duplicate_priority
)


report_bp = Blueprint("reports", __name__)
ACADEMIA_ROLES = [
    "academia",
    "students",
    "research scholars",
    "faculty members",
    "other academic staff"
]

UPLOAD_FOLDER = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "static",
    "uploads",
    "reports"
)

MAX_IMAGE_SIZE = 3 * 1024 * 1024

ALLOWED_REPORT_ROLES = ["Citizen", "Academia", "Industry"]

ALLOWED_SOLUTION_ROLES = [
    "academia", "students", "student", "faculty member",
    "faculty_member", "research scholar", "research_scholar",
    "industry"
]

SOLVER_STAGES = [2, 3, 4, 5]
GOVERNMENT_STAGES = [6, 7, 8, 9]

STAGE_STATUSES = {
    1: "Pending",
    2: "In Progress",
    3: "In Progress",
    4: "In Progress",
    5: "In Progress",
    6: "Under Review",
    7: "Under Review",
    8: "Needs Improvement",
    9: "Resolved"
}

STAGE_PROGRESS = {
    1: 0,
    2: 5,
    3: 15,
    4: 25,
    5: 50,
    6: 75,
    7: 90,
    8: 75,
    9: 100
}

ALLOWED_TRANSITIONS = {
    1: [2],
    2: [3],
    3: [4],
    4: [5],
    5: [6],
    6: [7, 8],
    7: [9],
    8: [3]
}

CATEGORY_CODES = {
    "road": "RD",
    "roads": "RD",
    "water": "WS",
    "water supply": "WS",
    "electricity": "EL",
    "waste management": "WM",
    "streetlight": "SL",
    "drainage": "DR",
    "public safety": "PS",
    "environment": "EN",
    "other": "OT"
}

ALLOWED_AI_CATEGORIES = {
    "road": "Road",
    "electricity": "Electricity",
    "water": "Water",
    "waste management": "Waste Management",
    "streetlight": "Streetlight",
    "drainage": "Drainage",
    "public safety": "Public Safety",
    "environment": "Environment",
    "other": "Other"
}


# =====================================
# COUNT-BASED PRIORITY CALCULATION
# =====================================

def calculate_final_priority(total_reports):
    """
    Priority depends ONLY on the total number
    of matching reports.

    1-2 reports: Low
    3-5 reports: Medium
    6 or more reports: High
    """

    return get_duplicate_priority(int(total_reports or 1))


# =====================================
# NOTIFICATIONS TABLE
# =====================================

def create_notifications_table(cursor):

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            notification_id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            issue_id INT NOT NULL,
            title VARCHAR(150) NOT NULL,
            message TEXT NOT NULL,
            notification_type VARCHAR(50) DEFAULT 'general',
            is_read TINYINT(1) DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_notifications_user (user_id),
            INDEX idx_notifications_issue (issue_id)
        )
    """)


def create_notification(
    cursor,
    user_id,
    issue_id,
    title,
    message,
    notification_type="general"
):

    cursor.execute("""
        INSERT INTO notifications
        (
            user_id,
            issue_id,
            title,
            message,
            notification_type
        )
        VALUES (%s, %s, %s, %s, %s)
    """, (
        user_id,
        issue_id,
        title,
        message,
        notification_type
    ))


# =====================================
# CATEGORY AND PROGRESS HELPERS
# =====================================

def get_category_code(category):

    normalized_category = str(category or "").strip().lower()

    return CATEGORY_CODES.get(normalized_category, "OT")


def get_stage_progress(stage):

    return STAGE_PROGRESS.get(int(stage), 0)


def generate_report_id(cursor, category):

    category_code = get_category_code(category)

    for attempt in range(100):

        random_number = secrets.randbelow(10000)

        report_id = (
            "SC-" +
            category_code +
            str(random_number).zfill(4)
        )

        cursor.execute(
            """
            SELECT issue_id
            FROM civic_issues
            WHERE report_id = %s
            """,
            (report_id,)
        )

        if not cursor.fetchone():
            return report_id

    raise Exception("Unable to generate a unique Report ID.")


def assign_missing_report_ids(cursor):

    cursor.execute("""
        SELECT issue_id, category
        FROM civic_issues
        WHERE report_id IS NULL OR report_id = ''
        ORDER BY issue_id ASC
    """)

    old_reports = cursor.fetchall()

    for report in old_reports:

        report_id = generate_report_id(cursor, report[1])

        cursor.execute("""
            UPDATE civic_issues
            SET report_id = %s
            WHERE issue_id = %s
        """, (report_id, report[0]))


def get_user_role(cursor, user_id):

    cursor.execute(
        "SELECT role FROM users WHERE user_id = %s",
        (user_id,)
    )

    result = cursor.fetchone()

    return result[0] if result else None


def format_report(row):

    required_skills = row[14] if len(row) > 14 else []

    if isinstance(required_skills, str):
        try:
            required_skills = json.loads(required_skills)
        except (TypeError, ValueError):
            required_skills = []

    if not isinstance(required_skills, list):
        required_skills = []

    return {
        "issue_id": row[0],
        "report_id": row[13],
        "user_id": row[1],
        "title": row[2],
        "description": row[3],
        "category": row[4],
        "location": row[5],
        "image_path": row[6],
        "priority": row[7],
        "status": row[8],
        "created_at": row[9].isoformat() if row[9] else None,
        "resolved_at": row[10].isoformat() if row[10] else None,
        "reportedBy": row[11] or "Unknown",
        "reporterRole": row[12] or "User",
        "required_skills": required_skills
    }


# =====================================
# DUPLICATE REPORT HELPERS
# =====================================

def get_main_issue_id(cursor, issue_id):

    cursor.execute("""
        SELECT main_issue_id
        FROM issue_report_links
        WHERE original_issue_id = %s
    """, (issue_id,))

    result = cursor.fetchone()

    return int(result[0]) if result else int(issue_id)


def get_duplicate_report_details(cursor, issue_id):

    cursor.execute("""
        SELECT
            l.main_issue_id,
            main.report_id,
            main.title,
            main.status
        FROM issue_report_links l
        JOIN civic_issues main
            ON main.issue_id = l.main_issue_id
        WHERE l.original_issue_id = %s
    """, (issue_id,))

    result = cursor.fetchone()

    if not result:
        return None

    return {
        "main_issue_id": result[0],
        "main_report_id": result[1],
        "main_title": result[2],
        "main_status": result[3]
    }


def get_main_report_candidates(cursor, category):

    cursor.execute("""
        SELECT
            ci.issue_id,
            ci.title,
            ci.description,
            ci.location,
            ci.category
        FROM civic_issues ci
        WHERE LOWER(TRIM(ci.category)) = LOWER(TRIM(%s))
          AND NOT EXISTS (
              SELECT 1
              FROM issue_report_links l
              WHERE l.original_issue_id = ci.issue_id
          )
        ORDER BY ci.issue_id ASC
        FOR UPDATE
    """, (category,))

    rows = cursor.fetchall()

    return [
        {
            "issue_id": row[0],
            "title": row[1],
            "description": row[2],
            "location": row[3],
            "category": row[4]
        }
        for row in rows
    ]


def get_main_report_count(cursor, main_issue_id):

    cursor.execute("""
        SELECT COUNT(*)
        FROM issue_report_links
        WHERE main_issue_id = %s
    """, (main_issue_id,))

    linked_count = cursor.fetchone()[0]

    return int(linked_count) + 1


def update_main_report_priority(cursor, main_issue_id):
    """
    Recalculate priority using only the number
    of matching reports.

    Severity is never considered.
    """

    total_reports = get_main_report_count(
        cursor,
        main_issue_id
    )

    final_priority = calculate_final_priority(total_reports)

    cursor.execute("""
        UPDATE civic_issues
        SET priority = %s
        WHERE issue_id = %s
    """, (final_priority, main_issue_id))

    cursor.execute("""
        UPDATE civic_issues
        SET priority = %s
        WHERE issue_id IN (
            SELECT original_issue_id
            FROM issue_report_links
            WHERE main_issue_id = %s
        )
    """, (final_priority, main_issue_id))

    return total_reports, final_priority


def find_matching_report(
    cursor,
    title,
    description,
    location,
    category
):
    """
    Check whether the submitted report matches an existing
    consolidated report in the same category.
    """

    existing_reports = get_main_report_candidates(
        cursor,
        category
    )

    if not existing_reports:
        return {
            "is_duplicate": False,
            "main_issue_id": None,
            "reason": ""
        }

    return detect_duplicate_civic_report(
        title,
        description,
        location,
        existing_reports
    )


# =====================================
# REVISION-AWARE WORKFLOW HELPERS
# =====================================

def get_issue_updates(cursor, issue_id):

    cursor.execute("""
        SELECT
            update_id,
            updated_by,
            status,
            remarks,
            stage,
            updated_at
        FROM issue_updates
        WHERE issue_id = %s
        ORDER BY updated_at ASC, update_id ASC
    """, (issue_id,))

    return cursor.fetchall()


def get_latest_stage(cursor, issue_id):

    cursor.execute("""
        SELECT stage
        FROM issue_updates
        WHERE issue_id = %s
        ORDER BY updated_at DESC, update_id DESC
        LIMIT 1
    """, (issue_id,))

    result = cursor.fetchone()

    return int(result[0]) if result else 1


def get_current_revision_stage(cursor, issue_id):

    updates = get_issue_updates(cursor, issue_id)

    if not updates:
        return 1

    latest_improvement_index = None

    for index, update in enumerate(updates):

        if int(update[4]) == 8:
            latest_improvement_index = index

    if latest_improvement_index is not None:

        revision_updates = updates[latest_improvement_index + 1:]

        if not revision_updates:
            return 8

        return int(revision_updates[-1][4])

    return int(updates[-1][4])


def save_stage_update(
    cursor,
    issue_id,
    user_id,
    stage,
    remarks=None
):

    status = STAGE_STATUSES[stage]

    cursor.execute("""
        INSERT INTO issue_updates
        (
            issue_id,
            updated_by,
            status,
            remarks,
            stage
        )
        VALUES (%s, %s, %s, %s, %s)
    """, (
        issue_id,
        user_id,
        status,
        remarks,
        stage
    ))

    if stage == 9:

        cursor.execute("""
            UPDATE civic_issues
            SET status = %s, resolved_at = NOW()
            WHERE issue_id = %s
        """, (status, issue_id))

    else:

        cursor.execute("""
            UPDATE civic_issues
            SET status = %s
            WHERE issue_id = %s
        """, (status, issue_id))

    return {
        "stage": stage,
        "status": status,
        "progress": get_stage_progress(stage),
        "remarks": remarks,
        "updated_by": user_id
    }


# =====================================
# GET: MY REPORTS
# =====================================

@report_bp.route("/reports", methods=["GET"])
def get_my_reports():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        assign_missing_report_ids(cursor)
        connection.commit()

        cursor.execute("""
            SELECT
                ci.issue_id,
                ci.user_id,
                ci.title,
                ci.description,
                ci.category,
                ci.location,
                ci.image_path,
                ci.priority,
                ci.status,
                ci.created_at,
                ci.resolved_at,
                u.full_name,
                u.role,
                ci.report_id
            FROM civic_issues ci
            LEFT JOIN users u ON ci.user_id = u.user_id
            WHERE ci.user_id = %s
            ORDER BY ci.created_at DESC
        """, (user_id,))

        reports = []

        for row in cursor.fetchall():

            report = format_report(row)

            duplicate_details = get_duplicate_report_details(
                cursor,
                report["issue_id"]
            )

            if duplicate_details:

                main_issue_id = duplicate_details["main_issue_id"]

                stage = get_current_revision_stage(
                    cursor,
                    main_issue_id
                )

                report["is_duplicate"] = True
                report["main_issue_id"] = main_issue_id
                report["main_report_id"] = duplicate_details["main_report_id"]

                report["duplicate_message"] = (
                    "Already reported – linked to "
                    + str(duplicate_details["main_report_id"])
                )

                report["main_status"] = duplicate_details["main_status"]

            else:

                stage = get_current_revision_stage(
                    cursor,
                    report["issue_id"]
                )

                report["is_duplicate"] = False
                report["main_issue_id"] = report["issue_id"]
                report["main_report_id"] = report["report_id"]
                report["duplicate_message"] = None
                report["main_status"] = report["status"]

            report["stage"] = stage
            report["progress"] = get_stage_progress(stage)

            reports.append(report)

        return jsonify({"reports": reports}), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("My reports fetch error:", e)

        return jsonify({
            "message": "Unable to fetch your reports."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# GET: ALL CONSOLIDATED REPORTS,
# SOLUTIONS AND UPDATES
# =====================================

@report_bp.route("/reports/all", methods=["GET"])
def get_all_reports():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        assign_missing_report_ids(cursor)
        connection.commit()

        cursor.execute("""
            SELECT
                ci.issue_id,
                ci.user_id,
                ci.title,
                ci.description,
                ci.category,
                ci.location,
                ci.image_path,
                ci.priority,
                ci.status,
                ci.created_at,
                ci.resolved_at,
                u.full_name,
                u.role,
                ci.report_id,
                ci.required_skills
            FROM civic_issues ci
            LEFT JOIN users u ON ci.user_id = u.user_id
            WHERE NOT EXISTS (
                SELECT 1
                FROM issue_report_links l
                WHERE l.original_issue_id = ci.issue_id
            )
            ORDER BY ci.created_at DESC
        """)

        reports = [
            format_report(row)
            for row in cursor.fetchall()
        ]

        # =====================================
        # ACADEMIA MATCH SCORE CACHE
        # =====================================

        current_role = str(
            get_user_role(cursor, user_id) or ""
        ).strip().lower()

        if current_role in ACADEMIA_ROLES:

            cursor.execute("""
                SELECT
                    skills,
                    expertise,
                    department,
                    area_of_interest,
                    research_interest
                FROM academic_profiles
                WHERE user_id = %s
                LIMIT 1
            """, (user_id,))

            profile_row = cursor.fetchone()

            if profile_row:

                academic_profile = {
                    "skills": profile_row[0],
                    "expertise": profile_row[1],
                    "department": profile_row[2],
                    "area_of_interest": profile_row[3],
                    "research_interest": profile_row[4]
                }

                try:

                    # Load previously saved match scores.
                    cursor.execute("""
                        SELECT
                            issue_id,
                            match_score,
                            is_recommended,
                            match_reason
                        FROM academia_report_matches
                        WHERE user_id = %s
                    """, (user_id,))

                    saved_matches = {
                        int(row[0]): {
                            "match_score": int(row[1] or 0),
                            "is_recommended": bool(row[2]),
                            "match_reason": row[3] or ""
                        }
                        for row in cursor.fetchall()
                    }

                    # Only reports without a saved score
                    # need to be sent to the AI.
                    reports_to_match = [
                        report
                        for report in reports
                        if int(report["issue_id"]) not in saved_matches
                    ]

                    newly_matched_reports = []

                    if reports_to_match:

                        newly_matched_reports = rank_reports_for_academia(
                            academic_profile,
                            reports_to_match
                        )

                        # Save newly calculated match scores.
                        for report in newly_matched_reports:

                            issue_id = int(report["issue_id"])
                            match_score = max(
                                0,
                                min(100, int(report.get("match_score", 0) or 0))
                            )

                            is_recommended = bool(
                                report.get("is_recommended", False)
                            )

                            match_reason = str(
                                report.get("match_reason") or ""
                            )

                            cursor.execute("""
                                INSERT INTO academia_report_matches
                                (
                                    user_id,
                                    issue_id,
                                    match_score,
                                    is_recommended,
                                    match_reason
                                )
                                VALUES (%s, %s, %s, %s, %s)
                                ON DUPLICATE KEY UPDATE
                                    match_score = VALUES(match_score),
                                    is_recommended = VALUES(is_recommended),
                                    match_reason = VALUES(match_reason)
                            """, (
                                user_id,
                                issue_id,
                                match_score,
                                int(is_recommended),
                                match_reason
                            ))

                            saved_matches[issue_id] = {
                                "match_score": match_score,
                                "is_recommended": is_recommended,
                                "match_reason": match_reason
                            }

                        connection.commit()

                    # Apply saved scores to every report.
                    for report in reports:

                        issue_id = int(report["issue_id"])
                        saved_match = saved_matches.get(issue_id)

                        if saved_match:

                            report["match_score"] = saved_match["match_score"]
                            report["is_recommended"] = saved_match["is_recommended"]
                            report["match_reason"] = saved_match["match_reason"]

                        else:

                            report["match_score"] = 0
                            report["is_recommended"] = False
                            report["match_reason"] = (
                                "Personalized matching is temporarily unavailable."
                            )

                    # Recommended reports first, then highest score.
                    reports.sort(
                        key=lambda report: (
                            bool(report.get("is_recommended")),
                            int(report.get("match_score", 0))
                        ),
                        reverse=True
                    )

                except Exception as matching_error:

                    if connection:
                        connection.rollback()

                    print(
                        "Academia report matching/cache error:",
                        matching_error
                    )

                    # Matching failure must never hide reports.
                    for report in reports:

                        report["match_score"] = 0
                        report["is_recommended"] = False
                        report["match_reason"] = (
                            "Personalized matching is temporarily unavailable."
                        )

            else:

                for report in reports:

                    report["match_score"] = 0
                    report["is_recommended"] = False
                    report["match_reason"] = (
                        "Complete your academic profile to receive recommendations."
                    )

        cursor.execute("""
            SELECT
                collaboration_id,
                issue_id,
                user_id,
                description,
                created_at
            FROM collaborations
            WHERE contribution_type = 'Solution'
            ORDER BY created_at ASC, collaboration_id ASC
        """)

        solution_rows = cursor.fetchall()

        solutions_by_issue = {}

        for row in solution_rows:

            solutions_by_issue.setdefault(row[1], []).append({
                "collaboration_id": row[0],
                "user_id": row[2],
                "text": row[3],
                "version": len(solutions_by_issue.get(row[1], [])) + 1,
                "by": "User " + str(row[2]),
                "at": row[4].isoformat() if row[4] else None
            })

        cursor.execute("""
            SELECT
                update_id,
                issue_id,
                updated_by,
                status,
                remarks,
                stage,
                updated_at
            FROM issue_updates
            ORDER BY updated_at ASC, update_id ASC
        """)

        update_rows = cursor.fetchall()

        updates_by_issue = {}

        for row in update_rows:

            update_data = {
                "update_id": row[0],
                "issue_id": row[1],
                "updated_by": row[2],
                "status": row[3],
                "remarks": row[4],
                "stage": int(row[5]),
                "updated_at": row[6].isoformat() if row[6] else None
            }

            updates_by_issue.setdefault(row[1], []).append(update_data)

        for report in reports:

            issue_id = report["issue_id"]

            issue_solutions = solutions_by_issue.get(issue_id, [])

            report["solutions"] = issue_solutions
            report["solution"] = (
                issue_solutions[-1]
                if issue_solutions
                else None
            )

            report_updates = updates_by_issue.get(issue_id, [])

            report["updates"] = report_updates

            stage = get_current_revision_stage(cursor, issue_id)

            report["stage"] = stage
            report["progress"] = get_stage_progress(stage)

            report["stageLog"] = [
                {
                    "stage": update["stage"],
                    "status": update["status"],
                    "remarks": update["remarks"],
                    "updated_by": update["updated_by"],
                    "at": update["updated_at"]
                }
                for update in report_updates
            ]

            report["total_reports"] = get_main_report_count(
                cursor,
                issue_id
            )

        return jsonify({"reports": reports}), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("All reports fetch error:", e)

        return jsonify({
            "message": "Unable to fetch reports."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# POST: UPDATE WORKFLOW STAGE
# =====================================

@report_bp.route(
    "/reports/<int:issue_id>/updates",
    methods=["POST"]
)
def update_report_stage(issue_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        data = request.get_json(silent=True) or {}

        try:
            stage = int(data.get("stage"))
        except (TypeError, ValueError):
            return jsonify({
                "message": "A valid stage number is required."
            }), 400

        if stage not in range(2, 10):
            return jsonify({
                "message": "Invalid workflow stage."
            }), 400

        remarks = str(data.get("remarks") or "").strip()

        connection = get_db_connection()
        cursor = connection.cursor()

        role = get_user_role(cursor, user_id)

        if not role:
            return jsonify({
                "message": "User account not found."
            }), 404

        normalized_role = str(role).strip().lower()

        if stage in SOLVER_STAGES:

            if normalized_role not in ALLOWED_SOLUTION_ROLES:
                return jsonify({
                    "message": "Only Academia and Industry users can update this stage."
                }), 403

        elif stage in GOVERNMENT_STAGES:

            if normalized_role != "government":
                return jsonify({
                    "message": "Only Government users can update this stage."
                }), 403

        issue_id = get_main_issue_id(cursor, issue_id)

        cursor.execute("""
            SELECT issue_id
            FROM civic_issues
            WHERE issue_id = %s
            FOR UPDATE
        """, (issue_id,))

        if not cursor.fetchone():
            return jsonify({
                "message": "Report not found."
            }), 404

        current_stage = get_current_revision_stage(cursor, issue_id)

        allowed_next_stages = ALLOWED_TRANSITIONS.get(
            current_stage,
            []
        )

        if stage not in allowed_next_stages:
            return jsonify({
                "message": (
                    "This stage cannot be updated now. "
                    "Please follow the workflow sequence."
                ),
                "current_stage": current_stage,
                "requested_stage": stage
            }), 400

        if stage == 8 and not remarks:
            return jsonify({
                "message": "Please enter the reason for improvement."
            }), 400

        if stage == 8:

            cursor.execute("""
                SELECT user_id
                FROM collaborations
                WHERE issue_id = %s
                    AND contribution_type = 'Solution'
                ORDER BY created_at DESC, collaboration_id DESC
                LIMIT 1
            """, (issue_id,))

            solution_owner = cursor.fetchone()

            if not solution_owner:
                return jsonify({
                    "message": "No submitted solution was found."
                }), 400

            solver_user_id = solution_owner[0]

            if int(solver_user_id) == int(user_id):
                return jsonify({
                    "message": "Government cannot request improvement for its own solution."
                }), 400

            update_data = save_stage_update(
                cursor,
                issue_id,
                user_id,
                8,
                remarks
            )

            create_notifications_table(cursor)

            create_notification(
                cursor,
                solver_user_id,
                issue_id,
                "Solution Needs Improvement",
                "Government has requested improvements for your solution. Reason: " + remarks,
                "needs_improvement"
            )

        else:

            update_data = save_stage_update(
                cursor,
                issue_id,
                user_id,
                stage,
                remarks or None
            )

        connection.commit()

        return jsonify({
            "message": "Report progress updated successfully.",
            "issue_id": issue_id,
            **update_data
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Stage update error:", e)

        return jsonify({
            "message": "Unable to update report progress."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# POST: SUBMIT A SOLUTION
# =====================================

@report_bp.route(
    "/reports/<int:issue_id>/solutions",
    methods=["POST"]
)
def submit_solution(issue_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        role = get_user_role(cursor, user_id)

        if not role:
            return jsonify({
                "message": "User account not found."
            }), 404

        normalized_role = str(role).strip().lower()

        if normalized_role not in ALLOWED_SOLUTION_ROLES:
            return jsonify({
                "message": "Only Academia members and Industry users can submit solutions."
            }), 403

        data = request.get_json(silent=True) or {}

        description = str(data.get("description") or "").strip()

        if not description:
            return jsonify({
                "message": "Please enter your solution."
            }), 400

        issue_id = get_main_issue_id(cursor, issue_id)

        cursor.execute("""
            SELECT issue_id
            FROM civic_issues
            WHERE issue_id = %s
            FOR UPDATE
        """, (issue_id,))

        if not cursor.fetchone():
            return jsonify({
                "message": "Report not found."
            }), 404

        current_stage = get_current_revision_stage(cursor, issue_id)

        if current_stage not in [4, 8]:
            return jsonify({
                "message": "A solution cannot be submitted at this workflow stage.",
                "current_stage": current_stage
            }), 400

        cursor.execute("""
            INSERT INTO collaborations
            (
                issue_id,
                user_id,
                contribution_type,
                description
            )
            VALUES (%s, %s, 'Solution', %s)
        """, (issue_id, user_id, description))

        collaboration_id = cursor.lastrowid

        connection.commit()

        return jsonify({
            "message": "Solution submitted successfully.",
            "collaboration_id": collaboration_id,
            "issue_id": issue_id,
            "user_id": user_id,
            "description": description
        }), 201

    except Exception as e:

        if connection:
            connection.rollback()

        print("Solution submission error:", e)

        return jsonify({
            "message": "Unable to submit solution. Please try again."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# GET: MY NOTIFICATIONS
# =====================================

@report_bp.route("/notifications", methods=["GET"])
def get_my_notifications():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        create_notifications_table(cursor)
        connection.commit()

        cursor.execute("""
            SELECT
                notification_id,
                issue_id,
                title,
                message,
                notification_type,
                is_read,
                created_at
            FROM notifications
            WHERE user_id = %s
            ORDER BY created_at DESC, notification_id DESC
        """, (user_id,))

        notifications = []

        for row in cursor.fetchall():

            notifications.append({
                "notification_id": row[0],
                "issue_id": row[1],
                "title": row[2],
                "message": row[3],
                "type": row[4],
                "is_read": bool(row[5]),
                "created_at": row[6].isoformat() if row[6] else None
            })

        return jsonify({
            "notifications": notifications
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Fetch notifications error:", e)

        return jsonify({
            "message": "Unable to fetch notifications."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# POST: MARK NOTIFICATION AS READ
# =====================================

@report_bp.route(
    "/notifications/<int:notification_id>/read",
    methods=["POST"]
)
def mark_notification_read(notification_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        cursor.execute("""
            UPDATE notifications
            SET is_read = 1
            WHERE notification_id = %s
                AND user_id = %s
        """, (notification_id, user_id))

        connection.commit()

        if cursor.rowcount == 0:
            return jsonify({
                "message": "Notification not found."
            }), 404

        return jsonify({
            "message": "Notification marked as read."
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Mark notification read error:", e)

        return jsonify({
            "message": "Unable to update notification."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# POST: MARK REPORT AS RESOLVED
# =====================================

@report_bp.route(
    "/reports/<int:issue_id>/resolve",
    methods=["POST"]
)
def resolve_report(issue_id):

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({"message": "Please log in."}), 401

    connection = None
    cursor = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        role = get_user_role(cursor, user_id)

        if not role:
            return jsonify({
                "message": "User account not found."
            }), 404

        if str(role).strip().lower() != "government":
            return jsonify({
                "message": "Only Government users can resolve reports."
            }), 403

        issue_id = get_main_issue_id(cursor, issue_id)

        cursor.execute("""
            SELECT issue_id, status, resolved_at
            FROM civic_issues
            WHERE issue_id = %s
            FOR UPDATE
        """, (issue_id,))

        report = cursor.fetchone()

        if not report:
            return jsonify({
                "message": "Report not found."
            }), 404

        if str(report[1]).strip().lower() == "resolved":

            resolved_at = report[2].isoformat() if report[2] else None

            return jsonify({
                "message": "Report is already Resolved.",
                "issue_id": issue_id,
                "status": "Resolved",
                "stage": 9,
                "progress": get_stage_progress(9),
                "resolved_at": resolved_at
            }), 200

        current_stage = get_current_revision_stage(cursor, issue_id)

        if current_stage != 7:
            return jsonify({
                "message": "Only an approved report can be marked as Resolved.",
                "current_stage": current_stage
            }), 400

        save_stage_update(
            cursor,
            issue_id,
            user_id,
            9,
            "Report marked as Resolved."
        )

        connection.commit()

        cursor.execute("""
            SELECT resolved_at
            FROM civic_issues
            WHERE issue_id = %s
        """, (issue_id,))

        result = cursor.fetchone()

        resolved_at = result[0].isoformat() if result and result[0] else None

        return jsonify({
            "message": "Report marked as Resolved successfully.",
            "issue_id": issue_id,
            "status": "Resolved",
            "stage": 9,
            "progress": get_stage_progress(9),
            "resolved_at": resolved_at
        }), 200

    except Exception as e:

        if connection:
            connection.rollback()

        print("Resolve report error:", e)

        return jsonify({
            "message": "Unable to resolve the report."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# POST: ANALYZE CIVIC REPORT USING AI
# SMART ASSISTANT PRIORITY DETECTION
# =====================================

@report_bp.route("/reports/analyze", methods=["POST"])
def analyze_report():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "message": "Please log in before analyzing a report."
        }), 401

    connection = None
    cursor = None

    try:

        data = request.get_json(silent=True) or {}

        title = str(data.get("title") or "").strip()
        description = str(data.get("description") or "").strip()
        location = str(data.get("location") or "").strip()

        if not title or not description:
            return jsonify({
                "message": "Please provide the problem title and description."
            }), 400

        if len(title) > 150:
            return jsonify({
                "message": "Problem title must not exceed 150 characters."
            }), 400

        connection = get_db_connection()
        cursor = connection.cursor()

        role = get_user_role(cursor, user_id)

        if not role:
            return jsonify({
                "message": "User account not found."
            }), 404

        if str(role).strip() not in ALLOWED_REPORT_ROLES:
            return jsonify({
                "message": "You are not allowed to submit reports."
            }), 403

        # ---------------------------------
        # 1. AI CATEGORY ANALYSIS
        # ---------------------------------

        try:

            ai_result = analyze_civic_report(
                title,
                description
            )

            if not isinstance(ai_result, dict):
                raise ValueError("Invalid AI response format.")

            ai_category = str(
                ai_result.get("category") or ""
            ).strip().lower()

            category = ALLOWED_AI_CATEGORIES.get(ai_category)

            if not category:
                raise ValueError("AI returned an invalid category.")

        except Exception as ai_error:

            print("AI report analysis error:", ai_error)

            return jsonify({
                "message": "AI analysis is temporarily unavailable. Please try again."
            }), 503

        # ---------------------------------
        # 2. CHECK MATCHING REPORTS
        # ---------------------------------

        total_reports = 1
        is_duplicate = False
        main_issue_id = None
        main_report_id = None
        duplicate_message = None
        duplicate_check_available = True

        if location:

            try:

                duplicate_result = find_matching_report(
                    cursor,
                    title,
                    description,
                    location,
                    category
                )

                if duplicate_result.get("is_duplicate"):

                    matched_main_id = duplicate_result.get("main_issue_id")

                    cursor.execute("""
                        SELECT issue_id, report_id
                        FROM civic_issues
                        WHERE issue_id = %s
                    """, (matched_main_id,))

                    main_report = cursor.fetchone()

                    if main_report:

                        main_issue_id = int(main_report[0])
                        main_report_id = main_report[1]

                        existing_count = get_main_report_count(
                            cursor,
                            main_issue_id
                        )

                        total_reports = existing_count + 1

                        is_duplicate = True

                        duplicate_message = (
                            "This problem may already be reported. "
                            "It matches report " + str(main_report_id) + "."
                        )

            except Exception as duplicate_error:

                print(
                    "Analysis duplicate detection error:",
                    duplicate_error
                )

                duplicate_check_available = False

        # ---------------------------------
        # 3. CALCULATE PRIORITY BY COUNT ONLY
        # ---------------------------------

        final_priority = calculate_final_priority(total_reports)

        return jsonify({
            "message": "AI analysis completed successfully.",
            "category": category,
            "count_priority": final_priority,
            "priority": final_priority,
            "total_reports": total_reports,
            "is_duplicate": is_duplicate,
            "main_issue_id": main_issue_id,
            "main_report_id": main_report_id,
            "duplicate_message": duplicate_message,
            "duplicate_check_available": duplicate_check_available
        }), 200

    except Exception as e:

        print("Report analysis endpoint error:", e)

        return jsonify({
            "message": "Unable to analyze the report."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# =====================================
# POST: SUBMIT A NEW CIVIC PROBLEM
# WITH AI DUPLICATE DETECTION
# =====================================

@report_bp.route("/reports", methods=["POST"])
def submit_report():

    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "message": "Please log in before submitting a report."
        }), 401

    connection = None
    cursor = None
    saved_file_path = None

    try:

        connection = get_db_connection()
        cursor = connection.cursor()

        role = get_user_role(cursor, user_id)

        if not role:
            return jsonify({
                "message": "User account not found."
            }), 404

        if str(role).strip() not in ALLOWED_REPORT_ROLES:
            return jsonify({
                "message": "Government users cannot submit reports."
            }), 403

        data = request.get_json(silent=True) or {}

        title = str(data.get("title") or "").strip()
        description = str(data.get("description") or "").strip()
        location = str(data.get("location") or "").strip()

        if not title or not description or not location:
            return jsonify({
                "message": "Please provide the problem title, description and location."
            }), 400

        if len(title) > 150:
            return jsonify({
                "message": "Problem title must not exceed 150 characters."
            }), 400

        # =====================================
        # 1. AI CATEGORY ANALYSIS
        # =====================================

        try:

            ai_result = analyze_civic_report(
                title,
                description
            )

            if not isinstance(ai_result, dict):
                raise ValueError("Invalid AI response format.")

            ai_category = str(
                ai_result.get("category") or ""
            ).strip().lower()

            category = ALLOWED_AI_CATEGORIES.get(ai_category)

            if not category:
                raise ValueError("AI returned an invalid category.")

        except Exception as ai_error:

            connection.rollback()

            print("AI report analysis error:", ai_error)

            return jsonify({
                "message": (
                    "AI analysis is temporarily unavailable. "
                    "Your report was not submitted. Please try again."
                )
            }), 503

        # =====================================
        # 2. EXTRACT REQUIRED SKILLS FOR ACADEMIA MATCHING
        # =====================================

        required_skills = []

        try:

            skill_result = extract_report_skills(
                title,
                description
            )

            if isinstance(skill_result, dict):
                required_skills = skill_result.get("required_skills", [])

            if not isinstance(required_skills, list):
                required_skills = []

        except Exception as skill_error:

            print("Report skill extraction error:", skill_error)
            required_skills = []

        # =====================================
        # 3. OPTIONAL IMAGE UPLOAD
        # =====================================

        photo_data = str(data.get("photo") or "").strip()
        image_path = None
        image_bytes = None

        if photo_data:

            if "," not in photo_data:
                return jsonify({
                    "message": "Invalid image data."
                }), 400

            image_header, encoded_image = photo_data.split(",", 1)

            if image_header not in [
                "data:image/jpeg;base64",
                "data:image/jpg;base64",
                "data:image/png;base64"
            ]:
                return jsonify({
                    "message": "Only JPG, JPEG or PNG images are allowed."
                }), 400

            try:

                image_bytes = base64.b64decode(
                    encoded_image,
                    validate=True
                )

            except (ValueError, binascii.Error):

                return jsonify({
                    "message": "Invalid uploaded photo."
                }), 400

            if not image_bytes:
                return jsonify({
                    "message": "Uploaded image is empty."
                }), 400

            if len(image_bytes) > MAX_IMAGE_SIZE:
                return jsonify({
                    "message": "Photo size should not exceed 3 MB."
                }), 400

            os.makedirs(UPLOAD_FOLDER, exist_ok=True)

            filename = str(uuid.uuid4()) + ".jpg"

            saved_file_path = os.path.join(
                UPLOAD_FOLDER,
                filename
            )

            image_path = "static/uploads/reports/" + filename

        # =====================================
        # 4. AI DUPLICATE DETECTION
        # =====================================

        duplicate_result = {
            "is_duplicate": False,
            "main_issue_id": None,
            "reason": ""
        }

        try:

            duplicate_result = find_matching_report(
                cursor,
                title,
                description,
                location,
                category
            )

        except Exception as duplicate_error:

            print("Duplicate detection error:", duplicate_error)

            duplicate_result = {
                "is_duplicate": False,
                "main_issue_id": None,
                "reason": "Duplicate verification was unavailable."
            }

        # =====================================
        # 5. GENERATE ORIGINAL REPORT ID
        # =====================================

        report_id = generate_report_id(cursor, category)

        cursor.execute("""
            INSERT INTO civic_issues
            (
                user_id,
                title,
                description,
                required_skills,
                category,
                location,
                image_path,
                priority,
                status,
                report_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            user_id,
            title,
            description,
            json.dumps(required_skills, ensure_ascii=False),
            category,
            location,
            image_path,
            "Low",
            "Pending",
            report_id
        ))

        issue_id = cursor.lastrowid

        # =====================================
        # 6. SAVE IMAGE
        # =====================================

        if photo_data:

            with open(saved_file_path, "wb") as image_file:
                image_file.write(image_bytes)

            cursor.execute("""
                INSERT INTO issue_images
                (
                    issue_id,
                    image_path
                )
                VALUES (%s, %s)
            """, (issue_id, image_path))

        save_stage_update(
            cursor,
            issue_id,
            user_id,
            1,
            "Report submitted."
        )

        # =====================================
        # 7. LINK DUPLICATE TO MAIN REPORT
        # =====================================

        is_duplicate = False
        main_issue_id = issue_id
        main_report_id = report_id
        total_reports = 1
        final_priority = calculate_final_priority(1)

        if duplicate_result.get("is_duplicate"):

            matched_main_id = duplicate_result.get("main_issue_id")

            cursor.execute("""
                SELECT issue_id, report_id
                FROM civic_issues
                WHERE issue_id = %s
                FOR UPDATE
            """, (matched_main_id,))

            main_report = cursor.fetchone()

            if main_report and int(main_report[0]) != int(issue_id):

                main_issue_id = int(main_report[0])
                main_report_id = main_report[1]

                cursor.execute("""
                    INSERT INTO issue_report_links
                    (
                        original_issue_id,
                        main_issue_id
                    )
                    VALUES (%s, %s)
                """, (
                    issue_id,
                    main_issue_id
                ))

                is_duplicate = True

                total_reports, final_priority = update_main_report_priority(
                    cursor,
                    main_issue_id
                )

                cursor.execute("""
                    UPDATE civic_issues
                    SET priority = %s
                    WHERE issue_id = %s
                """, (final_priority, issue_id))

        if not is_duplicate:

            final_priority = calculate_final_priority(1)

            cursor.execute("""
                UPDATE civic_issues
                SET priority = %s
                WHERE issue_id = %s
            """, (final_priority, issue_id))

        connection.commit()

        if is_duplicate:

            return jsonify({
                "message": "Your report was submitted and linked to an existing report.",
                "issue_id": issue_id,
                "report_id": report_id,
                "title": title,
                "category": category,
                "priority": final_priority,
                "status": "Pending",
                "stage": 1,
                "progress": get_stage_progress(1),
                "is_duplicate": True,
                "main_issue_id": main_issue_id,
                "main_report_id": main_report_id,
                "duplicate_message": (
                    "Already reported – linked to " + str(main_report_id)
                ),
                "total_reports": total_reports
            }), 201

        return jsonify({
            "message": "Report submitted successfully!",
            "issue_id": issue_id,
            "report_id": report_id,
            "title": title,
            "category": category,
            "priority": final_priority,
            "status": "Pending",
            "stage": 1,
            "progress": get_stage_progress(1),
            "is_duplicate": False,
            "main_issue_id": issue_id,
            "main_report_id": report_id,
            "total_reports": 1
        }), 201

    except Exception as e:

        if connection:
            connection.rollback()

        if saved_file_path and os.path.exists(saved_file_path):
            os.remove(saved_file_path)

        print("Report submission error:", e)

        return jsonify({
            "message": "Unable to submit your report. Please try again."
        }), 500

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()
