"""A remote decision requires a fresh challenge for the specific action and task."""

import pytest


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_remote_confirmation_is_bound_and_single_use(serve, decision):
    with serve(public_url="https://desk.example.org") as api:
        first, second = api.submit("README"), api.submit("theme")
        def path(task):
            return "/api/approvals/" + api.wait(task, "waiting")["approvals"][0]["id"]
        a, b = path(first), path(second)
        data = {"decision": decision}
        api.call("POST", a, data, expected=428)
        api.call("POST", a, data | {"confirm": True}, expected=428)

        def challenge():
            result = api.call("POST", a + "/confirm", data)
            return {"confirm": True, "challenge": result["challenge"], **data}

        wrong = challenge()
        api.call("POST", b, wrong, expected=428)
        api.call("POST", a, wrong, expected=428)
        changed = "approve" if decision == "reject" else "reject"
        api.call("POST", a, challenge() | {"decision": changed}, expected=428)
        api.call("POST", a, challenge() | {"confirm": False}, expected=428)
        assert api.detail(first)["status"] == api.detail(second)["status"] == "waiting"
        payload = challenge()
        api.call("POST", a, payload)
        api.call("POST", a, payload, expected=428)
        api.call("POST", a + "/confirm", data, expected=409)
        task = api.wait(first, "completed" if decision == "approve" else "failed")
        assert bool(task["diff"]) == (decision == "approve")
        assert not task["preview_diff"]
        api.call("POST", f"/api/tasks/{second}/cancel", {})


def test_expired_challenge_does_not_settle_the_request(serve, monkeypatch):
    import time
    from types import SimpleNamespace
    from agentdeck import server

    with serve(public_url="https://desk.example.org") as api:
        task = api.submit("README")
        item = api.wait(task, "waiting")["approvals"][0]
        path = "/api/approvals/" + item["id"]
        data = {"decision": "approve"}
        check = api.call("POST", path + "/confirm", data)
        monkeypatch.setattr(server, "time", SimpleNamespace(
            time=time.time, monotonic=lambda: time.monotonic() + 65
        ))
        api.call("POST", path, data | check | {"confirm": True}, expected=428)
        assert api.detail(task)["status"] == "waiting"
        api.call("POST", f"/api/tasks/{task}/cancel", {})
