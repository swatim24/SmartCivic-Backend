
import requests

url = "http://127.0.0.1:5000/verify-otp"

email = input("Enter your email address: ")
otp = input("Enter the OTP received in your email: ")

response = requests.post(
    url,
    json={
        "email": email,
        "otp": otp
    }
)

print("Status Code:", response.status_code)
print("Response:", response.json())
