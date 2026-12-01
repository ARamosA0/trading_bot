from app.main import can_define_profile


def test_define_is_limited_to_configured_chats():
    assert can_define_profile(123, (123, 456))
    assert not can_define_profile(789, (123, 456))
    assert not can_define_profile(None, (123, 456))


def test_define_is_closed_when_no_chats_are_configured():
    assert not can_define_profile(123, ())
