"""Rendered acceptance checks with two Chromium contexts and local fixtures.

    python -m pip install playwright
    python -m playwright install --only-shell chromium
    python tools/browser_check.py --output docs

Use --browser /path/to/chromium to run an existing executable. No external
account, API key, user database or real project directory is required.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import threading
import time
import traceback
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    raise SystemExit("Install the development tool first: python -m pip install playwright")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agentdeck.server import Handler, create_server


@contextmanager
def serving(server):
    with server:
        worker = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(timeout=5)
            assert not worker.is_alive()


def demo_server():
    return serving(create_server(db_path=Path.home() / "browser.db", demo_delay=0.36,
                                 approval_timeout=120))


class ModelFixture(BaseHTTPRequestHandler):
    """Local OpenAI-compatible service. The browser controls the second delta."""

    KEY = "local-fixture-only"
    BAD = "incorrect-fixture-value"
    MODEL = "proof-local-v1"
    FIRST = "今天的清单已整理好。"
    SECOND = "先确认改动，再更新文档。"
    FOLLOW_UP = "文档需要补充启动步骤。"

    def log_message(self, *args):
        pass

    def authenticate(self):
        if self.path.startswith("/ollama/"):
            self.path = self.path.removeprefix("/ollama")
            if "Authorization" not in self.headers:
                self.server.keyless_requests += 1
                return True
        elif self.headers.get("Authorization") == "Bearer " + self.KEY:
            return True
        self.server.failures += 1
        self.send_response(401)
        self.end_headers()
        # A provider may echo the credential. Its body must not reach the UI.
        self.wfile.write(self.BAD.encode())
        return False

    def do_GET(self):
        if not self.authenticate():
            return
        if self.path != "/v1/models":
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        models = [{"id": self.MODEL}, {"id": "second-model"}]
        self.wfile.write(json.dumps({"data": models}).encode())

    def do_POST(self):
        if not self.authenticate():
            return
        if self.path != "/v1/chat/completions":
            return self.send_error(404)
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.turns.append(request)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()

        def delta(text):
            event = json.dumps({"choices": [{"delta": {"content": text}}]})
            self.wfile.write(f"data: {event}\n\n".encode())
            self.wfile.flush()

        if len(self.server.turns) == 1:
            delta(self.FIRST)
            if not self.server.release.wait(timeout=15):
                return
            delta(self.SECOND)
        else:
            delta(self.FOLLOW_UP)
        self.wfile.write(b"data: [DONE]\n\n")


@contextmanager
def model_server():
    with serving(ThreadingHTTPServer(("127.0.0.1", 0), ModelFixture)) as server:
        server.turns = []
        server.failures = server.keyless_requests = 0
        server.release = threading.Event()
        try:
            yield server
        finally:
            server.release.set()


def until(predicate, failure, timeout=8):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError(failure)
        time.sleep(0.05)


def connect(browser, server, errors, phone=False, *, mock_notifications=False):
    page = browser.new_page(
        viewport={"width": 393, "height": 852} if phone else {"width": 1440, "height": 900},
        device_scale_factor=2 if phone else 1, locale="zh-CN",
        reduced_motion="reduce", is_mobile=phone, has_touch=phone,
    )
    page.set_default_timeout(8_000)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    if mock_notifications:
        # Explicit API double in a separate context, never used for screenshots.
        # The real browser permission result is tested separately.
        page.add_init_script("""
            window.testNotices = [];
            window.Notification = class {
                static permission = 'default';
                static async requestPermission() {
                    this.permission = 'granted';
                    return this.permission;
                }
            };
            ServiceWorkerRegistration.prototype.showNotification = async (title, options) => {
                window.testNotices.push({title, ...options});
            };
        """)
    page.goto(f"http://127.0.0.1:{server.server_port}/#token={server.token}")
    for _ in range(3):
        page.locator("#guide-next").click()
    expect(page.locator("#guide-next")).to_be_hidden()
    expect(page.locator('#chat-rows [data-agent-id="demo"]')).to_be_visible()
    assert "#" not in page.url, "Pairing fragment left in the address bar"
    until(lambda: page.evaluate("() => Boolean(navigator.serviceWorker.controller)"),
          "The service worker did not claim the page")
    check_fit(page)
    return page


def check_fit(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), page.viewport_size
    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight + 1"), page.viewport_size


def capture(page, output, name):
    if output:
        expect(page.locator("#toast")).to_be_hidden()
        expect(page.locator("#sheet")).to_be_hidden()
        check_fit(page)
        page.evaluate("document.fonts.ready")
        page.screenshot(path=output / name, animations="disabled", caret="hide")


def tab(page, name):
    button = page.locator(f'#chat-nav [data-tab="{name}"]')
    button.click()
    expect(button).to_have_attribute("aria-current", "page")
    check_fit(page)


def action(page, name):
    page.locator(f'#chat [data-action="{name}"]:visible').first.click()


def open_chat(page, agent):
    page.locator(f'#chat-rows [data-agent-id="{agent}"]').first.click()
    expect(page.locator("#chat-input")).to_be_visible()


def send(page, message):
    page.locator("#chat-input").fill(message)
    page.locator("#chat-send").click()
    expect(page.locator("#chat-input")).to_have_value("")


def latest(server):
    return server.store.get(server.store.snapshot()["tasks"][0]["id"])


def wait_status(server, status):
    until(lambda: latest(server)["status"] == status, f"Task never reached {status}")
    return latest(server)


def decide(page, decision="approve", *, cancel=False, advanced=False):
    if advanced:
        button = page.locator(f'#review [data-decision="{decision}"]')
    else:
        button = page.locator(f'.chat-approval [data-choice="{decision}"]').last
    button.click()
    expect(page.locator("#decision-ok")).to_be_visible()
    page.locator("#decision-back" if cancel else "#decision-ok").click()
    expect(page.locator("#decision-ok")).to_be_hidden()
    if cancel:
        expect(button).to_be_visible()
    else:
        expect(button).to_be_hidden()


def check_demo(phone, server, output):
    open_chat(phone, "demo")
    send(phone, "给 README 加一段快速开始，让第一次使用的人也能看懂")
    reply = phone.locator("#chat-log .reply-text").last
    expect(reply).to_be_visible()
    until(lambda: bool(reply.inner_text().strip()), "No intermediate demo output")
    first = reply.inner_text()
    expect(phone.locator(".chat-approval [data-choice=approve]")).to_be_visible()
    assert reply.inner_text() != first, "Demo did not stream any incremental progress"
    wait_status(server, "waiting")
    capture(phone, output, "approval.png")
    decide(phone, cancel=True)
    assert latest(server)["approvals"][0]["status"] == "pending"
    decide(phone)
    task = wait_status(server, "completed")
    assert task["approvals"][0]["status"] == "approved" and "README.md" in task["diff"]
    phone.locator("#chat-log [data-diff]").last.click()
    expect(phone.locator("#sheet .diff-file").first).to_contain_text("README.md")
    for change in ("added", "removed"):
        expect(phone.locator(f"#sheet .diff-file .{change}").first).to_be_visible()
    phone.locator("#close").click()
    send(phone, "为 API 增加健康检查")
    decide(phone, "reject")
    rejected = wait_status(server, "failed")
    assert rejected["approvals"][0]["status"] == "rejected" and not rejected["diff"]
    phone.locator("#chat-plus").click()
    expect(phone.locator("#plus-menu")).to_be_visible()
    check_fit(phone)
    phone.locator("#chat-plus").click()
    expect(phone.locator("#plus-menu")).to_be_hidden()
    phone.locator("#chat-back").click()
    print("PASS  Three-step onboarding, chat list, demo progress, cancelled decision, "
          "approval, Diff, rejection, + menu")


def check_files(phone, server):
    open_chat(phone, "files")
    name, body = "周末清单.md", "# 周末清单\n\n- 整理照片\n- 去图书馆"
    send(phone, name + "\n" + body)
    expect(phone.locator(".chat-approval [data-choice=approve]")).to_be_visible()
    workspace = server.store.workspaces()
    target = Path(next(ws["path"] for ws in workspace["workspaces"]
                       if ws["id"] == workspace["active"])) / name
    assert target.is_relative_to(Path.home()) and not target.exists()
    phone.locator("#chat-log [data-diff]").last.click()
    expect(phone.locator("#sheet .diff-file").first).to_contain_text("去图书馆")
    phone.locator("#close").click()
    decide(phone)
    first = wait_status(server, "completed")
    assert target.read_text("utf-8").strip() == body and "整理照片" in first["diff"]
    send(phone, name + "\n替换为其他内容")
    decide(phone, "reject")
    wait_status(server, "failed")
    assert target.read_text("utf-8").strip() == body
    send(phone, name + "\n" + body + "\n- 预约场地")
    decide(phone)
    task = wait_status(server, "completed")
    assert "+- 预约场地" in task["diff"] and "预约场地" in target.read_text("utf-8")
    phone.locator("#chat-back").click()
    print("PASS  Real disposable workspace: preview, approved create, rejected overwrite, approved update")


def check_phone(phone):
    for width in (759, 320):
        phone.set_viewport_size({"width": width, "height": 680})
        for name in ("agents", "me", "chats"):
            tab(phone, name)
        open_chat(phone, "demo")
        phone.locator("#chat-input").fill("草稿")
        send_button = phone.locator("#chat-send").bounding_box()
        assert send_button["x"] + send_button["width"] <= width + 1
        assert send_button["y"] + send_button["height"] <= 681
        check_fit(phone)
        phone.locator("#chat-input").fill("")
        phone.locator("#chat-back").click()
    phone.set_viewport_size({"width": 393, "height": 852})
    tab(phone, "me")
    action(phone, "remote")
    remote = phone.locator("#remote-panel")
    for text in ("Tailscale", "Cloudflare Tunnel", "--host auto"):
        expect(remote).to_contain_text(text)
    check_fit(phone)
    phone.locator("#close").click()
    tab(phone, "chats")
    cache_urls = phone.evaluate("""async () => {
        const stores = await Promise.all((await caches.keys()).map(k => caches.open(k)));
        const keys = await Promise.all(stores.map(cache => cache.keys()));
        return keys.flat().map(req => req.url);
    }""")
    assert any(url.endswith("/review.js") for url in cache_urls)
    assert all("/api/" not in url and "#" not in url for url in cache_urls)
    print("PASS  Tabs at 320/759px, composer fit, remote entry, static-only PWA cache")


def check_models(phone, server, model):
    tab(phone, "agents")
    action(phone, "providers")
    expect(phone.locator("#provider-list [data-provider]")).to_have_count(13)
    phone.locator('#provider-list [data-provider="custom"]').click()
    expect(phone.locator("#provider-key")).to_have_attribute("type", "password")
    phone.locator("#provider-url").fill(f"http://127.0.0.1:{model.server_port}/v1")
    phone.locator("#provider-key").fill(ModelFixture.BAD)
    phone.locator("#fetch-models").click()
    error = phone.locator("#sheet-error")
    expect(error).to_contain_text(re.compile("密钥|API Key|钥匙"))
    assert model.failures == 1 and ModelFixture.BAD not in error.inner_text()
    # A successful save alone must never be mistaken for a successful chat.
    phone.locator("#provider-temporary").check()
    phone.locator("#provider-model").fill(ModelFixture.MODEL)
    phone.locator("#save-provider").click()
    phone.locator('[data-chat-id="model-custom"]').click()
    send(phone, "验证配置")
    wait_status(server, "failed")
    expect(phone.locator("#chat-log")).to_contain_text(re.compile("密钥|API Key|钥匙"))
    assert model.failures == 2 and ModelFixture.BAD not in phone.locator("#chat-log").inner_text()
    phone.locator("#chat-back").click()
    tab(phone, "agents")
    action(phone, "providers")
    phone.locator('#provider-list [data-provider="custom"]').click()
    expect(phone.locator("#provider-key")).to_have_value("")
    phone.locator("#provider-key").fill(ModelFixture.KEY)
    phone.locator("#fetch-models").click()
    phone.locator("#provider-select").select_option(ModelFixture.MODEL)
    expect(phone.locator("#provider-model")).to_have_value(ModelFixture.MODEL)
    phone.locator("#provider-temporary").check()
    phone.locator("#save-provider").click()
    phone.locator('[data-chat-id="model-custom"]').click()
    send(phone, "整理今天的清单")
    reply = phone.locator("#chat-log .reply-text").last
    try:
        expect(reply).to_contain_text(ModelFixture.FIRST)
        assert ModelFixture.SECOND not in reply.inner_text()
        assert latest(server)["status"] == "running"
    finally:
        model.release.set()
    expect(reply).to_contain_text(ModelFixture.SECOND)
    wait_status(server, "completed")
    send(phone, "文档需要补充什么？")
    expect(reply).to_contain_text(ModelFixture.FOLLOW_UP)
    wait_status(server, "completed")
    assert len(model.turns) == 2
    assert all(t["model"] == ModelFixture.MODEL and t["stream"] for t in model.turns)
    history = model.turns[1]["messages"]
    assert [m["role"] for m in history[-3:]] == ["user", "assistant", "user"]
    assert ModelFixture.FIRST in history[-2]["content"]
    assert ModelFixture.KEY not in phone.locator("body").inner_text()
    assert not (Path.home() / ".agentdeck" / "credentials.bin").exists()
    phone.locator("#chat-back").click()
    tab(phone, "agents")
    action(phone, "providers")
    phone.locator('#provider-list [data-provider="custom"]').click()
    expect(phone.locator("#provider-key")).to_have_value("")
    phone.locator("#remove-provider").click()
    phone.locator("#confirm-remove").click()
    expect(phone.locator("#provider-list")).to_contain_text("已移除配置")
    expect(phone.locator('[data-chat-id="model-custom"]')).to_have_count(0)
    print("PASS  HTTP fixture: wrong key (401) on discovery and chat, model picker, temporary key, "
          "held SSE delta, second turn context, removal")
    phone.locator('#provider-list [data-provider="codex"]').click()
    expect(phone.locator("#sheet")).to_contain_text("--enable-cli")
    phone.locator("#provider-back").click()
    phone.locator('#provider-list [data-provider="ollama"]').click()
    phone.locator("#provider-url").fill(f"http://127.0.0.1:{model.server_port}/ollama/v1")
    phone.locator("#fetch-models").click()
    phone.locator("#provider-select").select_option(ModelFixture.MODEL)
    phone.locator("#provider-temporary").check()
    phone.locator("#save-provider").click()
    phone.locator('[data-chat-id="model-ollama"]').click()
    send(phone, "测试本地服务")
    expect(reply).to_contain_text(ModelFixture.FOLLOW_UP)
    wait_status(server, "completed")
    assert model.keyless_requests == 2
    assert len(model.turns[-1]["messages"]) == 1, "Another assistant's history was attached"
    phone.locator("#chat-back").click()
    tab(phone, "chats")
    print("PASS  Codex CLI help, keyless Ollama-compatible HTTP fixture, isolated history")


def advanced(page):
    tab(page, "me")
    action(page, "advanced")
    expect(page.locator("#app")).to_be_visible()


def check_layout(desk):
    divider = desk.locator("#split-left")

    def resize(width, height):
        desk.set_viewport_size({"width": width, "height": height})
        # The resize handler updates both panes on the next frame. Wait for
        # stable geometry before sampling separate boxes or targeting the drag.
        divider.hover(trial=True)

    for width in (1440, 1100):
        resize(width, 864)
        check_fit(desk)
        panes = [desk.locator(f"#{p}") for p in ("sidebar", "workspace", "review")]
        for pane in panes:
            expect(pane).to_be_visible()
        left, center, right = [p.bounding_box() for p in panes]
        assert left["x"] + left["width"] <= center["x"] + 1
        assert center["x"] + center["width"] <= right["x"] + 1
    resize(1440, 900)
    split = divider.bounding_box()
    before = desk.locator("#sidebar").bounding_box()["width"]
    x, y = split["x"] + split["width"] / 2, split["y"] + split["height"] / 2
    desk.mouse.move(x, y)
    desk.mouse.down()
    desk.mouse.move(x + 28, y, steps=5)
    desk.mouse.up()
    # A late viewport resize alone can grow the sidebar without a real drag.
    expect(divider).to_have_attribute("aria-valuenow", str(round(before) + 28))
    assert desk.locator("#sidebar").bounding_box()["width"] > before
    print("PASS  Desktop 1100/1440px three panes, divider drag")


def check_cross_device(desk, phone, output):
    desk.keyboard.press("Control+k")
    search = desk.locator("#command-search")
    expect(search).to_be_focused()
    search.fill("使用指南")
    search.press("Enter")
    expect(desk.locator("#sheet .question").first).to_be_visible()
    desk.locator("#close").click()
    advanced(desk)
    desk.locator("#agent").select_option("demo")
    desk.locator("#prompt").fill("优化深色主题配色，提高正文对比度")
    desk.locator("#prompt").press("Control+Enter")
    expect(desk.locator("#prompt")).to_have_value("")
    expect(desk.locator("#review .approval-card")).to_be_visible()
    expect(desk.locator("#review .diff-preview")).to_be_visible()
    expect(desk.locator("#logs")).to_contain_text("theme.css")
    added, removed = (desk.locator(f"#diff .{name}").first for name in ("added", "removed"))
    for row in (added, removed):
        expect(row).to_be_visible()
    style = "el => [getComputedStyle(el).color, getComputedStyle(el).backgroundColor]"
    assert added.evaluate(style) != removed.evaluate(style)
    expect(desk.locator("#diff .old-line").first).to_be_visible()
    expect(desk.locator("#diff .new-line").first).to_be_visible()
    target = phone.locator('#chat-rows [data-agent-id="demo"]').first
    expect(target).to_contain_text(re.compile("审批|确认"))
    capture(phone, output, "chats.png")
    desk.mouse.move(0, 0)
    capture(desk, output, "desktop.png")
    draft = "This unsent draft must survive server-sent events."
    desk.locator("#prompt").fill(draft)
    open_chat(phone, "demo")
    decide(phone)
    expect(desk.locator('#task-title [data-status="completed"]')).to_be_visible()
    expect(desk.locator("#review .diff-preview")).to_have_count(0)
    expect(desk.locator("#diff")).to_contain_text("theme.css")
    expect(desk.locator("#prompt")).to_have_value(draft)
    desk.locator("#prompt").fill("")
    desk.locator("#show-usage").click()
    expect(desk.locator("#sheet .usage-summary")).to_be_visible()
    desk.locator("#close").click()
    phone.locator("#chat-back").click()
    print("PASS  Desktop keyboard submission, live logs, phone approval, draft retention, "
          "Diff colors/line numbers, usage")


def check_history(desk):
    raw = '健康检查 <i id="user-supplied">标签原文</i>'
    desk.locator("#prompt").fill(raw)
    desk.locator("#send").click()
    expect(desk.locator("#timeline")).to_contain_text(raw)
    expect(desk.locator("#user-supplied")).to_have_count(0)
    expect(desk.locator("#diff")).to_contain_text("app.py")
    decide(desk, "reject", advanced=True)
    expect(desk.locator('#task-title [data-status="failed"]')).to_be_visible()
    expect(desk.locator("#diff .added")).to_have_count(0)
    desk.locator("#retry").click()
    expect(desk.locator('#task-list .tag[data-status="waiting"]')).to_have_count(1)
    decide(desk, advanced=True)
    expect(desk.locator('#task-title [data-status="completed"]')).to_be_visible()
    desk.keyboard.press("Control+k")
    expect(desk.locator("#task-search")).to_be_focused()
    desk.locator("#task-search").fill("标签原文")
    expect(desk.locator(".task-row")).to_have_count(2)
    desk.locator("#task-filter").select_option("failed")
    expect(desk.locator(".task-row")).to_have_count(1)
    desk.locator(".task-open").click()
    desk.locator("#delete").click()
    desk.locator("#confirm-action").click()
    expect(desk.locator(".task-row")).to_have_count(0)
    desk.locator("#task-filter").select_option("")
    desk.locator("#task-search").fill("")
    print("PASS  Escaped user text, desktop reject, retry, Ctrl+K search, filter, deletion")


def check_queue(desk):
    for prompt in ("README first", "dark second", "API third"):
        desk.locator("#prompt").fill(prompt)
        desk.locator("#send").click()
        expect(desk.locator("#prompt")).to_have_value("")
    expect(desk.locator('.task-row[data-status="waiting"]')).to_have_count(2)
    expect(desk.locator('.task-row[data-status="queued"]')).to_have_count(1)
    desk.locator("#monitor").click()
    monitors = desk.locator("#sheet .monitor-task")
    expect(monitors).to_have_count(2)
    expect(monitors.first.locator(".monitor-log")).to_contain_text("README.md")
    expect(monitors.last.locator(".monitor-log")).to_contain_text("theme.css")
    desk.locator("#close").click()
    desk.locator("[data-review-task]").filter(has_text="README first").click()
    expect(desk.locator("#diff")).to_contain_text("README.md")
    decide(desk, "reject", advanced=True)
    expect(desk.locator('.task-row[data-status="queued"]')).to_have_count(0)
    desk.locator(".task-open").filter(has_text="API third").click()
    expect(desk.locator("#diff")).to_contain_text("app.py")
    desk.locator("#stop").click()
    desk.locator("#confirm-action").click()
    expect(desk.locator('.task-row[data-status="cancelled"]')).to_have_count(1)
    desk.locator(".task-open").filter(has_text="dark second").click()
    decide(desk, "reject", advanced=True)
    expect(desk.locator('.task-row[data-status="waiting"]')).to_have_count(0)
    print("PASS  Parallel log tails, queue release, request switching, cancellation")


def check_settings(desk, phone, server):
    open_chat(phone, "demo")
    phone.locator("#chat-plus").click()
    phone.locator("#plus-menu [data-action=templates]").click()
    template = phone.locator("#sheet [data-template-prompt]").first
    prompt = template.get_attribute("data-template-prompt")
    template.click()
    expect(phone.locator("#chat-input")).to_have_value(prompt)
    phone.locator("#chat-input").fill("")
    phone.locator("#chat-back").click()
    tab(phone, "me")
    action(phone, "templates")
    phone.locator("#template-add").click()
    phone.locator("#template-name").fill("临时模板")
    phone.locator("#template-text").fill("请用两句话概括更新内容。")
    phone.locator("#template-save").click()
    expect(phone.locator("#sheet")).to_contain_text("临时模板")
    phone.locator("#sheet [data-edit-template]").click()
    phone.locator("#template-name").fill("更新说明")
    phone.locator("#template-save").click()
    expect(phone.locator("#sheet")).to_contain_text("更新说明")
    phone.locator("#sheet [data-edit-template]").click()
    phone.locator("#template-delete").click()
    phone.locator("#remove-template").click()
    expect(phone.locator("#template-add")).to_be_visible()
    expect(phone.locator("#sheet [data-edit-template]")).to_have_count(0)
    phone.locator("#close").click()
    action(phone, "faq")
    expect(phone.locator("#sheet .question")).to_have_count(6)
    phone.locator("#sheet .question summary").first.click()
    expect(phone.locator("#sheet .question p").first).to_be_visible()
    phone.locator("#close").click()
    phone.context.grant_permissions(["notifications"])
    action(phone, "notify")
    setting = phone.locator("#chat [data-action=notify]:visible")
    # Some headless builds report requestPermission() as granted while the
    # read-only Notification.permission remains denied. Never report success
    # in that case, and never require a real OS notification from CI.
    if phone.evaluate("window.Notification?.permission === 'granted'"):
        expect(setting).to_contain_text("已开启")
        print("PASS  Browser granted notification permission, notification setting switched on")
    else:
        expect(phone.locator("#toast")).to_contain_text(re.compile("允许通知|权限|未开放|不支持"))
        expect(setting).to_contain_text("已关闭")
        assert phone.evaluate("localStorage.getItem('agentdeck.notify')") != "on"
        print("PASS  Browser denied notifications, accurate fallback message and off state")
    action(phone, "workspaces")
    original = server.store.workspaces()["active"]
    phone.locator("#workspace-name").fill("临时项目")
    phone.locator("#workspace-add").click()
    until(lambda: server.store.workspaces()["active"] != original, "Workspace not created")
    expect(phone.locator("#sheet .workspace-row")).to_have_count(2)
    phone.locator("#close").click()
    tab(phone, "chats")
    fresh = server.store.workspaces()
    current = next(ws for ws in fresh["workspaces"] if ws["id"] == fresh["active"])
    open_chat(phone, "files")
    expect(phone.locator("#chat-log .turn")).to_have_count(0)
    send(phone, "周末清单.md\n新工作区")
    decide(phone)
    assert wait_status(server, "completed")["workspace_id"] == current["id"]
    assert (Path(current["path"]) / "周末清单.md").read_text("utf-8") == "新工作区"
    phone.locator("#chat-back").click()
    tab(phone, "me")
    action(phone, "workspaces")
    phone.locator(f'#sheet [data-workspace-id="{original}"]').click()
    until(lambda: server.store.workspaces()["active"] == original, "Workspace not restored")
    phone.locator("#close").click()
    desk.locator("#settings").click()
    desk.locator("#language").select_option("en")
    expect(desk.locator("html")).to_have_attribute("lang", "en")
    desk.locator("#close").click()
    expect(desk.locator("#sidebar")).to_contain_text("Tasks")
    print("PASS  Template insert/create/edit/delete, FAQ, notification toggle, workspace file isolation, "
          "English workspace")


def check_mock_notifications(browser, errors):
    with serving(create_server(demo_delay=0.05)) as server:
        page = connect(browser, server, errors, mock_notifications=True)
        tab(page, "me")
        action(page, "notify")
        expect(page.locator("#chat [data-action=notify]:visible")).to_contain_text("已开启")
        server.scheduler.submit("demo", "保密草稿")
        item = wait_status(server, "waiting")["approvals"][0]
        until(lambda: page.evaluate("testNotices.length") > 0, "No approval notification requested")
        notice = page.evaluate("testNotices[0]")
        assert notice["title"] == "AgentDeck" and notice["tag"] == item["id"]
        assert "保密草稿" not in str(notice) and "确认" in notice["body"]
        action(page, "notify")
        expect(page.locator("#chat [data-action=notify]:visible")).to_contain_text("已关闭")
        page.close()
    print("PASS  Mock Notification API: permission accepted, private approval reminder, toggle off")


def check_remote(browser, errors):
    """Exercise proxy-mode QR and remote resubmission checks without making a tunnel."""
    host = "https://deck.example.org"
    with serving(create_server(public_url=host, demo_delay=0.09)) as server:
        phone = connect(browser, server, errors, phone=True)
        tab(phone, "me")
        action(phone, "remote")
        expect(phone.locator("#remote-panel")).to_contain_text(host)
        expect(phone.locator("#pair-qr img")).to_have_count(0)
        phone.locator("#show-qr").click()
        image = phone.locator("#pair-qr img")
        expect(image).to_be_visible()
        until(lambda: image.evaluate("el => el.naturalWidth > 0"), "Pairing QR did not render")
        phone.locator("#show-qr").click()
        expect(image).to_have_count(0)
        phone.locator("#close").click()
        tab(phone, "chats")
        open_chat(phone, "demo")
        send(phone, "更新说明")
        with phone.expect_response("**/api/approvals/*/confirm") as challenge:
            decide(phone, cancel=True)
        assert challenge.value.status == 200
        assert latest(server)["approvals"][0]["status"] == "pending"
        with phone.expect_response("**/api/approvals/*/confirm") as retry:
            decide(phone)
        assert retry.value.status == 200
        assert retry.value.json()["challenge"] != challenge.value.json()["challenge"]
        wait_status(server, "completed")
        phone.close()
    print("PASS  Loopback proxy mode: QR show/hide, remote challenge replacement and approval")


def check_late_snapshot(browser, errors):
    """An old SSE-triggered snapshot must not undo a newer local selection."""
    armed, captured, release = threading.Event(), threading.Event(), threading.Event()

    class DelayedResponse(Handler):
        def _json(self, data, status=200):
            if self.path == "/api/state" and armed.is_set():
                armed.clear()
                captured.set()
                release.wait(timeout=10)
            super()._json(data, status)

    with serving(create_server(demo_delay=0.16, approval_timeout=60)) as server:
        server.RequestHandlerClass = DelayedResponse
        page = connect(browser, server, errors)
        try:
            advanced(page)
            expect(page.locator("#sync")).to_have_text("已连接")
            page.locator("#prompt").fill("second theme")
            armed.set()
            server.scheduler.submit("demo", "first API")
            assert captured.wait(timeout=5), "First snapshot never requested"
            page.locator("#send").click()
            expect(page.locator("#prompt")).to_have_value("")
            release.set()
            expect(page.locator('.task-row[data-status="waiting"]')).to_have_count(2)
            expect(page.locator("#task-title")).to_contain_text("second theme")
            expect(page.locator("#diff")).to_contain_text("theme.css")
        finally:
            release.set()
            page.close()
    print("PASS  New selection survives a delayed snapshot")


def check_approval_ahead_of_list(browser, errors):
    """Keep approvals out of the summary while the rendered detail is current."""
    class OlderSummary(Handler):
        def _json(self, data, status=200):
            if self.path == "/api/state":
                data = dict(data, approvals=[])
            super()._json(data, status)

    with serving(create_server(demo_delay=0.05, approval_timeout=45)) as server:
        server.RequestHandlerClass = OlderSummary
        phone = connect(browser, server, errors, phone=True)
        open_chat(phone, "demo")
        send(phone, "API")
        decide(phone, cancel=True)
        assert latest(server)["status"] == "waiting"
        decide(phone)
        assert "app.py" in wait_status(server, "completed")["diff"]
        phone.close()
    print("PASS  Approval confirmed from a newer card while the summary lags")


def run(args, temp):
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
    options = {"executable_path": str(args.browser.resolve())} if args.browser else {}
    errors = []
    with ExitStack() as stack:
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(headless=True, **options)
        # Launch first so Playwright can locate browsers installed under the real HOME.
        stack.enter_context(patch.dict(os.environ, {"HOME": temp, "USERPROFILE": temp}))
        stack.enter_context(patch("agentdeck.vault._native", side_effect=AssertionError("OS vault access")))
        print(f"Chromium {browser.version} / Python {sys.version.split()[0]} / {sys.platform}")
        try:
            with demo_server() as server, model_server() as model:
                phone = connect(browser, server, errors, phone=True)
                desk = connect(browser, server, errors)
                check_demo(phone, server, args.output)
                check_files(phone, server)
                check_phone(phone)
                check_cross_device(desk, phone, args.output)
                check_layout(desk)
                check_history(desk)
                check_queue(desk)
                check_models(phone, server, model)
                check_settings(desk, phone, server)
                desk.close()
                phone.close()
            check_mock_notifications(browser, errors)
            check_remote(browser, errors)
            check_late_snapshot(browser, errors)
            check_approval_ahead_of_list(browser, errors)
            assert not errors, errors
            print("PASS  No uncaught page errors")
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description="Exercise AgentDeck in two Chromium contexts")
    parser.add_argument("--browser", type=Path, help="Existing Chromium executable")
    parser.add_argument("--output", type=Path, help="Save chats.png, approval.png and desktop.png")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="agentdeck-browser-") as temp:
        env = {"TMPDIR": temp,
               "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1"}
        with patch.dict(os.environ, env):
            run(args, temp)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        if os.getenv("GITHUB_ACTIONS") == "true":
            # Public annotations need a location, not private URLs or page text.
            for frame in reversed(traceback.extract_tb(error.__traceback__)):
                if frame.filename == __file__:
                    print(f"::error file=tools/browser_check.py,line={frame.lineno}::"
                          f"{frame.name}: {type(error).__name__}", flush=True)
                    break
        raise
