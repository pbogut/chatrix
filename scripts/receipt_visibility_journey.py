"""Check personal receipt visibility without changing receipt delivery."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, new_desktop, server, until):
    for app in (alice, bob):
        app.click("DM", left=70, right=438)
        app.button_bounds("Room info: Workshop DM")
    alice.send("Sedge")
    bob.see("Sedge", left=440)
    room = alice.selected()
    session = alice.session()["session"]
    user = quote(session["user_id"], safe="")
    settings = "im.vector.web.settings"
    account = f"user/{user}/account_data/{settings}"
    personal = f"user/{user}/rooms/{quote(room, safe='')}/account_data/{settings}"
    shared = f"rooms/{quote(room, safe='')}/state/{settings}/"

    def api(path, data=None):
        with urlopen(Request(server + "/_matrix/client/v3/" + path,
                             data=None if data is None else json.dumps(data).encode(),
                             method="GET" if data is None else "PUT",
                             headers={"Authorization":"Bearer " + session["access_token"],
                                      "Content-Type":"application/json"})) as response:
            return json.load(response)

    def visible(app):
        text = app.see("Sedge", left=440)
        y = int(text["top"]) + int(text["height"])
        return app.color_area((42, 191, 206), f"355x29+440+{y}") > 62

    def check(shown, app=alice):
        until(f"{app.name} receipt visible={shown}", lambda: visible(app) == shown)

    def edit(scope, choice):
        if scope == "device":
            alice.open_settings()
            alice.press_button("Preferences")
            alice.press_button("Device timeline overrides")
        else:
            alice.press_button("Open room settings")
            alice.press_button("Timeline visibility")
            if scope == "roomDevice":
                alice.press_button("Edit overrides for this room on this device")
        alice.press_button(choice + ": Read receipts")
        if scope == "personal":
            expected = {"Show":False, "Hide":True, "Inherit":None}[choice]
            until("saved personal receipt override", lambda: api(personal).get("hideReadReceipts") is expected)
        alice.press_button("Back to chat")
        alice.button_bounds("Send message")

    check(True)
    api(shared, {"hideReadReceipts":True, "other":{"keep":"shared"}})
    api(personal, {"other":{"keep":"personal"}})
    alice.press_button("Open room settings")
    alice.press_button("Timeline visibility")
    alice.press_button("Edit shared room defaults")
    assert "Hide: Read receipts" not in json.loads(alice.accessible_controls())
    alice.press_button("Back to chat")
    alice.button_bounds("Send message")
    check(True)
    alice.open_settings()
    alice.press_button("Preferences")
    alice.press_button("Show read receipts: on")
    until("account receipt visibility hidden", lambda: api(account).get("hideReadReceipts") is True)
    alice.press_button("Back to chat")
    alice.button_bounds("Send message")
    check(False)
    edit("personal", "Show")
    check(True)
    edit("personal", "Hide")
    check(False)
    edit("roomDevice", "Show")
    check(True)

    laptop = new_desktop()
    laptop.login("alice")
    laptop.click("DM", left=70, right=438)
    laptop.button_bounds("Room info: Workshop DM")
    check(False, laptop)
    edit("device", "Hide")
    check(False)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.button_bounds("Room info: Workshop DM")
    check(False)
    edit("device", "Inherit")
    check(True)
    check(False, laptop)
    edit("roomDevice", "Inherit")
    check(False)
    edit("personal", "Inherit")
    check(False)
    assert api(personal) == {"other":{"keep":"personal"}}
    alice.open_settings()
    alice.press_button("Preferences")
    alice.press_button("Restore default receipt visibility")
    until("account receipt visibility inherited", lambda: "hideReadReceipts" not in api(account))
    alice.press_button("Back to chat")
    alice.button_bounds("Send message")
    check(True)
    check(True, laptop)
    assert api(shared) == {"hideReadReceipts":True, "other":{"keep":"shared"}}
    print("PASS: receipt visibility followed device, room-device, personal-room and account precedence. Restart kept the device override; each reset restored inheritance. A second device stayed independent, shared state had no effect and unrelated keys survived.", flush=True)
