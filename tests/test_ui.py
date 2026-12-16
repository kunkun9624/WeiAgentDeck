"""UI contracts over real HTTP. Run tools/browser_check.py for rendered behavior."""

import json
import re
from html.parser import HTMLParser

import pytest


class Shell(HTMLParser):
    """Track nesting so a control in the wrong pane fails the same as a missing one."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, markup):
        super().__init__()
        self.stack = []
        self.nodes = []
        self.ids = {}
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        parents = [p for _, p in self.stack if p]
        self.nodes.append((tag, attrs, parents))
        ident = attrs.get("id")
        if ident:
            assert ident not in self.ids, f"Duplicate HTML id {ident}"
            self.ids[ident] = self.nodes[-1]
        if tag not in self.VOID:
            self.stack.append((tag, ident))

    def handle_endtag(self, tag):
        assert self.stack.pop()[0] == tag

    def attributes(self, tag):
        return [a for element, a, _ in self.nodes if element == tag]

    def control(self, ident, tag, parent):
        actual, attrs, ancestors = self.ids[ident]
        assert actual == tag and parent in ancestors, (ident, actual, ancestors)
        return attrs


def asset(api, path, content_type):
    with api.open("GET", path, token=None) as response:
        assert response.status == 200, path
        assert response.headers.get_content_type() == content_type
        raw = response.read()
    assert raw and api.token.encode() not in raw
    return raw.decode("utf-8")


@pytest.fixture
def shell(api):
    return Shell(asset(api, "/", "text/html"))


def test_three_panes_and_splitters_in_reading_order(shell):
    expected = ["sidebar", "split-left", "workspace", "split-right", "review"]
    assert [name for name in shell.ids if name in expected] == expected
    for pane in expected:
        assert "desk" in shell.ids[pane][2]
    assert shell.ids["workspace"][0] == "main"
    assert "workspace" in shell.ids["timeline"][2]


def test_composer_is_a_single_form_outside_scrolling_log(shell):
    assert "timeline" not in shell.ids["composer"][2]
    shell.control("composer", "form", "workspace")
    prompt = shell.control("prompt", "textarea", "composer")
    assert prompt["maxlength"] == "4000"
    shell.control("agent", "select", "composer")
    assert shell.control("send", "button", "composer").get("type", "submit") == "submit"
    assert "workspace" in shell.ids["shortcut"][2]


def test_legacy_task_navigation_and_viewport_are_preserved(shell):
    destinations = [attrs["data-view"] for tag, attrs, parents in shell.nodes
                    if tag == "button" and "mobile-nav" in parents]
    assert destinations == ["tasks", "thread", "review", "usage"]
    assert "app" in shell.ids["usage"][2]
    viewport = next(a for a in shell.attributes("meta") if a.get("name") == "viewport")
    assert "width=device-width" in viewport["content"]


def test_styles_cover_phone_tablet_and_wide_layout(api, shell):
    urls = [link["href"] for link in shell.attributes("link") if link.get("rel") == "stylesheet"]
    styles = {url: asset(api, url, "text/css") for url in urls}
    css = "\n".join(styles.values())
    assert re.search(r"#desk\s*\{[^}]*display:\s*grid", styles["/style.css"])
    breakpoints = re.findall(r"\b(?:max|min)-width\s*:\s*(\d+)px\s*\)", css)
    assert {"759", "760"}.intersection(breakpoints)
    assert {"1099", "1100"}.intersection(breakpoints)
    assert "env(safe-area-inset-bottom" in css


def test_offline_shell_includes_all_scripts_styles_and_icons(api, shell):
    scripts = shell.attributes("script")
    assert all("defer" in script for script in scripts)
    urls = {script["src"] for script in scripts}
    assert {"/app.js", "/icons.js", "/sidebar.js", "/review.js", "/mobile.js"} <= urls
    for url in urls:
        assert url.startswith("/") and not url.startswith("//")
        asset(api, url, "text/javascript")
    urls.update(link["href"] for link in shell.attributes("link"))
    manifest = json.loads(asset(api, "/manifest.webmanifest", "application/manifest+json"))
    urls.update(icon["src"] for icon in manifest["icons"])
    worker = asset(api, "/sw.js", "text/javascript")
    precache = re.search(r"\bASSETS\s*=\s*\[(.*?)\]", worker, re.S)
    assert precache
    files = set(re.findall(r"""['"]([^'"]+)['"]""", precache[1]))
    assert urls | {"/"} <= files
    for path in files:
        assert path.startswith("/") and not path.startswith(("/api/", "//"))
        assert "?" not in path and "#" not in path
        with api.open("GET", path, token=None) as response:
            assert response.status == 200, path


def test_pairing_gate_and_workspace_start_private(api, shell):
    assert "hidden" in shell.ids["app"][1]
    key = shell.control("key", "input", "pair")
    assert key["type"] == "password" and not key.get("value")
    task = api.submit("Private sample task 283")
    page = asset(api, "/", "text/html")
    assert task not in page and "Private sample task 283" not in page


@pytest.mark.parametrize("prompt,filename", [
    ("使用说明", "README.md"),
    ("调整主题配色", "theme.css"),
    ("API 健康检查", "app.py"),
])
def test_review_preview_becomes_the_approved_patch(api, prompt, filename):
    task = api.submit(prompt)
    waiting = api.wait(task, "waiting")
    preview = waiting["preview_diff"]
    assert not waiting["diff"]
    assert preview.startswith(f"--- a/{filename}\n+++ b/{filename}\n@@ ")
    assert any(line.startswith("+") for line in preview.splitlines()[3:])
    assert any(line.startswith("-") for line in preview.splitlines()[3:])
    assert waiting["logs"] and not waiting["usage"]
    api.decide(waiting["approvals"][0]["id"])
    done = api.wait(task, "completed")
    assert done["diff"] == preview
    assert not done.get("preview_diff")
    assert done["usage"]["estimated"]


def test_switching_tasks_keeps_previews_distinct_and_private(api):
    a = api.submit("调整配色")
    b = api.submit("API")
    first, second = [api.wait(task, "waiting") for task in (a, b)]
    assert first["preview_diff"] != second["preview_diff"]
    state = api.state()
    assert all(not row.get("preview_diff") for row in state["tasks"])
    # The parallel monitor carries short, chronological tails for active tasks only.
    assert set(state["tails"]) == {a, b}
    for task in (first, second):
        assert state["tails"][task["id"]] == [
            {"ts": line["ts"], "message": line["message"][:256]} for line in task["logs"][-4:]
        ]
    api.call("GET", f"/api/tasks/{a}", token=None, expected=401)
    api.decide(first["approvals"][0]["id"], "reject")
    failed = api.wait(a, "failed")
    assert not failed.get("preview_diff") and not failed["diff"]
    assert api.detail(b)["preview_diff"] == second["preview_diff"]
    api.call("POST", f"/api/tasks/{b}/cancel", {})
    cancelled = api.wait(b, "cancelled")
    assert not cancelled.get("preview_diff") and not cancelled["diff"]
    assert api.state()["tails"] == {}


def test_expired_review_has_no_approved_patch(serve):
    with serve(approval_timeout=0.12) as api:
        task = api.submit("API")
        failed = api.wait(task, "failed")
        assert failed["approvals"][0]["status"] == "expired"
        assert not failed.get("preview_diff") and not failed["diff"]


def test_status_badges_cover_every_persisted_state(api):
    from agentdeck.store import STATUSES

    tokens = asset(api, "/base.css", "text/css")
    styled = set(re.findall(r"""\.tag\[data-status=['"]([a-z]+)['"]\]""", tokens))
    assert set(STATUSES) <= styled


