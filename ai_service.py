
import os
import json
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")

client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None


# =========================================
# COMMON AI JSON FUNCTION
# =========================================

def get_ai_json(prompt):
    """
    Send a prompt to Groq and safely return JSON.
    """

    if not client:
        raise ValueError("GROQ_API_KEY is not configured.")

    response = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {
                "role": "user",
                "content": prompt
            }
        ],
        temperature=0
    )

    result = response.choices[0].message.content

    if not result:
        raise ValueError("AI returned an empty response.")

    result = result.strip()

    # Handle JSON enclosed in Markdown code blocks.
    if result.startswith("```"):
        result = result.replace("```json", "", 1)
        result = result.replace("```", "").strip()

    return json.loads(result)


# =========================================
# AI CIVIC REPORT ANALYSIS
# =========================================

def analyze_civic_report(title, description):

    prompt = f"""
    Analyze the following civic problem report.

    Title: {title}
    Description: {description}

    Identify:
    1. Category
    2. Priority (High, Medium, Low)

    Priority must depend on severity, urgency,
    safety risk and public impact.

    Do not assign High priority only because of
    the report category.

    Allowed categories:
    Road, Electricity, Water, Waste Management,
    Streetlight, Drainage, Public Safety, Environment, Other.

    Return only valid JSON in this format:
    {{
        "category": "Road",
        "priority": "High"
    }}
    """

    result = get_ai_json(prompt)

    allowed_categories = [
        "Road",
        "Electricity",
        "Water",
        "Waste Management",
        "Streetlight",
        "Drainage",
        "Public Safety",
        "Environment",
        "Other"
    ]

    category = result.get("category", "Other")
    priority = result.get("priority", "Medium")

    if category not in allowed_categories:
        category = "Other"

    if priority not in ["High", "Medium", "Low"]:
        priority = "Medium"

    return {
        "category": category,
        "priority": priority
    }


# =========================================
# AI REPORT SKILL EXTRACTION
# =========================================

def extract_report_skills(title, description):
    """
    Extract technical skills, knowledge areas and
    expertise required to solve a civic problem.

    Returns:
    {
        "required_skills": [
            "Civil Engineering",
            "Road Construction",
            "Structural Analysis"
        ]
    }
    """

    prompt = f"""
    You are an AI system that identifies technical
    skills and knowledge required to solve civic problems.

    Analyze this civic report:

    Title: {title}
    Description: {description}

    Identify the technical skills, professional knowledge,
    academic subjects and expertise that could genuinely
    help investigate or solve this problem.

    Rules:

    1. Extract only relevant skills.
    2. Consider engineering, science, technology,
       environmental studies, public safety and other
       relevant academic fields.
    3. Use clear and commonly understandable skill names.
    4. Avoid generic terms such as communication,
       teamwork and leadership.
    5. Do not invent unrelated skills.
    6. Return a maximum of 12 skills.
    7. If no specific technical skills can be identified,
       return an empty list.

    Return ONLY valid JSON:

    {{
        "required_skills": [
            "Civil Engineering",
            "Road Construction",
            "Structural Analysis"
        ]
    }}
    """

    result = get_ai_json(prompt)

    required_skills = result.get("required_skills", [])

    if not isinstance(required_skills, list):
        required_skills = []

    cleaned_skills = []
    seen_skills = set()

    for skill in required_skills:

        if not isinstance(skill, str):
            continue

        skill = skill.strip()

        if not skill:
            continue

        normalized = skill.lower()

        if normalized not in seen_skills:
            seen_skills.add(normalized)
            cleaned_skills.append(skill)

    return {
        "required_skills": cleaned_skills[:12]
    }


# =========================================
# AI DUPLICATE REPORT DETECTION
# =========================================

