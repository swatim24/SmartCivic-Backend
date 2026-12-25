
from db import get_db_connection
from werkzeug.security import check_password_hash
from getpass import getpass

print("===== SMART CIVIC EMAIL LOGIN TEST =====")

email = input("Enter your registered email address: ").strip().lower()
password = getpass("Enter your registered password: ")

connection = None
cursor = None

try:
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    cursor.execute(
        """
        SELECT user_id, email, password, full_name, role
        FROM users
        WHERE LOWER(email) = %s
        """,
        (email,)
    )

    user = cursor.fetchone()

    if not user:
        print("\nRESULT: EMAIL NOT FOUND IN DATABASE.")

    elif check_password_hash(user["password"], password):
        print("\nRESULT: EMAIL AND PASSWORD MATCH!")
        print("User ID:", user["user_id"])
        print("Name:", user["full_name"])
        print("Role:", user["role"])

    else:
        print("\nRESULT: EMAIL FOUND, BUT PASSWORD DOES NOT MATCH.")

except Exception as error:
    print("Database test error:", error)

finally:
    if cursor:
        cursor.close()

    if connection:
        connection.close()