def test_cli_approval_has_no_simulated_patch(serve):
    import sys

    # The real program must never start during this test.
    with serve(db_path=":memory:", enable_cli=True, commands={"codex": [sys.executable]}) as cli:
        task = cli.submit("API", "codex")
        waiting = cli.wait(task, "waiting")
        assert not waiting.get("preview_diff") and not waiting["diff"]
        cli.decide(waiting["approvals"][0]["id"], "reject")
        cli.wait(task, "failed")


def test_splitters_are_focusable_and_bound_to_the_intended_pane(shell):
    for side, pane in (("left", "sidebar"), ("right", "review")):
        _, attrs, _ = shell.ids["split-" + side]
        assert attrs["role"] == "separator"
        assert attrs["aria-controls"] == pane
        assert attrs["aria-orientation"] == "vertical"
        assert attrs["tabindex"] == "0"


def test_terminal_focus_and_log_controls(shell):
    log = shell.control("logs", "div", "terminal")
    assert log["role"] == "log" and log["tabindex"] == "0"
    for name in ("follow", "copy-log", "expand-log"):
        shell.control(name, "button", "terminal")
    assert shell.ids["sheet-error"][1]["role"] == "alert"
    assert shell.ids["toast"][1]["role"] == "status"


class ReviewTags(HTMLParser):
    """Inspect literal opening tags in the served component's HTML templates.

    This verifies markup contracts without executing JavaScript. The optional
    Chromium check exercises dynamic values, actual clicks and computed styles.
    """

    def __init__(self, source):
        super().__init__()
        self.buttons = []
        self.classes = set()
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "button":
            self.buttons.append(attrs)
        self.classes.update(attrs.get("class", "").split())


