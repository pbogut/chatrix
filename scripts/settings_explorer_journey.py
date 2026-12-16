"""Compare scoped settings edits with the pinned Element Desktop explorer."""
import json
import os
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

SCOPED_SETTINGS = [
    ("showJoinLeaves", "hideJoinLeaves", True),
    ("showRedactions", "hideRedactions", True),
    ("showDisplaynameChanges", "hideDisplaynameChanges", True),
    ("showAvatarChanges", "hideAvatarChanges", True),
    ("showReadReceipts", "hideReadReceipts", True),
    ("showChatEffects", "showChatEffects", True),
    ("Notifications.alwaysShowBadgeCounts", "Notifications.alwaysShowBadgeCounts", False),
]
BOOLEAN_SETTINGS = [
    ("MessageComposerInput.useMarkdown", "MessageComposerInput.useMarkdown", True),
    ("MessageComposerInput.suggestEmoji", "MessageComposerInput.dontSuggestEmoji", True),
    ("MessageComposerInput.autoReplaceEmoji", "MessageComposerInput.autoReplaceEmoji", False),
    ("MessageComposerInput.ctrlEnterToSend", "MessageComposerInput.ctrlEnterToSend", False),
    ("MessageComposerInput.surroundWith", "MessageComposerInput.surroundWith", False),
    ("MessageComposerInput.insertTrailingColon", "MessageComposerInput.insertTrailingColon", True),
    ("scrollToBottomOnMessageSent", "scrollToBottomOnMessageSent", True),
    ("alwaysShowTimestamps", "alwaysShowTimestamps", False),
    ("showTwelveHourTimestamps", "showTwelveHourTimestamps", False),
    ("autoplayGifs", "autoplayGifs", False),
    ("autoplayVideo", "autoplayVideo", False),
    ("TextualBody.enableBigEmoji", "TextualBody.disableBigEmoji", True),
    ("sendTypingNotifications", "dontSendTypingNotifications", True),
    ("showTypingNotifications", "showTypingNotifications", True),
    ("sendReadReceipts", "sendReadReceipts", True),
    ("ctrlFForSearch", "ctrlFForSearch", False),
    ("SpotlightSearch.showNsfwPublicRooms", "SpotlightSearch.showNsfwPublicRooms", False),
    ("RoomList.showSections", "RoomList.showSections", True),
    ("breadcrumbs", "breadcrumbs", True),
    ("useCustomFontSize", "useCustomFontSize", False),
    ("Spaces.allRoomsInHome", "Spaces.allRoomsInHome", False),
    ("developerMode", "developerMode", False),
    ("promptBeforeInviteUnknownUsers", "promptBeforeInviteUnknownUsers", True),
    ("urlPreviewsEnabled", "disable", True),
    ("Pill.shouldShowPillAvatar", "Pill.shouldHidePillAvatar", True),
    ("useOnlyCurrentProfiles", "useOnlyCurrentProfiles", True),
    ("showCodeLineNumbers", "showCodeLineNumbers", True),
    ("expandCodeByDefault", "expandCodeByDefault", False),
    ("enableSyntaxHighlightLanguageDetection", "enableSyntaxHighlightLanguageDetection", False),
]
# Element initializes mention punctuation and Chatrix opens the toolbox by
# enabling developer mode. Avoid waiting for a sync echo of an unchanged write.
ALREADY_ENABLED = {"MessageComposerInput.insertTrailingColon", "developerMode"}
SOUND = {"name":"Harp.wav", "type":"audio/wav", "size":38444, "url":"mxc://example.org/harp"}
# Key, Element's choice, Chatrix's choice, inherited value.
APPEARANCE_SETTINGS = [
    ("layout", "bubble", "irc", "group"),
    ("Images.size", "large", "normal", "normal"),
    ("theme", "light-high-contrast", "dark", "light"),
    ("custom_themes", [{"name":"Fern", "colors":{"sidebar-color":"#21483b"}}],
     [{"name":"Plum", "is_dark":True, "compound":{"--cpd-color-bg-canvas-default":"#372142"}}], []),
    ("RoomList.backgroundImage", "mxc://example.org/fernTile", "mxc://example.org/plumTile", None),
]

def registry():
    inventory = Path(__file__).resolve().parents[1] / "docs" / "element-settings.md"
    return {row.split("`")[1]: row for row in inventory.read_text().splitlines() if row.startswith("| [`")}


