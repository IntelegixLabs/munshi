"""Property test for password hashing (requirement 4.3)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from app.security import hash_password, verify_password

# Feature: munshi-app, Property 4: Password hashing round trip
# **Validates: Requirements 4.3**

# Any text that can be encoded as UTF-8 (lone surrogates cannot be). Argon2 is slow on
# purpose, so keep passwords short; the length does not change what is being tested.
_passwords = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",)),
    max_size=40,
)


@settings(max_examples=100, deadline=None)
@given(password=_passwords, other=_passwords)
def test_property_4_password_hashing_round_trip(password: str, other: str) -> None:
    # Feature: munshi-app, Property 4: Password hashing round trip
    first = hash_password(password)
    second = hash_password(password)

    # The stored hash is not the password.
    assert first != password
    # The right password verifies.
    assert verify_password(first, password) is True
    # Hashing the same password twice gives different hashes (fresh salt), and both verify.
    assert first != second
    assert verify_password(second, password) is True
    # Any different password fails.
    if other != password:
        assert verify_password(first, other) is False
