from flask import Flask
from email_service import configure_mail, send_otp_email

app = Flask(__name__)

configure_mail(app)

with app.app_context():
    receiver_email = input("Enter your email address: ")
    otp = "123456"

    try:
        send_otp_email(receiver_email, otp)
        print("OTP email sent successfully!")

    except Exception as e:
        print("Email sending failed!")
        print(e)