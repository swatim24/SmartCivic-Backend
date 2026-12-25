
from msg91_service import send_sms_otp

phone = input("Enter your mobile number with country code (91): ")

success, message = send_sms_otp(phone)

if success:
    print("MSG91 accepted the OTP request!")
    print("Request ID:", message)
else:
    print("OTP request failed.")
    print("Reason:", message)
