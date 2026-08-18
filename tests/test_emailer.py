from email.message import EmailMessage

from vn30_report.emailer import EmailSettings, send_email


def test_send_email_authenticates_and_sends_html_message() -> None:
    calls: dict[str, object] = {}

    class Smtp:
        def __init__(self, host: str, port: int, timeout: int):
            calls["connection"] = (host, port, timeout)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def login(self, username: str, password: str) -> None:
            calls["login"] = (username, password)

        def send_message(self, message: EmailMessage) -> None:
            calls["message"] = message

    settings = EmailSettings("sender@gmail.com", "app-password", "reader@gmail.com")
    send_email("<h1>Báo cáo</h1>", "Báo cáo VN30", settings, smtp_factory=Smtp)

    message = calls["message"]
    assert calls["connection"] == ("smtp.gmail.com", 465, 30)
    assert calls["login"] == ("sender@gmail.com", "app-password")
    assert message["To"] == "reader@gmail.com"
    assert message.get_body(preferencelist=("html",)).get_content_type() == "text/html"
