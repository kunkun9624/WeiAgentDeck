"""Redaction at the text boundary and the active pairing-token boundary."""

import json

from agentdeck.security import redact


def test_scrub_common_credentials_without_eating_unrelated_output():
    text = """Authorization: Bearer hidden-token
api_key="hidden value"
密码：hidden
Cookie: one=hidden; two=hidden
user --token hidden
https://user:hidden@example.invalid/path
sk-hidden1234567890
-----BEGIN RSA PRIVATE KEY-----
hidden
-----END RSA PRIVATE KEY-----
正常日志"""
    clean = redact(text)
    assert "hidden" not in clean
    assert "example.invalid/path" in clean
    assert clean.endswith("正常日志")


def test_control_sequences_cannot_split_a_key_name():
    clean = redact("API_\x1b[31mKEY=secret-value\x1b[0m")
    assert "secret-value" not in clean
    assert "\x1b" not in clean


def test_current_pairing_token_removed_even_without_label(api):
    task = api.submit(f"请分析 {api.token} 的输出")
    assert api.token not in json.dumps(api.state())
    assert api.token not in json.dumps(api.detail(task))


def test_redaction_preserves_task_names_and_masks_chinese_labels():
    text = "Basic usage for task-1234567890"
    assert redact(text) == text
    scrubbed = redact("临时密码：example-value\nAPI_KEY=private\nAuthorization: Basic abc")
    assert all(value not in scrubbed for value in ("example-value", "private", "abc"))
    assert redact(scrubbed) == scrubbed
