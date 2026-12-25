from otp_service import generate_otp, save_otp, verify_otp

identifier = input("Enter your email address: ")

otp = generate_otp()

try:
    save_otp(identifier, otp)

    print("OTP saved successfully!")
    print("Generated OTP:", otp)

    entered_otp = input("Enter the OTP: ")

    success, message = verify_otp(identifier, entered_otp)

    print(message)

except Exception as e:
    print("Error:", e)