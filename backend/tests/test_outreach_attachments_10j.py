"""10J: a résumé (PDF/DOCX) attached to a referral email. Fake Gmail only."""
from tests.test_saas_gmail import env as gmail_env  # noqa: F401
from tests.test_saas_inbox import connected_user, g  # noqa: F401
from tests.test_saas_outreach import approve, fake_send, new_draft, send, sending  # noqa: F401

PDF = b"%PDF-1.4\n% test resume\n" + b"0" * 2000


def up(c, d, name="Resume.pdf", data=PDF, ctype="application/pdf"):
    return c.post(f"/me/outreach/drafts/{d['id']}/attachment", files={"file": (name, data, ctype)})


def test_attached_pdf_goes_out_with_the_email(gmail_env, g, fake_send):  # noqa: F811
    u, c = connected_user(gmail_env)
    sending()
    d = up(c, new_draft(c)).json()
    assert d["attachment"] == {"name": "Resume.pdf", "size": len(PDF)}
    a = approve(c, d)
    assert send(c, a).json()["status"] == "sent"
    parts = [p for p in fake_send.mail().walk() if p.get_filename()]
    assert parts[0].get_filename() == "Resume.pdf" and parts[0].get_payload(decode=True) == PDF


def test_changing_the_file_cancels_the_approval(gmail_env, g, fake_send):  # noqa: F811
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    up(c, a)
    r = send(c, a)
    assert r.status_code == 409 and not fake_send.calls


def test_only_real_small_pdf_or_docx(gmail_env, g):  # noqa: F811
    u, c = connected_user(gmail_env)
    d = new_draft(c)
    assert up(c, d, "x.exe", b"MZ", "application/octet-stream").status_code == 422
    assert up(c, d, "fake.pdf", b"not a pdf", "application/pdf").status_code == 422
    assert up(c, d, "big.pdf", b"%PDF-" + b"0" * (4 * 1024 * 1024)).status_code == 413
    assert up(c, d, "../../evil name?.pdf").json()["attachment"]["name"] == "evil name_.pdf"


def test_remove_and_never_in_the_list_payload(gmail_env, g):  # noqa: F811
    u, c = connected_user(gmail_env)
    d = up(c, new_draft(c)).json()
    assert "test resume" not in c.get("/me/outreach").text
    assert c.delete(f"/me/outreach/drafts/{d['id']}/attachment").json()["attachment"] is None


def test_attaching_swaps_the_resume_sentence(gmail_env, g):  # noqa: F811
    u, c = connected_user(gmail_env)
    d = new_draft(c, body="Hi,\nI'd be happy to share my resume. Thank you.")
    assert "I've attached my resume for reference." in up(c, d).json()["body"]
    assert "I'd be happy to share my resume." in c.delete(f"/me/outreach/drafts/{d['id']}/attachment").json()["body"]