def check_linux_explorer(app):
    rows = registry()
    labs = {key for key, row in rows.items() if "Labs:" in row}
    calls = {
        "VideoView.flipVideoHorizontally", "enableLegacyCallsVoip", "webRtcAllowPeerToPeer",
        "webrtc_audiooutput", "webrtc_audioinput", "webrtc_videoinput", "webrtc_audio_autoGainControl",
        "webrtc_audio_echoCancellation", "webrtc_audio_noiseSuppression", "fallbackICEServerAllowed",
        "audioInputMuted", "videoInputMuted", "activeCallRoomIds", "UIFeature.voip", "Developer.elementCallUrl",
    }
    # See "Registry entries without a desktop control" in docs/element-controls.md.
    internal = {"test_setting", "Registration.mobileRegistrationHelper", "feature_sliding_sync"}
    excluded = labs | calls | internal | {"Electron.enableContentProtection"}
    assert excluded <= rows.keys(), excluded - rows.keys()
    expected = rows.keys() - excluded
    app.button_bounds("Refresh settings")
    controls = set(json.loads(app.accessible_controls()))
    shown = controls & rows.keys()
    assert shown == expected, {"missing":expected - shown, "unexpected":shown - expected}
    deployment = {key for key in expected if rows[key].split(" | ")[3] == "config"}
    assert deployment and not {"Edit setting: " + key for key in deployment} & controls
    print(f"PASS: Linux showed {len(shown)} registry keys, including {len(deployment)} deployment settings without Edit buttons. "
          f"Excluded {len(labs)} Labs, {len(calls)} call settings, three internal keys and Windows capture protection.", flush=True)


