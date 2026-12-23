"""10J: typed employer domains - zoho.com is a real employer; .jobs careers sites are pointed to the main domain."""
from app.saas import contacts


def test_zoho_is_allowed_when_typed_as_the_company():
    assert contacts.unusable("zoho.com", typed=True) is None
    assert contacts.unusable("zoho.com") is not None          # still a personal mail provider when seen in an inbox
    assert contacts.unusable("gmail.com", typed=True) is not None


def test_careers_site_points_to_the_main_domain():
    msg = contacts.unusable("amazon.jobs", typed=True)
    assert msg and "amazon.com" in msg
    assert contacts.unusable("amazon.com", typed=True) is None
    assert contacts.normalize_domain("https://www.zoho.com/") == "zoho.com"
