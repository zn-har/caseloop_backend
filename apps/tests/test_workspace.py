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
    accounts = {role: uuid4() for role in ("client", "stranger", "lawyer", "admin")}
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
            role = "client" if label == "stranger" else label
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
            yield act, accounts
        finally:
            ids = list(accounts.values())
            owner.execute("DELETE FROM audit_logs WHERE actor_user_id=ANY(%s)", (ids,))
            owner.execute("DELETE FROM events WHERE user_id=ANY(%s)", (ids,))
            owner.execute("DELETE FROM cases WHERE client_id=ANY(%s)", (ids,))
            owner.execute("DELETE FROM users WHERE id=ANY(%s)", (ids,))
            storage.storage_client.cache_clear()


def test_client_engages_a_verified_advocate_and_only_members_can_collaborate(marketplace):
    act, users = marketplace
    matter = {"title":"Apartment lease", "description":"Please help me review a proposed residential lease.",
              "category":"Property Law","city":"Mumbai","assistanceType":"Contract Review","urgency":"medium"}
    case = act("client","POST","cases",matter)
    assert case.status_code == 201, case.text
    path = "cases/" + case.json()["refId"]
    assert act("lawyer","GET",path).status_code == 404
    assert act("lawyer","GET","jobs").json() == []
    assert act("client","GET","admin/accounts").status_code == 403
    credentials = {"barRegistration":"TEST/123","barCouncil":"Test Council","specialisation":"Property Law",
                   "city":"Mumbai","experience":3,"language":"English"}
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
    directory = act("client","GET","advocates?city=Mumbai&specialisation=Property%20Law").json()
    assert any(person["id"] == str(users["lawyer"]) for person in directory)
    assert not any(person["id"] == str(users["lawyer"]) for person in act("client","GET","advocates?city=Delhi").json())
    job = next(job for job in act("lawyer","GET","jobs").json() if job["ref_id"] == case.json()["refId"])
    assert "description" not in job
    offer = {"scope":"Review the proposed lease and provide written comments.","fees":"3000.00","timeline":"Three days"}
    offer_path = f"jobs/{job['id']}/proposals"
    assert act("stranger","POST",offer_path,offer).status_code == 404
    proposal = act("lawyer","POST",offer_path,offer)
    assert proposal.status_code == 200, proposal.text
    decision = path + "/proposals/" + proposal.json()["id"]
    assert act("stranger","PUT",decision,{"status":"accepted"}).status_code == 404
    assert act("client","PUT",decision,{"status":"accepted"}).status_code == 200
    assert act("client","PUT",decision,{"status":"accepted"}).status_code == 200
    assert act("lawyer","GET",path).json()["status"] == "engaged"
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
    for suffix in ("", "/calendar", "/messages", "/proposals", "/files", "/messages/stream"):
        assert act("stranger","GET",path+suffix).status_code == 404
    assert act("stranger","GET",download).status_code == 404
    assert act("stranger","POST",path+"/messages",{"body":"private"}).status_code == 404
    access = "admin/accounts/"+str(users["lawyer"])
    assert act("admin","PUT",access,{"active":False}).status_code == 200
    assert act("lawyer","GET",path).status_code == 403
    assert act("admin","PUT",access,{"active":True}).status_code == 200
