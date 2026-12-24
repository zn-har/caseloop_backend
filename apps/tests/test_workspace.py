import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg
import pytest
import requests
from fastapi.testclient import TestClient
from moto import mock_aws

from caseloop_api.auth import auth
from caseloop_api.auth.auth import IdentitySession
from caseloop_api.integrations import storage
from caseloop_api.main import app


@pytest.fixture
def marketplace(monkeypatch):
    labels = ("client", "stranger", "lawyer", "admin", "rival", "outsider", "third", "fourth")
    accounts = {label: uuid4() for label in labels}
    owner_url = os.getenv("DATABASE_URL", "postgres://caseloop:caseloop@127.0.0.1:5432/caseloop")
    bucket = "caseloop-test-vault"
    monkeypatch.setenv("CASELOOP_STORAGE_BUCKET", bucket)
    monkeypatch.delenv("CASELOOP_STORAGE_ENDPOINT", raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with psycopg.connect(owner_url, autocommit=True) as owner, mock_aws(), TestClient(app) as browser:
        storage.storage_client.cache_clear()
        storage.storage_client().create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint":"ap-south-1"})
        for label, user_id in accounts.items():
            role = {"stranger": "client", "rival": "lawyer", "outsider": "lawyer",
                    "third": "lawyer", "fourth": "lawyer"}.get(label, label)
            owner.execute("INSERT INTO users(id,email,name,role,email_verified) VALUES(%s,%s,%s,%s,true)",
                          (user_id, f"{user_id}@example.test", label, role))

        def session(request):
            label = request.headers.get("x-fixture-account")
            if label not in accounts:
                return None
            return IdentitySession.model_validate({"user":{"id":accounts[label]}})

        monkeypatch.setattr(auth, "get_identity_session", session)

        def act(label, method, path, body=None, key=None):
            headers = {"x-fixture-account":label, "Idempotency-Key":str(key or uuid4())}
            return browser.request(method, "/v1/" + path, json=body, headers=headers)
        try:
            yield act, accounts, owner
        finally:
            ids = list(accounts.values())
            owner.execute("DELETE FROM audit_logs WHERE actor_user_id=ANY(%s)", (ids,))
            owner.execute("DELETE FROM events WHERE user_id=ANY(%s)", (ids,))
            owner.execute("DELETE FROM cases WHERE client_id=ANY(%s)", (ids,))
            owner.execute("DELETE FROM users WHERE id=ANY(%s)", (ids,))
            storage.storage_client.cache_clear()


MATTER = {"title":"Apartment lease", "description":"Please help me review a proposed residential lease.",
          "category":"Property Law","city":"Bangalore","assistanceType":"Contract Review","urgency":"medium"}
OFFER = {"scope":"Review the proposed lease and provide written comments.","fees":"3000.00","timeline":"Three days"}


def verified(owner, user_id, specialisations=("Property Law",), cities=("Bangalore",), experience=5):
    """Stands in for an admin approving the advocate; the review itself is tested below."""
    owner.execute("INSERT INTO lawyer_profiles(user_id,bar_registration,bar_council,specialisations,experience,"
                  "languages,cities,verification_status) VALUES(%s,'TEST/1','Test Council',%s,%s,%s,%s,'verified')",
                  (user_id, list(specialisations), experience, ["English"], list(cities)))


def post_matter(act, **changes):
    case = act("client", "POST", "cases", {**MATTER, **changes})
    assert case.status_code == 201, case.text
    return "cases/" + case.json()["refId"]


def ask(act, path, *advocates, note=None):
    return act("client", "POST", path + "/requests", {"advocateIds": [str(a) for a in advocates], "note": note})


def request_for(act, label, title="Apartment lease"):
    return next(r for r in act(label, "GET", "requests").json() if r["title"] == title)


def test_client_requests_a_verified_advocate_and_only_members_can_collaborate(marketplace):
    act, users, owner = marketplace
    verified(owner, users["rival"], experience=12)
    verified(owner, users["outsider"], experience=2)
    path = post_matter(act)
    assert act("lawyer","GET",path).status_code == 404
    assert act("client","GET","admin/accounts").status_code == 403
    credentials = {"barRegistration":"TEST/123","barCouncil":"Test Council","specialisation":"Property Law",
                   "city":"Bangalore","experience":3,"language":"English"}
    assert act("lawyer","PUT","verification",credentials).status_code == 409
    ticket = act("lawyer","POST","verification/proof",{"size":5}).json()
    assert requests.put(ticket["url"], data=b"proof", headers={"If-None-Match":"*"}, timeout=3).ok
    submission = act("lawyer","PUT","verification",credentials)
    assert submission.status_code == 200, submission.text
    # A submitted-but-unreviewed advocate stays out of the directory; other rows may exist in a shared dev DB.
    assert not any(person["id"] == str(users["lawyer"]) for person in act("client","GET","advocates").json())
    assert any(row["id"] == str(users["lawyer"]) for row in act("admin","GET","admin/verifications").json())
    review = "admin/verifications/" + str(users["lawyer"])
    assert act("stranger","GET",review + "/proof").status_code == 403
    assert requests.get(act("admin","GET",review+"/proof").json()["url"],timeout=3).content == b"proof"
    assert act("admin","PUT",review,{"status":"verified","note":"Registration checked."}).status_code == 200
    directory = act("client","GET","advocates?city=Bangalore&specialisation=Property%20Law").json()
    assert any(person["id"] == str(users["lawyer"]) for person in directory)
    assert not any(person["id"] == str(users["lawyer"]) for person in act("client","GET","advocates?city=Delhi").json())
    seasoned = act("client","GET","advocates?min_experience=10").json()
    assert any(p["id"] == str(users["rival"]) for p in seasoned) and not any(p["id"] == str(users["lawyer"]) for p in seasoned)

    # The client sees advocates ranked for this matter, with reasons and never a raw score or caseload count.
    ranked = act("client","GET",path+"/advocates").json()
    mine = next(p for p in ranked if p["id"] == str(users["lawyer"]))
    assert "Practises Property Law" in mine["matchReasons"] and mine["caseload"] == "light"
    assert "score" not in mine and "active_cases" not in mine and mine["requestState"] is None
    assert act("stranger","GET",path+"/advocates").status_code == 404
    assert act("lawyer","GET",path+"/advocates").status_code == 404

    sent = ask(act, path, users["lawyer"], users["rival"], note="Lease starts next month.")
    assert sent.status_code == 200, sent.text
    assert {r["state"] for r in sent.json()} == {"requested"}
    assert ask(act, path, users["lawyer"]).status_code == 200  # a retry is harmless
    assert act("client","GET",path).json()["status"] == "in_review"

    # Only the asked advocates can read the matter, and only through their inbox.
    lead = request_for(act, "lawyer")
    assert lead["description"] == MATTER["description"] and lead["clientName"] == "client"
    assert lead["note"] == "Lease starts next month."
    assert act("lawyer","GET",path).status_code == 404
    assert act("outsider","GET","requests/"+lead["id"]).status_code == 404
    assert act("outsider","POST","requests/"+lead["id"]+"/proposal",OFFER).status_code == 404
    assert any(alert["title"] == "Apartment lease" for alert in act("lawyer","GET","notifications").json()["requests"])

    rival = request_for(act, "rival")
    assert act("rival","PUT","requests/"+rival["id"],{"status":"declined","reason":"At capacity"}).status_code == 200
    assert request_for(act, "rival")["description"] is None
    declined = next(r for r in act("client","GET",path+"/requests").json() if r["advocateId"] == str(users["rival"]))
    assert declined["state"] == "declined" and declined["declineReason"] == "At capacity"
    assert ask(act, path, users["rival"]).status_code == 409  # a decline stands

    proposal = act("lawyer","POST","requests/"+lead["id"]+"/proposal",OFFER)
    assert proposal.status_code == 200, proposal.text
    assert request_for(act, "lawyer")["state"] == "proposed"
    decision = path + "/proposals/" + proposal.json()["id"]
    assert act("stranger","PUT",decision,{"status":"accepted"}).status_code == 404
    assert act("client","PUT",decision,{"status":"accepted"}).status_code == 200
    assert act("client","PUT",decision,{"status":"accepted"}).status_code == 200
    assert act("lawyer","GET",path).json()["status"] == "engaged"
    assert ask(act, path, users["outsider"]).status_code == 409
    funnel = act("admin","GET","admin/funnel").json()
    assert funnel["request_sent"] >= 1

    key = uuid4()
    for _ in range(2):
        assert act("client","POST",path+"/messages",{"body":"The updated lease is ready."},key).status_code == 200
    messages = act("lawyer","GET",path+"/messages").json()
    assert len(messages) == 1 and messages[0]["body"] == "The updated lease is ready."
    assert act("lawyer","PUT",path+"/messages/read",{"ids":[messages[0]["id"]]}).status_code == 200
    start = (datetime.now(timezone.utc)+timedelta(days=3)).isoformat()
    entry = {"kind":"task","title":"Review lease","dueAt":start,"assignedTo":str(users["stranger"])}
    assert act("lawyer","POST",path+"/calendar",entry).status_code == 422
    entry["assignedTo"] = str(users["client"])
    task = act("lawyer","POST",path+"/calendar",entry).json()
    assert act("client","PUT",path+"/calendar/"+task["id"]+"/complete").status_code == 200
    assert act("lawyer","GET",path+"/calendar").json()["entries"][0]["completed"]
    upload = act("client","POST",path+"/files",{"name":"lease.txt","size":5}).json()
    complete = path+"/files/"+upload["id"]+"/complete"
    assert act("client","PUT",complete).status_code == 409
    assert requests.put(upload["url"], data=b"lease", headers={"If-None-Match":"*"},timeout=3).ok
    assert act("client","PUT",complete).status_code == 200
    download = path+"/files/"+upload["id"]+"/download"
    assert requests.get(act("lawyer","GET",download).json()["url"],timeout=3).content == b"lease"
    for suffix in ("", "/calendar", "/messages", "/proposals", "/files", "/messages/stream", "/requests"):
        assert act("stranger","GET",path+suffix).status_code == 404
    assert act("stranger","GET",download).status_code == 404
    assert act("stranger","POST",path+"/messages",{"body":"private"}).status_code == 404
    access = "admin/accounts/"+str(users["lawyer"])
    assert act("admin","PUT",access,{"active":False}).status_code == 200
    assert act("lawyer","GET",path).status_code == 403
    assert act("admin","PUT",access,{"active":True}).status_code == 200


def test_client_can_keep_only_three_requests_open(marketplace):
    act, users, owner = marketplace
    for label in ("lawyer", "rival", "outsider", "third"):
        verified(owner, users[label])
    path = post_matter(act)
    assert ask(act, path, users["lawyer"], users["rival"], users["outsider"]).status_code == 200
    assert ask(act, path, users["third"]).status_code == 409
    first = next(r for r in act("client","GET",path+"/requests").json() if r["advocateId"] == str(users["lawyer"]))
    assert act("client","PUT",path+"/requests/"+first["id"],{"status":"withdrawn"}).status_code == 200
    assert request_for(act, "lawyer")["description"] is None
    assert ask(act, path, users["third"]).status_code == 200


def test_first_accepted_proposal_wins_and_other_advocates_lose_access(marketplace):
    act, users, owner = marketplace
    verified(owner, users["lawyer"])
    verified(owner, users["rival"])
    path = post_matter(act)
    assert ask(act, path, users["lawyer"], users["rival"]).status_code == 200
    ids = {}
    for label in ("lawyer", "rival"):
        offer = act(label,"POST","requests/"+request_for(act, label)["id"]+"/proposal",OFFER)
        assert offer.status_code == 200, offer.text
        ids[label] = offer.json()["id"]
    assert act("client","PUT",path+"/proposals/"+ids["lawyer"],{"status":"accepted"}).status_code == 200
    assert act("client","PUT",path+"/proposals/"+ids["rival"],{"status":"accepted"}).status_code == 409
    loser = request_for(act, "rival")
    assert loser["state"] == "closed" and loser["description"] is None
    assert act("rival","GET",path).status_code == 404


def test_lapsed_request_hides_the_matter_and_refuses_a_proposal(marketplace):
    act, users, owner = marketplace
    verified(owner, users["lawyer"])
    path = post_matter(act)
    assert ask(act, path, users["lawyer"]).status_code == 200
    owner.execute("UPDATE engagement_requests SET expires_at=now()-interval '1 minute' WHERE lawyer_id=%s",
                  (users["lawyer"],))
    lapsed = request_for(act, "lawyer")
    assert lapsed["state"] == "expired" and lapsed["description"] is None
    assert act("lawyer","POST","requests/"+lapsed["id"]+"/proposal",OFFER).status_code == 409


def test_matters_outside_bangalore_are_refused(marketplace):
    act, _users, _owner = marketplace
    assert act("client", "GET", "cases/options").json()["city"] == ["Bangalore"]
    assert act("client", "POST", "cases", {**MATTER, "city": "Mumbai"}).status_code == 422


def test_advocates_outside_the_matter_cannot_be_requested(marketplace):
    act, users, owner = marketplace
    verified(owner, users["lawyer"], specialisations=("Family Law",))
    verified(owner, users["rival"], cities=("Delhi",))
    path = post_matter(act, assistanceType="Court Representation")
    ranked = {p["id"] for p in act("client","GET",path+"/advocates").json()}
    assert str(users["lawyer"]) not in ranked and str(users["rival"]) not in ranked
    assert ask(act, path, users["lawyer"]).status_code == 422
    assert ask(act, path, users["rival"]).status_code == 422


def test_advocate_loses_the_details_when_terms_are_declined_or_the_matter_is_cancelled(marketplace):
    act, users, owner = marketplace
    verified(owner, users["lawyer"])
    verified(owner, users["rival"])
    path = post_matter(act)
    assert ask(act, path, users["lawyer"], users["rival"]).status_code == 200
    offer = act("lawyer","POST","requests/"+request_for(act, "lawyer")["id"]+"/proposal",OFFER).json()
    assert act("client","PUT",path+"/proposals/"+offer["id"],{"status":"declined"}).status_code == 200
    turned_down = request_for(act, "lawyer")
    assert turned_down["state"] == "proposal_declined" and turned_down["description"] is None

    assert act("client","PUT",path+"/status",{"status":"cancelled"}).status_code == 200
    cancelled = request_for(act, "rival")
    assert cancelled["state"] == "closed" and cancelled["description"] is None
    assert not any(r["title"] == "Apartment lease" for r in act("rival","GET","notifications").json()["requests"])
    assert act("rival","POST","requests/"+cancelled["id"]+"/proposal",OFFER).status_code == 409


def test_only_the_client_can_cancel_and_only_the_advocate_can_manage_work(marketplace):
    act, users, owner = marketplace
    verified(owner, users["lawyer"])
    path = post_matter(act)
    assert ask(act, path, users["lawyer"]).status_code == 200
    offer = act("lawyer","POST","requests/"+request_for(act, "lawyer")["id"]+"/proposal",OFFER).json()
    assert act("client","PUT",path+"/proposals/"+offer["id"],{"status":"accepted"}).status_code == 200

    assert act("lawyer","PUT",path+"/status",{"status":"cancelled"}).status_code == 403
    assert act("client","PUT",path+"/status",{"status":"active"}).status_code == 403
    assert act("lawyer","PUT",path+"/status",{"status":"active"}).status_code == 200
    assert act("client","PUT",path+"/status",{"status":"cancelled"}).status_code == 200
