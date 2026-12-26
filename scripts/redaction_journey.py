"""Check the removed-message placeholder against Element's account setting."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data
from timeline_visibility_journey import open_dm, room_overrides


LABEL = "Show a placeholder for removed messages"


def element(page):
    from playwright.sync_api import expect

    def preferences():
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        dialog = page.locator(".mx_UserSettingsDialog")
        dialog.get_by_text("Preferences", exact=True).first.click()
        return dialog

    removed = page.locator(".mx_EventTile[data-event-id]").filter(has=page.locator(".mx_RedactedBody"))
    neighbour = page.get_by_text("Marjoram", exact=True)
    expect(neighbour).to_be_visible()
    expect(removed).to_have_count(1)
    dialog = preferences()
    expect(dialog.get_by_role("switch", name=LABEL)).to_be_checked()
    dialog.get_by_text(LABEL, exact=True).click()
    expect(dialog.get_by_role("switch", name=LABEL)).not_to_be_checked()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(removed).to_have_count(0)
    expect(neighbour).to_be_visible()
    expect(removed).to_have_count(1, timeout=100000)
    dialog = preferences()
    expect(dialog.get_by_role("switch", name=LABEL)).to_be_checked()
    print("PASS: Element hid the redacted event and showed it again after Chatrix reset the account preference.", flush=True)


def chatrix(alice, until, open_element, server, new_desktop):
    alice.click("Close", left=800)
    alice.click("DM", left=70, right=438)
    alice.see("DM", left=440)
    session = alice.session()["session"]
    path = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="")

    def put(endpoint, content):
        req = Request(path + endpoint, method="PUT", data=json.dumps(content).encode(),
                      headers={"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"})
        with urlopen(req, timeout=10) as response:
            return json.load(response)["event_id"]

    event = put("/send/m.room.message/removed", {"msgtype":"m.text", "body":"Borage"})
    put("/send/m.room.message/kept", {"msgtype":"m.text", "body":"Marjoram"})
    alice.see("Borage", left=440)
    put("/redact/" + quote(event, safe="") + "/remove", {})
    alice.see("removed", left=440)
    alice.type_message("HerbDraft", left=440)
    peer = open_element("--redactions", CHATRIX_TEST_ROOM=alice.selected())

    def placeholder(shown=False, app=alice):
        words = [w["text"] for w in app.words() if int(w["left"]) > 440]
        return "Marjoram" in words and "Borage" not in words and ("removed" in words) == shown

    until("Element hid Chatrix's placeholder", placeholder, timeout=90)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("HerbDraft", left=440)
    until("hidden placeholder after restart", placeholder)
    alice.open_settings()
    alice.press_button("Preferences")
    alice.button_bounds(LABEL + ": off")
    settings = "im.vector.web.settings"
    previous = account_data(server, session, settings)
    assert previous["hideRedactions"] is True
    account_data(server, session, settings, {**previous, "other":{"keep":True}})
    alice.press_button("Restore default removed message visibility")
    until("reset removed only the override", lambda: (s := account_data(server, session, settings))
          and "hideRedactions" not in s and s["other"] == {"keep":True})
    alice.press_button("Back to chat")
    alice.see("removed", left=440)
    alice.see("Marjoram", left=440)
    assert peer.wait(timeout=60) == 0
    print("PASS: a remote redaction replaced the message in place. Hiding it survived restart; reset restored the placeholder beside its neighbour and kept the draft.", flush=True)

    laptop = new_desktop()
    open_dm(laptop)
    def check(shown, synced):
        until(f"removed message beside Marjoram: {shown}", lambda: placeholder(shown))
        until(f"laptop placeholder: {synced}", lambda: placeholder(synced, laptop))

    room_overrides(alice, server, until, "Removed messages", "hideRedactions", check)
    alice.see("HerbDraft", left=440)