def element(page):
    from playwright.sync_api import expect
    tile_requests = []
    page.on("request", lambda r: tile_requests.append(r.url) if "fernTile" in r.url or "plumTile" in r.url else None)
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
    # Element can write initial defaults before it has seen the account data.
    # Seed the unrelated fields only once both clients have opened the room.
    Path(os.environ["CHATRIX_EXPLORER_READY"] + "-room").touch()
    expect(page.locator(".mx_EventTile").get_by_text("ExplorerSeeded", exact=True)).to_be_visible(timeout=60000)

    def setting_row(key):
        composer = page.locator(".mx_MessageComposer [contenteditable=true]").first
        composer.fill("/devtools")
        # The account setting for the send shortcut changes during this exchange.
        page.locator(".mx_MessageComposer_sendMessage").first.click()
        page.get_by_text("Settings explorer", exact=True).click()
        if key == "feature_hidebold":
            keys = page.locator(".mx_DevTools_SettingsExplorer_setting")
            rows = registry()
            expect(keys).to_have_count(len(rows))
            shown = set(keys.all_text_contents())
            assert shown == rows.keys(), shown ^ rows.keys()
            print(f"PASS: Element's open explorer matched all {len(shown)} keys in the pinned registry.", flush=True)
        page.locator(".mx_DevTools_SettingsExplorer input").fill(key)
        return page.locator(".mx_DevTools_SettingsExplorer tbody tr").filter(
            has=page.get_by_text(key, exact=True))

    def fields(key):
        setting_row(key).locator(".mx_DevTools_SettingsExplorer_edit").click()
        return page.locator(".mx_DevTools_content textarea")

    def close():
        button = page.get_by_role("button", name="Close dialog", exact=True)
        button.click()
        expect(button).not_to_be_visible()

    for key in ("feature_hidebold", "Notifications.showbold"):
        cells = setting_row(key).locator("td code")
        expect(cells).to_have_count(3)
        values = cells.all_text_contents()[1:]
        print("Element room activity defaults:", key, values, flush=True)
        assert values == (["false", "false"] if key == "feature_hidebold" else ["true", "true"])
        close()
    for key, _, _ in SCOPED_SETTINGS:
        inputs = fields(key)
        inputs.nth(0).fill(json.dumps({"account":True, "room-account":None}))
        inputs.nth(1).fill(json.dumps({"account":False, "room-account":True}))
        page.get_by_role("button", name="Save setting values").click()
        expect(page.get_by_role("button", name="Edit values")).to_be_visible(timeout=60000)
        close()
    inputs = fields("notificationSound")
    inputs.nth(0).fill(json.dumps({"account":False, "room-account":None}))
    inputs.nth(1).fill(json.dumps({"account":SOUND, "room-account":False}))
    page.get_by_role("button", name="Save setting values").click()
    expect(page.get_by_role("button", name="Edit values")).to_be_visible(timeout=60000)
    close()
    for key, chosen, _, default in APPEARANCE_SETTINGS:
        inputs = fields(key)
        inputs.nth(0).fill(json.dumps({"account":default if default is not None else "mxc://example.org/firstTile"}))
        inputs.nth(1).fill(json.dumps({"account":chosen}))
        page.get_by_role("button", name="Save setting values").click()
        expect(page.get_by_role("button", name="Edit values")).to_be_visible(timeout=60000)
        close()
    for key, _, _ in BOOLEAN_SETTINGS:
        print("Element setting:", key, flush=True)
        inputs = fields(key)
        initial = key in ALREADY_ENABLED
        inputs.nth(0).fill(json.dumps({"account":not initial}))
        inputs.nth(1).fill(json.dumps({"account":initial}))
        page.get_by_role("button", name="Save setting values").click()
        expect(page.get_by_role("button", name="Edit values")).to_be_visible(timeout=60000)
        close()
    Path(os.environ["CHATRIX_EXPLORER_READY"]).touch()
    # Chatrix reads both effective values and submits 51 individual scope edits before signalling.
    expect(page.locator(".mx_EventTile").get_by_text("ExplorerUpdated", exact=True)).to_be_visible(timeout=900000)
    for key, _, _ in SCOPED_SETTINGS:
        inputs = fields(key)
        assert json.loads(inputs.nth(0).input_value())["account"] is True, key
        explicit = json.loads(inputs.nth(1).input_value())
        assert explicit["account"] is True and explicit["room-account"] is False, (key, explicit)
        print(f"PASS: Element's explorer wrote account and personal-room {key}, then read the opposite values set through Chatrix's explorer.", flush=True)
        close()
    inputs = fields("notificationSound")
    explicit = json.loads(inputs.nth(1).input_value())
    assert explicit["account"] is False and explicit["room-account"] == SOUND, explicit
    print("PASS: Element set an account sound and the standard room tone, then read the reversed overrides saved by Chatrix.", flush=True)
    close()
    for key, _, chosen, _ in APPEARANCE_SETTINGS:
        inputs = fields(key)
        assert json.loads(inputs.nth(1).input_value())["account"] == chosen, key
        close()
    print("PASS: Element's explorer set Bubbles, Large, high contrast and Fern, then read IRC, normal image size, Dark and the Plum palette from Chatrix.", flush=True)
    expect(page.locator(".mx_MatrixChat--with-avatar")).to_be_visible()
    assert not tile_requests, tile_requests
    assert page.locator(".mx_LeftPanel").first.evaluate("el => getComputedStyle(el).backgroundImage") == "none"
    print("PASS: Element exchanged the room list background URL and marked the panel as having an avatar. It neither fetched the image nor painted a background image.", flush=True)
    for key, _, _ in BOOLEAN_SETTINGS:
        inputs = fields(key)
        assert json.loads(inputs.nth(0).input_value())["account"] is (key not in ALREADY_ENABLED), key
        assert json.loads(inputs.nth(1).input_value())["account"] is (key not in ALREADY_ENABLED), key
        close()
    print(f"PASS: Element's explorer wrote {len(BOOLEAN_SETTINGS)} account settings, then read the opposite values set through Chatrix.", flush=True)


