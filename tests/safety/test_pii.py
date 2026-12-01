from application.safety.pii import scrub_for_logging


def test_redacts_an_email() -> None:
    assert (
        scrub_for_logging("mail ada@example.com today") == "mail [EMAIL_REDACTED] today"
    )


def test_redacts_a_phone_number() -> None:
    assert scrub_for_logging("call +1 415 555 2671 now") == "call [PHONE_REDACTED] now"


def test_leaves_a_short_number() -> None:
    assert scrub_for_logging("code 12345678") == "code 12345678"


def test_redacts_prefixed_keys() -> None:
    text = "sk-abcdefghijklmnop AKIAAAAAAAAAAAAAAAAA AIzaabcdefghijklmnop"

    assert scrub_for_logging(text) == ("[KEY_REDACTED] [KEY_REDACTED] [KEY_REDACTED]")


def test_redacts_a_long_base64_token() -> None:
    token = "a" * 32

    assert scrub_for_logging(f"token {token} end") == "token [KEY_REDACTED] end"


def test_leaves_a_shorter_token() -> None:
    assert scrub_for_logging("a" * 31) == "a" * 31


def test_redacts_a_long_digit_string_as_a_key() -> None:
    assert scrub_for_logging("9" * 32) == "[KEY_REDACTED]"


def test_redacts_each_kind_in_one_line() -> None:
    text = "ada@example.com +14155552671 sk-abcdefghijklmnop"

    assert scrub_for_logging(text) == (
        "[EMAIL_REDACTED] [PHONE_REDACTED] [KEY_REDACTED]"
    )