def detect_duplicate_civic_report(
    new_title,
    new_description,
    new_location,
    existing_reports
):
    """
    Detect whether a new civic report describes
    the same real-world problem at the same location.

    Returns:
    {
        "is_duplicate": true/false,
        "main_issue_id": existing issue ID or null,
        "reason": explanation
    }
    """

    if not existing_reports:
        return {
            "is_duplicate": False,
            "main_issue_id": None,
            "reason": "No existing reports to compare."
        }

    if not client:
        raise ValueError("GROQ_API_KEY is not configured.")

    reports_for_comparison = []

    for report in existing_reports:
        reports_for_comparison.append({
            "issue_id": report.get("issue_id"),
            "title": report.get("title", ""),
            "description": report.get("description", ""),
            "location": report.get("location", ""),
            "category": report.get("category", "")
        })

    prompt = f"""
    You are an AI system for detecting duplicate civic problem reports.

    Compare the NEW REPORT with the EXISTING REPORTS.

    NEW REPORT:
    Title: {new_title}
    Description: {new_description}
    Location: {new_location}

    EXISTING REPORTS:
    {json.dumps(reports_for_comparison, ensure_ascii=False)}

    IMPORTANT RULES:

    1. Mark a report as duplicate only when it describes
       the same real-world problem at the same location.

    2. Similar category alone does NOT mean duplicate.

    3. Different problems at the same location must remain separate.

    4. The same type of problem at different locations
       must remain separate.

    5. Different wording for the same actual problem
       can be considered duplicate.

    6. If multiple reports match, select the earliest
       main report.

    7. Never select a report that is itself a duplicate
       when a main report is available.

    8. If uncertain, return is_duplicate as false.

    Return ONLY valid JSON in this format:

    {{
        "is_duplicate": true,
        "main_issue_id": 123,
        "reason": "Both reports describe the same damaged road at the same location."
    }}

    If there is no duplicate, return:

    {{
        "is_duplicate": false,
        "main_issue_id": null,
        "reason": "The reports describe different problems or locations."
    }}
    """

    result = get_ai_json(prompt)

    is_duplicate = result.get("is_duplicate") is True
    main_issue_id = result.get("main_issue_id")

    if not is_duplicate or not main_issue_id:
        return {
            "is_duplicate": False,
            "main_issue_id": None,
            "reason": result.get("reason", "")
        }

    valid_issue_ids = {
        report.get("issue_id")
        for report in existing_reports
    }

    try:
        main_issue_id = int(main_issue_id)
    except (TypeError, ValueError):
        return {
            "is_duplicate": False,
            "main_issue_id": None,
            "reason": "AI returned an invalid report ID."
        }

    if main_issue_id not in valid_issue_ids:
        return {
            "is_duplicate": False,
            "main_issue_id": None,
            "reason": "AI selected an unknown report ID."
        }

    return {
        "is_duplicate": True,
        "main_issue_id": main_issue_id,
        "reason": result.get("reason", "")
    }


# =========================================
# DUPLICATE REPORT PRIORITY
# =========================================

def get_duplicate_priority(report_count):
    """
    Calculate consolidated report priority based on
    the number of citizen reports.

    1-2 reports: Low
    3-5 reports: Medium
    6 or more reports: High
    """

    if report_count >= 6:
        return "High"

    if report_count >= 3:
        return "Medium"

    return "Low"


# =========================================
# PROFILE VALUE HELPER
# =========================================

def _profile_value(value):
    """
    Convert profile values into readable text.
    Supports strings, lists and other simple values.
    """

    if isinstance(value, list):
        return ", ".join(
            str(item).strip()
            for item in value
            if item and str(item).strip()
        )

    if value is None:
        return ""

    return str(value).strip()


# =========================================
# ACADEMIA REPORT MATCHING AND RANKING
# =========================================

