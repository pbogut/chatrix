"""Compare scoped settings edits with the pinned Element Desktop explorer."""
import json
import os
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

BOOLEAN_SETTINGS = [
    ("MessageComposerInput.useMarkdown", "MessageComposerInput.useMarkdown", True),
    ("MessageComposerInput.suggestEmoji", "MessageComposerInput.dontSuggestEmoji", True),
    ("MessageComposerInput.autoReplaceEmoji", "MessageComposerInput.autoReplaceEmoji", False),
    ("MessageComposerInput.ctrlEnterToSend", "MessageComposerInput.ctrlEnterToSend", False),
    ("MessageComposerInput.surroundWith", "MessageComposerInput.surroundWith", False),
    ("MessageComposerInput.insertTrailingColon", "MessageComposerInput.insertTrailingColon", True),
    ("scrollToBottomOnMessageSent", "scrollToBottomOnMessageSent", True),
    ("autoplayGifs", "autoplayGifs", False),
    ("autoplayVideo", "autoplayVideo", False),
    ("Pill.shouldShowPillAvatar", "Pill.shouldHidePillAvatar", True),
    ("useOnlyCurrentProfiles", "useOnlyCurrentProfiles", True),
    ("showCodeLineNumbers", "showCodeLineNumbers", True),
    ("expandCodeByDefault", "expandCodeByDefault", False),
    ("enableSyntaxHighlightLanguageDetection", "enableSyntaxHighlightLanguageDetection", False),
]
MENTION_PUNCTUATION = "MessageComposerInput.insertTrailingColon"

def element(page):
    from playwright.sync_api import expect
    page.on("requestfailed", lambda request: print(
        "Element request failed:", request.method, urlsplit(request.url).path, request.failure, flush=True))
    page.on("response", lambda response: print(
        "Element HTTP error:", response.status, urlsplit(response.url).path, flush=True)
        if response.status >= 400 and "/_matrix/client/" in response.url else None)
    page.on("pageerror", lambda error: print("Element page error:", str(error), flush=True))
    page.keyboard.press("Control+k")
    page.keyboard.type("Workshop DM")
    page.locator(".mx_SpotlightDialog_option").filter(has_text="Workshop DM").first.wait_for()
    page.keyboard.press("Enter")
    expect(page.locator(".mx_RoomHeader")).to_contain_text("Workshop DM")

    def fields(key="showJoinLeaves", ctrl_enter=False):
        composer = page.locator(".mx_MessageComposer [contenteditable=true]").first
        composer.fill("/devtools")
        composer.press("Control+Enter" if ctrl_enter else "Enter")
        page.get_by_text("Settings explorer", exact=True).click()
        page.locator(".mx_DevTools_SettingsExplorer input").fill(key)
        page.locator(".mx_DevTools_SettingsExplorer_edit").click()
        return page.locator(".mx_DevTools_content textarea")

    def close():
        button = page.get_by_role("button", name="Close dialog", exact=True)
        button.click()
        expect(button).not_to_be_visible()

    inputs = fields()
    inputs.nth(0).fill(json.dumps({"account":True, "room-account":None}))
    inputs.nth(1).fill(json.dumps({"account":False, "room-account":True}))
    page.get_by_role("button", name="Save setting values").click()
    expect(page.get_by_role("button", name="Edit values")).to_be_visible(timeout=60000)
    close()
    for key, _, _ in BOOLEAN_SETTINGS:
        print("Element setting:", key, flush=True)
        inputs = fields(key)
        # Element rewrites missing mention punctuation to true while handling sync.
        # Change it to false, then true. Null and unchanged writes can wait forever
        # for the setter's sync echo. Other keys start without an account override.
        initial = key == MENTION_PUNCTUATION
        inputs.nth(0).fill(json.dumps({"account":not initial}))
        inputs.nth(1).fill(json.dumps({"account":initial}))
        page.get_by_role("button", name="Save setting values").click()
        expect(page.get_by_role("button", name="Edit values")).to_be_visible(timeout=60000)
        close()
    Path(os.environ["CHATRIX_EXPLORER_READY"]).touch()
    expect(page.locator(".mx_EventTile").get_by_text("ExplorerUpdated", exact=True)).to_be_visible(timeout=120000)
    inputs = fields(ctrl_enter=True)
    assert json.loads(inputs.nth(0).input_value())["account"] is True
    explicit = json.loads(inputs.nth(1).input_value())
    assert explicit["account"] is True and explicit["room-account"] is False, explicit
    print("PASS: Element's explorer wrote account and personal-room visibility, then read the opposite values set through Chatrix's explorer.", flush=True)
    close()
    for key, _, _ in BOOLEAN_SETTINGS:
        inputs = fields(key, ctrl_enter=True)
        assert json.loads(inputs.nth(0).input_value())["account"] is (key != MENTION_PUNCTUATION), key
        assert json.loads(inputs.nth(1).input_value())["account"] is (key != MENTION_PUNCTUATION), key
        close()
    print(f"PASS: Element's explorer wrote all {len(BOOLEAN_SETTINGS)} composer, media, profile and code settings, then read the opposite account values set through Chatrix.", flush=True)