def chatrix(app, server, until, open_element, root):
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")
    room, session = app.selected(), app.session()["session"]
    user, room_id = quote(session["user_id"], safe=""), quote(room, safe="")
    paths = [f"user/{user}/account_data/im.vector.web.settings",
             f"user/{user}/rooms/{room_id}/account_data/im.vector.web.settings"]
    previews = f"user/{user}/account_data/org.matrix.preview_urls"
    def api(path, body=None):
        with urlopen(Request(server + "/_matrix/client/v3/" + path,
                             None if body is None else json.dumps(body).encode(),
                             {"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"},
                             method="GET" if body is None else "PUT")) as response:
            return json.load(response)
    ready = root / "explorer-ready"
    peer = open_element("--settings-explorer", CHATRIX_EXPLORER_READY=str(ready))
    opened = root / "explorer-ready-room"
    until("Element opened the DM", lambda: opened.exists() or peer.poll() is not None, timeout=90)
    assert opened.exists()
    app.type_message("/devtools", left=440)
    app.press_button("Send message")
    app.press_button("Developer mode: off")
    until("developer mode saved", lambda: api(paths[0]).get("developerMode") is True)
    app.press_button("Close")
    app.type_message("ExplorerDraft", left=440)
    api(paths[0], {**api(paths[0]), "org.chatrix.keep":{"nested":17}})
    api(paths[1], {"org.chatrix.keep":{"nested":17}})
    api(previews, {"org.chatrix.keep":{"nested":17}})
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.button_bounds("Settings explorer")
    api(f"rooms/{room_id}/send/m.room.message/explorer-seed", {"msgtype":"m.text", "body":"ExplorerSeeded"})
    # Element opens and saves a separate dialog for each of the 42 settings.
    until("Element wrote scoped settings", lambda: ready.exists() or peer.poll() is not None, timeout=240)
    assert ready.exists()
    assert api(paths[0]).get("developerMode") is True
    app.press_button("Settings explorer")
    check_linux_explorer(app)
    def effective(global_value, room_value, refresh=False):
        def shown():
            statuses = json.loads(app.accessible_controls("--status"))
            def matches_value(prefix, value):
                if isinstance(value, (list, dict)):
                    return any(json.loads(status[len(prefix):]) == value for status in statuses if status.startswith(prefix))
                return prefix + (value if isinstance(value, str) else json.dumps(value)) in statuses
            matches = matches_value("Value: ", global_value) and matches_value("Value in this room: ", room_value)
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
        # The 80 px editor is immediately above Save, even with a list of choices.
        x, y, _, _ = app.button_bounds("Save setting value")
        app.xdo("mousemove", "--window", app.window, x + 24, y - 45, "click", 1)
        app.xdo("key", "ctrl+a", "type", value)
        app.press_button("Save setting value")
        app.button_bounds("Edit " + scope)
    for key, default in (("feature_hidebold", False), ("Notifications.showbold", True)):
        app.press_button(key)
        effective(default, default)
        app.press_button("Back to settings list")
    print("PASS: both explorers showed feature_hidebold false and Notifications.showbold true globally and in the room before any override.", flush=True)
    for key, stored, _ in SCOPED_SETTINGS:
        app.press_button(key)
        effective(False, True, refresh=True)
        assert api(paths[0])[stored] is (key != stored)
        assert api(paths[1])[stored] is (key == stored)
        edit("Account", "true")
        edit("Your account in this room", "false")
        effective(True, False)
        app.press_button("Back to settings list")
    app.press_button("notificationSound")
    effective(SOUND, False, refresh=True)
    edit("Account", "false")
    edit("Your account in this room", json.dumps(SOUND))
    effective(False, SOUND)
    app.press_button("Back to settings list")
    for key, initial, chosen, _ in APPEARANCE_SETTINGS:
        app.press_button(key)
        if key == "theme":
            # The login fixture picked Dark on this device.
            effective("dark", "dark")
            edit("Device", "null")
        effective(initial, initial, refresh=True)
        assert api(paths[0])[key] == initial
        edit("Account", json.dumps(chosen))
        effective(chosen, chosen)
        assert api(paths[0])[key] == chosen
        app.press_button("Back to settings list")
    for key, stored, _ in BOOLEAN_SETTINGS:
        print("Chatrix setting:", key, flush=True)
        app.press_button(key)
        initial = key in ALREADY_ENABLED
        effective(initial, initial, refresh=True)
        path = previews if key == "urlPreviewsEnabled" else paths[0]
        assert api(path)[stored] is (initial if key == stored else not initial)
        edit("Account", json.dumps(not initial))
        effective(not initial, not initial)
        assert api(path)[stored] is (not initial if key == stored else initial)
        app.press_button("Back to settings list")
    api(f"rooms/{room_id}/send/m.room.message/explorer-sync", {"msgtype":"m.text", "body":"ExplorerUpdated"})
    assert peer.wait(timeout=240) == 0
    app.press_button("notificationSound")
    edit("Your account in this room", "null")
    edit("Account", "null")
    effective(False, False)
    assert all("notificationSound" not in api(path) for path in paths)
    app.press_button("Back to settings list")
    for key, _, _, default in APPEARANCE_SETTINGS:
        app.press_button(key)
        edit("Account", "null")
        effective(default, default)
        assert key not in api(paths[0])
        if key == "RoomList.backgroundImage":
            app.press_button("Edit Device")
            app.click("JSON", dy=34)
            app.xdo("key", "ctrl+a", "type", json.dumps("https://example.org/image"))
            app.press_button("Save setting value")
            app.see("Matrix")
            app.press_button("Cancel setting edit")
            edit("Device", json.dumps("mxc://example.org/localTile"))
            effective("mxc://example.org/localTile", "mxc://example.org/localTile")
            assert key not in api(paths[0])
        app.press_button("Back to settings list")
    for key, stored, default in BOOLEAN_SETTINGS:
        app.press_button(key)
        if key in ("breadcrumbs", "useCustomFontSize"):
            edit("Device", "false")
            effective(False, False)
            assert api(paths[0])[stored] is True
            edit("Device", "true")
        edit("Account", "null")
        expected = True if key in ("breadcrumbs", "useCustomFontSize") else default
        effective(expected, expected)
        assert stored not in api(previews if key == "urlPreviewsEnabled" else paths[0])
        app.press_button("Back to settings list")
    assert api(previews) == {"org.chatrix.keep":{"nested":17}}
    print("PASS: both explorers exchanged inverse account link previews through org.matrix.preview_urls. Reset kept the nested field.", flush=True)
    for key, stored, default in SCOPED_SETTINGS:
        app.press_button(key)
        edit("Your account in this room", "null")
        effective(True, True)
        assert stored not in api(paths[1]) and api(paths[0])[stored] is (key == stored)
        edit("Account", "null")
        effective(default, default)
        for path in paths:
            value = api(path)
            assert stored not in value and value["org.chatrix.keep"] == {"nested":17}, value
        app.press_button("Back to settings list")
    app.press_button("Close")
    app.see("ExplorerDraft", left=440)
    print("PASS: Chatrix displayed Element's account and room overrides, changed both through its explorer and reset them without losing unrelated fields or the chat draft.", flush=True)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    config = app.config / "config.json"
    deployment = json.loads(config.read_text()) if config.exists() else {}
    deployment.setdefault("setting_defaults", {})["UIFeature.widgets"] = False
    deployment["setting_defaults"]["developerMode"] = True
    deployment["setting_defaults"].update(breadcrumbs=False, useCustomFontSize=False)
    deployment["setting_defaults"]["RoomList.backgroundImage"] = "mxc://example.org/deploymentTile"
    config.write_text(json.dumps(deployment))
    app.start()
    app.see("ExplorerDraft", left=440)
    app.composer_menu()
    assert "Stickers" not in json.loads(app.accessible_controls())
    app.close_composer_menu()
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.press_button("Settings explorer")
    for key in ("breadcrumbs", "useCustomFontSize"):
        app.press_button(key)
        effective(True, True)
        edit("Device", "null")
        effective(False, False)
        app.press_button("Back to settings list")
    print("PASS: breadcrumbs and useCustomFontSize retained device overrides through account reset and restart. Reset exposed the deployment values.", flush=True)
    app.press_button("RoomList.backgroundImage")
    effective("mxc://example.org/localTile", "mxc://example.org/localTile")
    edit("Device", "null")
    effective("mxc://example.org/deploymentTile", "mxc://example.org/deploymentTile")
    app.press_button("Back to settings list")
    print("PASS: the background editor rejected HTTPS. The local Matrix URL survived restart without syncing. Reset revealed the deployment URL.", flush=True)
    for feature, enabled in (("widgets", False), ("timelineEnableRelativeDates", True), ("advancedSettings", True)):
        app.press_button("UIFeature." + feature)
        effective(enabled, enabled)
        assert not any(name.startswith("Edit ") for name in json.loads(app.accessible_controls()))
        app.press_button("Back to settings list")
    print("PASS: the explorer showed the deployment's widget restriction and the default date and advanced settings without offering editors.", flush=True)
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
    app.composer_menu()
    app.button_bounds("Create poll")
    assert "Stickers" not in json.loads(app.accessible_controls())
    app.close_composer_menu()
    app.see("ExplorerDraft", left=440)
    print("PASS: disabling widgets locked the explorer's sticker setting and hid Stickers after restart. Poll remained editable and the draft survived.", flush=True)
