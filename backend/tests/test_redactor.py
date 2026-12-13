"""Redactor (BRD Section 7, data privacy)."""

from app.ai.redactor import Redactor


def test_redacts_and_restores_all_kinds() -> None:
    r = Redactor(known_names=["Ayesha Khan"])
    text = (
        "Ayesha Khan (ayesha.khan@bank.com.pk, +92 300 1234567, 0300-7654321) said the "
        "budget is PKR 25 million or USD 90,000. Mr. Bilal Ahmed agreed. Call (051) 2345678."
    )
    redacted = r.redact(text)
    for secret in [
        "Ayesha Khan",
        "ayesha.khan@bank.com.pk",
        "+92 300 1234567",
        "0300-7654321",
        "PKR 25 million",
        "USD 90,000",
        "Bilal Ahmed",
        "(051) 2345678",
    ]:
        assert secret not in redacted, secret
    assert "[PERSON_1]" in redacted and "[EMAIL_1]" in redacted and "[AMOUNT_1]" in redacted
    assert r.restore(redacted) == text


def test_same_value_gets_same_placeholder() -> None:
    r = Redactor(["Ali Raza"])
    out = r.redact("Ali Raza met ali raza. Email a@b.co twice: a@b.co")
    assert out.count("[PERSON_1]") == 2 and out.count("[EMAIL_1]") == 2
    assert "[PERSON_2]" not in out


def test_restore_nested_structures() -> None:
    r = Redactor(["Sara Malik"])
    payload = r.redact_obj({"notes": ["Sara Malik wants Rs. 500,000"], "n": 3})
    assert payload["n"] == 3
    assert "Sara Malik" not in payload["notes"][0]
    ai_output = {"summary": f"{payload['notes'][0]} by Friday", "items": [{"who": "[PERSON_1]"}]}
    assert r.restore(ai_output) == {
        "summary": "Sara Malik wants Rs. 500,000 by Friday",
        "items": [{"who": "Sara Malik"}],
    }


def test_public_text_without_pii_unchanged() -> None:
    text = "Tender for core banking AML system, closing 15 January 2027."
    assert Redactor().redact(text) == text


def test_unknown_placeholder_left_alone() -> None:
    assert Redactor().restore("[PERSON_9] said hi") == "[PERSON_9] said hi"