def chatrix(app, server, until, open_element, root):
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")
    room, session = app.selected(), app.session()["session"]
    user, room_id = quote(session["user_id"], safe=""), quote(room, safe="")
    paths = [f"user/{user}/account_data/im.vector.web.settings",
             f"user/{user}/rooms/{room_id}/account_data/im.vector.web.settings"]
    def api(path, body=None):
        with urlopen(Request(server + "/_matrix/client/v3/" + path,
                             None if body is None else json.dumps(body).encode(),
                             {"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"},
                             method="GET" if body is None else "PUT")) as response:
            return json.load(response)
    app.type_message("/devtools", left=440)
    app.press_button("Send message")
    app.press_button("Developer mode: off")
    until("developer mode saved", lambda: api(paths[0]).get("developerMode") is True)
    app.press_button("Close")
    app.type_message("ExplorerDraft", left=440)
    api(paths[0], {**api(paths[0]), "org.chatrix.keep":{"nested":17}})
    api(paths[1], {"org.chatrix.keep":{"nested":17}})
    ready = root / "explorer-ready"
    peer = open_element("--settings-explorer", CHATRIX_EXPLORER_READY=str(ready))
    until("Element wrote scoped settings", lambda: ready.exists() or peer.poll() is not None, timeout=90)
    assert ready.exists()
    app.press_button("Quick settings")
    app.button_bounds("Developer tools")
    app.press_button("Developer tools")
    app.press_button("Settings explorer")
    app.press_button("showJoinLeaves")
    def effective(global_value, room_value, refresh=False):
        def shown():
            matches = {
                "Value: " + str(global_value).lower(), "Value in this room: " + str(room_value).lower()
            }.issubset(set(json.loads(app.accessible_controls("--status"))))
            if not matches and refresh:
                app.press_button("Refresh settings")
                app.button_bounds("Edit Account")
            return matches
        try:
            until("displayed global and room values", shown)
        except AssertionError:
            print("Explorer displayed values:", app.accessible_controls("--status"), flush=True)
            app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/explorer-failure.png")
            raise
    def edit(scope, value):
        app.press_button("Edit " + scope)
        app.click("JSON", dy=34)
        app.xdo("key", "ctrl+a", "type", value)
        app.press_button("Save setting value")
        app.button_bounds("Edit " + scope)
    effective(False, True, refresh=True)
    edit("Account", "true")
    edit("Your account in this room", "false")
    effective(True, False)
    for key, stored, _ in BOOLEAN_SETTINGS:
        app.press_button("Back to settings list")
        app.press_button(key)
        initial = key == MENTION_PUNCTUATION
        effective(initial, initial, refresh=True)
        edit("Account", json.dumps(not initial))
        effective(not initial, not initial)
        assert api(paths[0])[stored] is (not initial if key == stored else initial)
    api(f"rooms/{room_id}/send/m.room.message/explorer-sync", {"msgtype":"m.text", "body":"ExplorerUpdated"})
    assert peer.wait(timeout=60) == 0
    for key, stored, default in BOOLEAN_SETTINGS:
        app.press_button("Back to settings list")
        app.press_button(key)
        edit("Account", "null")
        effective(default, default)
        assert stored not in api(paths[0])
    app.press_button("Back to settings list")
    app.press_button("showJoinLeaves")
    for scope in ("Your account in this room", "Account"):
        edit(scope, "null")
    effective(True, True)
    for path in paths:
        value = api(path)
        assert "hideJoinLeaves" not in value and value["org.chatrix.keep"] == {"nested":17}, value
    app.press_button("Close")
    app.see("ExplorerDraft", left=440)
    print("PASS: Chatrix displayed Element's account and room overrides, changed both through its explorer and reset them without losing unrelated fields or the chat draft.", flush=True)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    config = app.config / "config.json"
    deployment = json.loads(config.read_text()) if config.exists() else {}
    deployment.setdefault("setting_defaults", {})["UIFeature.widgets"] = False
    config.write_text(json.dumps(deployment))
    app.start()
    app.see("ExplorerDraft", left=440)
    assert "Stickers" not in json.loads(app.accessible_controls())
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.press_button("Settings explorer")
    app.press_button("MessageComposerInput.showStickersButton")
    effective(False, False)
    assert not any(name.startswith("Edit ") for name in json.loads(app.accessible_controls()))
    app.see("disabled")
    app.press_button("Back to settings list")
    app.press_button("MessageComposerInput.showPollsButton")
    effective(True, True)
    app.button_bounds("Edit Device")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/explorer-composer.png")
    app.press_button("Close")
    app.button_bounds("Create poll")
    app.see("ExplorerDraft", left=440)
    print("PASS: disabling widgets locked the explorer's sticker setting and hid Stickers after restart. Poll remained editable and the draft survived.", flush=True)
