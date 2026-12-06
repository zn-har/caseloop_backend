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

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[3]
WEB_ROOT = Path(os.getenv("CASELOOP_WEB_ROOT", str(ROOT.with_name("Caseloop_Frontend")))).resolve()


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


def test_open_demo_workspaces():
    web_port, api_port = port(), port()
    web = f"http://127.0.0.1:{web_port}"
    api = f"http://127.0.0.1:{api_port}"
    env = {
        **os.environ, "CASELOOP_API_ORIGIN": api, "CASELOOP_DEMO_MODE": "1",
        "NEXT_TELEMETRY_DISABLED": "1", "CASELOOP_BROWSER_TEST": "1",
    }
    with ExitStack() as stack:
        start(stack, [sys.executable, "-m", "uvicorn", "caseloop_api.main:app", "--port", str(api_port)],
              env, ROOT / "apps/api")
        start(stack, ["node", str(WEB_ROOT / "node_modules/next/dist/bin/next"), "dev", "--hostname",
                      "127.0.0.1", "--port", str(web_port)], env, WEB_ROOT / "apps/web")
        wait_http(api + "/healthz")
        wait_http(web + "/privacy")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=os.getenv("CASELOOP_BROWSER_CHANNEL", "chrome"))
            page = browser.new_page()
            page.goto(web)
            for workspace in ("Client workspace", "Advocate workspace"):
                page.get_by_role("button", name=workspace).click()
                expect(page.get_by_role("heading", name="Caseloop demo")).to_have_count(0)
                assert page.request.get(web + "/v1/account").ok
                assert page.request.delete(web + "/v1/demo/workspace").ok
                page.reload()
            browser.close()
