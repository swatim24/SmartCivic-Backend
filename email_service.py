import os
from flask_mail import Mail, Message
from dotenv import load_dotenv

load_dotenv()

mail = Mail()

def configure_mail(app):
    app.config["MAIL_SERVER"] = "smtp.gmail.com"
    app.config["MAIL_PORT"] = 587
    app.config["MAIL_USE_TLS"] = True
    app.config["MAIL_USERNAME"] = os.getenv("GMAIL_EMAIL")
    app.config["MAIL_PASSWORD"] = os.getenv("GMAIL_APP_PASSWORD")
    app.config["MAIL_DEFAULT_SENDER"] = os.getenv("GMAIL_EMAIL")

    mail.init_app(app)


def send_otp_email(receiver_email, otp):
    message = Message(
        subject="Smart Civic - Email Verification OTP",
        recipients=[receiver_email],
        body=f"""
Hello,

Your Smart Civic verification OTP is: {otp}

This OTP is valid for 5 minutes.

Please do not share this OTP with anyone.

Thank you,
Smart Civic Team
"""
    )

    mail.send(message)