"""WhatsApp hand-off: Egyptian number conversion, message and link (nothing is sent by the program)."""
from urllib.parse import unquote

from valor.arabic import whatsapp_number
from valor.whatsapp import build_message, chat_url


def run():
    ok = {"01001234567": "201001234567", "٠١٠٠١٢٣٤٥٦٧": "201001234567", "0100 123 4567": "201001234567",
          "+20 100 123 4567": "201001234567", "0020 100 123 4567": "201001234567", "201001234567": "201001234567",
          "1001234567": "201001234567", "01234567890": "201234567890", "01112223334": "201112223334",
          "01511111111": "201511111111", "+971 50 123 4567": "971501234567"}
    for raw, want in ok.items():
        assert whatsapp_number(raw) == want, raw
    for bad in ("", "abc", "123", "0225740000", "01911111111", "0100123456", "010012345678"):
        try:
            whatsapp_number(bad); raise AssertionError(bad)
        except ValueError as e:
            assert str(e)
    msg = build_message("VALOR", "منى", "S-00012")
    assert "منى" in msg and "S-00012" in msg and "VALOR" in msg and msg.count("\n") <= 2 and len(msg) < 140
    assert "أهلاً بك" in build_message("VALOR", "", "S-1")
    url = chat_url("201001234567", msg)
    assert url.startswith("https://web.whatsapp.com/send?phone=201001234567&text=") and unquote(url.split("text=")[1]) == msg
    assert " " not in url and "\n" not in url
    print("whatsapp tests passed")


if __name__ == "__main__":
    run()
