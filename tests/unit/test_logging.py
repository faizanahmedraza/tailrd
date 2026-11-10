import logging

from tailrd.logging_setup import redact, setup_logging


def test_redacts_email_and_phone() -> None:
    out = redact("mail max.mustermann@example.com or call +49 170 1234567 now")
    assert "example.com" not in out
    assert "1234567" not in out
    assert "[email]" in out and "[phone]" in out


def test_long_text_is_truncated() -> None:
    assert "chars omitted" in redact("x" * 1000)


def test_non_ascii_logging_does_not_crash(tmp_path, capfd) -> None:  # type: ignore[no-untyped-def]
    setup_logging("INFO", tmp_path)
    logging.getLogger("tailrd.test").info("Grüße → München")
    logging.shutdown()
    assert (tmp_path / "tailrd.log").read_text(encoding="utf-8").count("München") == 1
