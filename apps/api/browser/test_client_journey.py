"""Run explicitly with uv run --project apps/api --group browser pytest apps/api/browser."""
import os
import queue
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from threading import Thread
from uuid import uuid4

import httpx
import psycopg
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[3]
WEB_ROOT = Path(os.getenv("CASELOOP_WEB_ROOT", str(ROOT.with_name("Caseloop")))).resolve()


def port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def start(stack, args, env, cwd):
    process = subprocess.Popen(args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace")
    lines = queue.Queue()
    def drain():
        for line in process.stdout:
            lines.put(line.strip())
    thread = Thread(target=drain, daemon=True)
    thread.start()
    def stop():
        if os.name == "nt" and process.poll() is None:
            subprocess.run(["taskkill","/T","/F","/PID",str(process.pid)], capture_output=True)
        else:
            process.terminate()
        process.wait(timeout=15)
        thread.join(timeout=3)
        process.stdout.close()
    stack.callback(stop)
    return lines


def wait_http(url):
    for _ in range(180):
        try:
            if httpx.get(url, timeout=2, trust_env=False).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(.5)
    raise AssertionError("Local service did not become ready.")


def test_sign_up_verify_post_and_work_a_case():
    database = os.getenv("DATABASE_URL", "postgres://caseloop:caseloop@127.0.0.1:5432/caseloop")
    # These services and synthetic accounts belong to this run alone.
    host = "http://127.0.0.1:"
    web_port, identity_port, api_port = port(), port(), port()
    web, api = host + str(web_port), host + str(api_port)
    email = f"browser-{uuid4().hex}@example.test"
    password = uuid4().hex
    env = {**os.environ, "CASELOOP_WEB_ORIGIN":web, "CASELOOP_PUBLIC_API_ORIGIN":web,
           "CASELOOP_IDENTITY_ORIGIN":host + str(identity_port), "CASELOOP_IDENTITY_PORT":str(identity_port),
           "CASELOOP_API_ORIGIN":api,"CASELOOP_LOCAL_AUTH":"1","NODE_ENV":"development",
           "BETTER_AUTH_SECRET":uuid4().hex+uuid4().hex,"NEXT_TELEMETRY_DISABLED":"1","CASELOOP_BROWSER_TEST":"1"}
    with psycopg.connect(database, autocommit=True) as owner, ExitStack() as stack:
        def clean():
            users = [row[0] for row in owner.execute("SELECT id FROM users WHERE email=%s",(email,))]
            for table in ("audit_logs", "events"):
                column = "actor_user_id" if table == "audit_logs" else "user_id"
                owner.execute(f"DELETE FROM {table} WHERE {column}=ANY(%s)",(users,))
            owner.execute("DELETE FROM cases WHERE client_id=ANY(%s)",(users,))
            owner.execute("DELETE FROM users WHERE email=%s",(email,))
        stack.callback(clean)
        mail = start(stack, ["node","--import","tsx","apps/identity/src/index.ts"], env, ROOT)
        start(stack, [sys.executable,"-m","uvicorn","caseloop_api.main:app","--port",str(api_port),
                      "--no-access-log"], env, ROOT/"apps/api")
        start(stack, ["node",str(WEB_ROOT/"node_modules/next/dist/bin/next"),"dev","--hostname","127.0.0.1",
                      "--port",str(web_port)], env, WEB_ROOT/"apps/web")
        wait_http(api+"/healthz")
        wait_http(web+"/privacy")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=os.getenv("CASELOOP_BROWSER_CHANNEL","chrome"))
            page = browser.new_page()
            page.set_default_timeout(30000)
            page.goto(web)
            page.get_by_role("button",name="Create an account").click()
            page.get_by_label("Full name").fill("Browser Client")
            page.get_by_label("Email address").fill(email)
            page.get_by_label("Password",exact=True).fill(password)
            page.get_by_role("checkbox").check()
            page.get_by_role("button",name="Create account").click()
            expect(page.get_by_text("Open the verification link before signing in.")).to_be_visible()
            while True:
                line=mail.get(timeout=15)
                if line.startswith("[local auth] verify email: "):
                    page.goto(line.split(": ",1)[1])
                    break
            page.get_by_label("Email address").fill(email)
            page.get_by_label("Password",exact=True).fill(password)
            page.get_by_role("button",name="Sign in",exact=False).first.click()
            page.get_by_role("link",name="Post a matter").click()
            page.get_by_label("Title",exact=True).fill("Review my lease")
            page.get_by_label("Category").select_option("Property Law")
            page.get_by_label("City").select_option("Mumbai")
            page.get_by_label("Assistance needed").select_option("Contract Review")
            page.get_by_label("Description").fill("Please review the proposed renewal of my residential lease.")
            page.get_by_role("button",name="Post matter").click()
            expect(page.get_by_role("heading",name="Review my lease")).to_be_visible()
            expect(page.get_by_text("Matter posted", exact=False)).to_be_visible()
            page.get_by_role("tab",name="Calendar",exact=True).click()
            page.get_by_role("textbox",name="Title",exact=True).fill("Gather documents")
            page.get_by_label("Date and time (local)").fill("2027-01-03T10:00")
            page.get_by_role("button",name="Add to calendar").click()
            page.get_by_role("button",name="Mark complete").click()
            expect(page.get_by_role("listitem").filter(has_text="Gather documents")).to_contain_text("Unassigned")
            expect(page.get_by_role("listitem").filter(has_text="Gather documents")).to_contain_text("Completed")
            page.get_by_role("tab",name="Messages",exact=True).click()
            page.get_by_label("Message",exact=True).fill("Lease documents are ready.")
            page.get_by_role("button",name="Send message",exact=True).click()
            expect(page.get_by_text("Lease documents are ready.",exact=True)).to_be_visible()
            page.get_by_role("tab",name="Case files",exact=True).click()
            expect(page.get_by_text("No files yet.")).to_be_visible()
            page.set_viewport_size({"width":375,"height":800})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.get_by_role("link",name="Your cases").click()
            page.get_by_role("link",name="Review my lease").click()
            expect(page.get_by_role("heading",name="Review my lease")).to_be_visible()
            browser.close()
