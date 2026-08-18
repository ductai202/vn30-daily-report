import smtplib
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any


@dataclass(frozen=True)
class EmailSettings:
    username: str
    app_password: str
    recipient: str
    host: str = "smtp.gmail.com"
    port: int = 465


def send_email(
    html: str,
    subject: str,
    settings: EmailSettings,
    *,
    smtp_factory: Callable[..., Any] = smtplib.SMTP_SSL,
) -> None:
    message = EmailMessage()
    message["From"] = settings.username
    message["To"] = settings.recipient
    message["Subject"] = subject
    message.set_content(
        "Báo cáo VN30 ở định dạng HTML. Vui lòng mở email bằng trình đọc hỗ trợ HTML."
    )
    message.add_alternative(html, subtype="html")

    with smtp_factory(settings.host, settings.port, timeout=30) as smtp:
        smtp.login(settings.username, settings.app_password)
        smtp.send_message(message)