def test_approval_template_distinguishes_task_and_approval_targets(api):
    tags = ReviewTags(asset(api, "/review.js", "text/javascript"))
    choices = [btn for btn in tags.buttons if "data-decision" in btn]
    assert sorted(btn["data-decision"] for btn in choices) == ["approve", "reject"]
    assert all(btn.get("data-id") and btn.get("type") == "button" for btn in choices)
    assert any(btn.get("data-review-task") for btn in tags.buttons)
    assert {"approval-card", "review-timer", "review-usage"} <= tags.classes


def test_diff_template_has_a_sign_and_both_line_number_columns(api):
    tags = ReviewTags(asset(api, "/review.js", "text/javascript"))
    assert {"diff-file", "diff-line", "diff-code", "old-line", "new-line", "diff-sign"} <= tags.classes
    css = asset(api, "/review.css", "text/css")
    for kind in ("added", "removed"):
        assert f".{kind}" in css


def test_provider_settings_and_remote_controls_are_present(api, shell):
    scripts = {s["src"] for s in shell.attributes("script")}
    assert {"/connections.js", "/panels.js", "/chat.js"} <= scripts
    script = asset(api, "/connections.js", "text/javascript")
    for control in ("provider-list", "provider-key", "provider-model", "provider-select",
                    "provider-temporary", "fetch-models", "save-provider", "check-remote",
                    "remote-panel", "pair-qr"):
        assert control in script
    assert 'id="provider-key" type="password"' in script
    assert "data-template-prompt" in asset(api, "/panels.js", "text/javascript")


def test_default_chat_is_private_and_has_three_destinations(shell):
    assert "hidden" in shell.ids["chat"][1]
    tabs = [a["data-tab"] for tag, a, parents in shell.nodes
            if tag == "button" and "chat-nav" in parents]
    assert tabs == ["chats", "agents", "me"]
    assert shell.control("chat-input", "textarea", "chat-form")["maxlength"] == "4000"
    assert shell.control("chat-send", "button", "chat-form")["type"] == "submit"
    assert shell.control("chat-plus", "button", "chat-form")["aria-controls"] == "plus-menu"
    assert "hidden" in shell.ids["plus-menu"][1]
    assert shell.ids["chat-log"][1]["role"] == "log"
    assert "chat-log" not in shell.ids["chat-form"][2]
