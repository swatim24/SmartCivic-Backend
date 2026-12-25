from msg91_service import verify_sms_otp

phone = "7892636867"
request_id = input("Enter the Request ID from SMS test: ")
otp = input("Enter the OTP received on your mobile: ")

success, message = verify_sms_otp(phone, request_id, otp)

if success:
    print("SUCCESS:", message)
else:
    print("FAILED:", message)