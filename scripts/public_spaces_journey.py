"""Compare the deployment's private-only space creation in both clients."""
import json
import shutil
from urllib.parse import quote
from urllib.request import Request, urlopen


def api(server, token, path):
    with urlopen(Request(server + "/_matrix/client/v3/" + path,
                         headers={"Authorization": "Bearer " + token}), timeout=10) as response:
        return json.load(response)


def element(page, server, session):
    from playwright.sync_api import expect
    page.locator(".mx_SpaceButton_new").click()
    menu = page.locator(".mx_SpaceCreateMenu_wrapper")
    expect(menu.locator('input[name="spaceName"]')).to_be_visible()
    expect(menu.get_by_role("button", name="Public", exact=True)).to_have_count(0)
    expect(menu.get_by_role("button", name="Go back", exact=True)).to_have_count(0)
    menu.locator('input[name="spaceName"]').fill("Lily")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/createRoom")) as response:
        menu.get_by_role("button", name="Create", exact=True).click()
    room = response.value.json()["room_id"]
    state = api(server, session["access_token"], "rooms/" + quote(room, safe="") + "/state")
    assert any(e["type"] == "m.room.join_rules" and e["content"]["join_rule"] == "invite" for e in state)
    assert not any(e["type"] == "m.room.canonical_alias" for e in state)
    print("PASS: Element skipped public-space selection and created private Lily without a public alias.", flush=True)


def chatrix(app, server, until, other):
    token = app.session()["session"]["access_token"]
    app.type_message("FoxgloveDraft")
    deployment = app.config / "config.json"
    config = json.loads(deployment.read_text()) if deployment.exists() else {}
    def restart(allowed):
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        defaults = config.setdefault("setting_defaults", {})
        if allowed is None:
            defaults.pop("UIFeature.allowCreatingPublicSpaces", None)
        else:
            defaults["UIFeature.allowCreatingPublicSpaces"] = allowed
        deployment.write_text(json.dumps(config))
        app.start()
        app.see("FoxgloveDraft", left=440)
    def form():
        app.press_button("Create space")
        app.see("Private", left=70, right=438)
    def name(value):
        app.click("name", left=70, right=438)
        app.xdo("type", value)
    def joined():
        return set(api(server, token, "joined_rooms")["joined_rooms"])
    restart(False)
    form()
    assert "Space visibility: private" not in json.loads(app.accessible_controls())
    assert not any(w["text"].lower() in ("public", "localpart") for w in app.words(region=(70, 438)))
    name("Holly")
    before = joined()
    app.press_button("Save space")
    room = until("created private Holly", lambda: next(iter(joined() - before), None))
    state = api(server, token, "rooms/" + quote(room, safe="") + "/state")
    assert any(e["type"] == "m.room.join_rules" and e["content"]["join_rule"] == "invite" for e in state)
    assert not any(e["type"] == "m.room.canonical_alias" for e in state)
    restart(False)
    form()
    assert "Space visibility: private" not in json.loads(app.accessible_controls())
    app.press_button("Cancel space creation")
    personal = app.config / "mods/rooms"
    shutil.copytree(app.config / "shipped/mods/rooms", personal)
    source = personal / "main.js"
    original = source.read_text()
    source.write_text(original.replace("await createSpace(this.spaceName.value(), this.spacePublic,",
                                       "await createSpace(this.spaceName.value(), true,"))
    restart(False)
    form()
    name("Forbidden")
    before = joined()
    app.press_button("Save space")
    app.see("disabled", left=70, right=438)
    assert joined() == before
    app.press_button("Cancel space creation")
    source.write_text(original)
    peer = other()
    peer.sign_in("alice")
    peer.press_button("Create space")
    peer.see("Private", left=70, right=438)
    peer.press_button("Space visibility: private")
    peer.see("Public", left=70, right=438)
    restart(None)
    form()
    app.press_button("Space visibility: private")
    app.see("Public", left=70, right=438)
    app.press_button("Cancel space creation")
    app.see("FoxgloveDraft", left=440)
    print("PASS: Chatrix's deployment disabled public spaces across restart. Private Holly was created; a personal mod's public request failed without creating a room. Another device kept public creation, and removing the deployment key restored it with the draft intact.", flush=True)
