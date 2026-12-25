
import requests
from getpass import getpass

print("===== SMART CIVIC LOGIN API TEST =====")

identifier = input("Enter your registered email: ").strip()
password = getpass("Enter your registered password: ")

try:
    response = requests.post(
        "http://127.0.0.1:5000/login",
        json={
            "identifier": identifier,
            "password": password
        },
        timeout=15
    )

    print("\nHTTP Status:", response.status_code)
    print("Server Response:", response.json())

except requests.RequestException as error:
    print("Could not connect to Flask:", error)

except ValueError:
    print("Flask returned an invalid response.")
