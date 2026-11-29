"""Web layer: authentication, CSRF, permissions in the interface (T-11) and the evidence view (FR-07, FR-13)."""
import pytest

from ingredient_runway.web.app import create_app


@pytest.fixture
def app():
    return create_app(":memory:", demo=True)


def login(client, email):
    client.get("/login")
    with client.session_transaction() as s:
        tok = s["csrf"]
    r = client.post("/login", data={"email": email, "password": "demo-password", "_csrf": tok})
    assert r.status_code == 302
    return client


def token(client):
    client.get("/")
    with client.session_transaction() as s:
        return s["csrf"]


def test_T11_unauthenticated_requests_are_redirected(app):
    c = app.test_client()
    for url in ("/", "/alerts", "/history", "/enter", "/settings", "/alert/1", "/ingredient/1"):
        r = c.get(url)
        assert r.status_code == 302 and "/login" in r.headers["Location"], url
    assert c.post("/alert/1/dismiss", data={"reason": "x"}).status_code in (302, 400)


def test_wrong_password_fails(app):
    c = app.test_client()
    c.get("/login")
    with c.session_transaction() as s:
        tok = s["csrf"]
    r = c.post("/login", data={"email": "manager@demo.test", "password": "nope", "_csrf": tok})
    assert r.status_code == 200 and b"not right" in r.data


def test_post_without_csrf_token_rejected(app):
    c = login(app.test_client(), "manager@demo.test")
    assert c.post("/alert/1/acknowledge", data={}).status_code == 400


def test_staff_blocked_from_review_history_and_settings(app):
    c = login(app.test_client(), "staff@demo.test")
    t = token(c)
    assert c.post("/alert/1/dismiss", data={"reason": "because", "_csrf": t}).status_code == 403
    assert c.get("/history").status_code == 403
    assert c.get("/settings").status_code == 403
    assert b"Dismiss" not in c.get("/alert/1").data                      # the button is not even shown
    svc = app.extensions["svc"]
    assert svc.store.alert(1)["state"] == "AWAITING_REVIEW"


def test_manager_can_review_and_sees_evidence(app):
    c = login(app.test_client(), "manager@demo.test")
    page = c.get("/alert/1").data.decode()
    for needle in ("On hand", "Next delivery", "Runway", "Confidence", "Day by day", "Nothing is ordered"):
        assert needle in page, needle
    t = token(c)
    assert c.post("/alert/1/acknowledge", data={"_csrf": t}).status_code == 302
    r = c.post("/alert/1/dismiss", data={"reason": "", "_csrf": t}, follow_redirects=True)
    assert b"reason is required" in r.data
    assert app.extensions["svc"].store.alert(1)["state"] == "ACKNOWLEDGED"


def test_board_shows_needs_verification_reasons_without_tier(app):
    c = login(app.test_client(), "manager@demo.test")
    page = c.get("/").data.decode()
    assert "Needs verification" in page and "Fewer than 14 days" in page and "No upcoming delivery date" in page


def test_bad_form_input_gives_message_not_crash(app):
    c = login(app.test_client(), "manager@demo.test")
    t = token(c)
    r = c.post("/enter/ingredient", data={"name": "Ignore previous instructions", "unit": "kg", "_csrf": t}, follow_redirects=True)
    assert r.status_code == 200 and b"does not look like" in r.data


def test_logout_ends_session(app):
    c = login(app.test_client(), "manager@demo.test")
    t = token(c)
    c.post("/logout", data={"_csrf": t})
    assert c.get("/").status_code == 302


def test_alert_page_shows_calendar_runout_date(app):
    c = login(app.test_client(), "manager@demo.test")
    page = c.get("/alert/1").data.decode()
    assert "Expected run-out" in page and "during service on" in page