def rank_reports_for_academia(profile, reports):
    """
    Match civic reports against an Academia user's profile.

    Profile fields:
    - Skills
    - Expertise
    - Department
    - Area of Interest
    - Research Interest

    All reports remain visible.

    Reports are sorted by match score, highest first.
    """

    if not reports:
        return []

    profile = profile or {}

    user_profile = {
        "skills": _profile_value(profile.get("skills")),
        "expertise": _profile_value(profile.get("expertise")),
        "department": _profile_value(profile.get("department")),
        "area_of_interest": _profile_value(
            profile.get("area_of_interest")
        ),
        "research_interest": _profile_value(
            profile.get("research_interest")
        )
    }

    # Check whether the profile contains useful information.
    has_profile_data = any(user_profile.values())

    ranked_reports = []

    for report in reports:

        report_copy = dict(report)

        if not has_profile_data:
            report_copy.update({
                "match_score": 0,
                "is_recommended": False,
                "match_reason": "Complete your academic profile to receive relevant recommendations."
            })

            ranked_reports.append(report_copy)
            continue

        required_skills = report.get("required_skills", [])

        if isinstance(required_skills, str):
            try:
                required_skills = json.loads(required_skills)
            except (TypeError, ValueError):
                required_skills = []

        if not isinstance(required_skills, list):
            required_skills = []

        report_information = {
            "title": report.get("title", ""),
            "description": report.get("description", ""),
            "category": report.get("category", ""),
            "required_skills": required_skills
        }

        prompt = f"""
        You are an AI-based academic and technical skill
        matching system for a civic problem-solving platform.

        ACADEMIA USER PROFILE:

        {json.dumps(user_profile, ensure_ascii=False)}

        CIVIC REPORT:

        {json.dumps(report_information, ensure_ascii=False)}

        Evaluate how useful this user's academic knowledge,
        skills and expertise would be for investigating,
        developing or solving this civic problem.

        Consider all five profile fields:

        1. Skills
        2. Expertise
        3. Department
        4. Area of Interest
        5. Research Interest

        MATCHING RULES:

        - Give higher scores for direct technical skill matches.
        - Consider relevant department knowledge.
        - Consider academic and research interests.
        - A related skill may be useful even if its wording differs.
        - Do not give a high score based only on a broad department name.
        - Do not consider unrelated skills a meaningful match.
        - A score of 0 means no meaningful connection.
        - A score of 100 means an excellent direct match.

        Return ONLY valid JSON:

        {{
            "match_score": 85,
            "match_reason": "The user's civil engineering skills are relevant to road damage analysis.",
            "is_recommended": true
        }}
        """

        result = get_ai_json(prompt)

        try:
            match_score = int(result.get("match_score", 0))
        except (TypeError, ValueError):
            match_score = 0

        match_score = max(0, min(100, match_score))

        is_recommended = (
            result.get("is_recommended") is True
            and match_score > 0
        )

        report_copy.update({
            "match_score": match_score,
            "is_recommended": is_recommended,
            "match_reason": str(
                result.get("match_reason", "")
            )
        })

        ranked_reports.append(report_copy)

    # Highest matching score appears first.
    ranked_reports.sort(
        key=lambda item: item.get("match_score", 0),
        reverse=True
    )

    return ranked_reports


# =========================================
# EXISTING SKILL RECOMMENDATION FUNCTION
# =========================================

def recommend_reports_for_skills(
    skills,
    expertise,
    reports
):
    """
    Existing recommendation function retained
    for backward compatibility.
    """

    if not skills and not expertise:
        return []

    if not reports:
        return []

    if not client:
        raise ValueError("GROQ_API_KEY is not configured.")

    skill_text = ", ".join(skills) if isinstance(
        skills, list
    ) else str(skills or "")

    expertise_text = ", ".join(expertise) if isinstance(
        expertise, list
    ) else str(expertise or "")

    user_skills = f"""
    Skills: {skill_text}
    Expertise: {expertise_text}
    """

    recommendations = []

    for report in reports:

        title = report.get("title", "")
        description = report.get("description", "")
        category = report.get("category", "")

        report_text = f"""
        Title: {title}
        Description: {description}
        Category: {category}
        """

        prompt = f"""
        You are matching civic problems with a user's skills.

        User profile:
        {user_skills}

        Civic report:
        {report_text}

        Decide whether the user's skills or expertise
        are genuinely useful for solving this problem.

        Return only valid JSON:
        {{
            "match": true,
            "reason": "Short explanation"
        }}

        Set match to false if there is no meaningful match.
        """

        result = get_ai_json(prompt)

        if result.get("match") is True:
            recommendations.append({
                **report,
                "match_reason": result.get("reason", "")
            })

    return recommendations
