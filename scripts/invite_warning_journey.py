"""Invite known and undisclosed profiles from another room's context menu."""
import json
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data


def element(page):
    from playwright.sync_api import expect

    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_text("Preferences", exact=True).first.click()
    label = "Prompt before sending invites to potentially invalid matrix IDs"
    toggle = dialog.get_by_role("switch", name=label)
    expect(toggle).to_be_checked()
    Path(os.environ["CHATRIX_INVITE_READY"]).touch()
    expect(toggle).not_to_be_checked(timeout=90000)
    for _ in range(450):
        if Path(os.environ["CHATRIX_INVITE_RESET"]).exists():
            break
        page.wait_for_timeout(200)
    assert Path(os.environ["CHATRIX_INVITE_RESET"]).exists()
    dialog.get_by_text(label, exact=True).click()
    expect(toggle).to_be_checked()
    print("PASS: Element saw the saved opt-out and turned invitation warnings back on.", flush=True)


def run(app, server, until, open_element, new_desktop):
    session = app.session()["session"]
    event, key = "im.vector.web.settings", "promptBeforeInviteUnknownUsers"
    def api(path, body=None):
        req = Request(server + "/_matrix/client/v3/" + path,
                      data=None if body is None else json.dumps(body).encode(),
                      headers={"Content-Type": "application/json", "Authorization": "Bearer " + session["access_token"]})
        with urlopen(req, timeout=10) as response:
            return json.load(response)

    # Let Element finish writing its initial defaults before making account edits.
    ready, reset = app.config / "invite-ready", app.config / "invite-reset"
    peer = open_element("--invite-warning", CHATRIX_INVITE_READY=str(ready), CHATRIX_INVITE_RESET=str(reset))
    until("Element opened invitation preferences", lambda: ready.exists() or peer.poll() is not None, timeout=90)
    assert ready.exists()
    saved = {**account_data(server, session, event), "other": {"keep": True}}
    account_data(server, session, event, saved)
    room = api("createRoom", {"name": "Yarrow", "preset": "private_chat"})["room_id"]
    def invited():
        return {e["state_key"] for e in api("rooms/" + quote(room, safe="") + "/members?membership=invite")["chunk"]}

    app.click("Close", left=800)
    app.type_message("InviteDraft", left=440)
    original = app.selected()
    def open_form():
        row = app.see("Yarrow", left=70, right=438)
        app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
        app.click("Invite", left=70, right=438)
    def enter(user):
        app.click("Name", left=70, right=438)
        app.xdo("type", "@" + user + ":chatrix.test")
        app.press_button("Send invitation")
    open_form()
    enter("bob")
    until("known profile invited without a prompt", lambda: "@bob:chatrix.test" in invited())
    enter("fern")
    app.see("private")
    app.press_button("Close")
    app.see("cancelled", left=70, right=438)
    assert "@fern:chatrix.test" not in invited() and key not in account_data(server, session, event)
    app.press_button("Send invitation")
    app.press_button("Invite anyway")
    until("one-time invitation arrived", lambda: "@fern:chatrix.test" in invited())
    assert key not in account_data(server, session, event)
    enter("mint")
    app.press_button("Invite anyway and never warn me again")
    until("permanent choice invited the selected user", lambda: "@mint:chatrix.test" in invited())
    assert account_data(server, session, event)[key] is False and app.selected() == original
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("InviteDraft", left=440)
    open_form()
    enter("sage")
    until("another hidden profile invited without a prompt", lambda: "@sage:chatrix.test" in invited())
    app.open_settings()
    app.press_button("Preferences")
    until("warning remains off", lambda: "Prompt before inviting unknown users: off" in json.loads(app.accessible_controls()))
    reset.touch()
    until("warning re-enabled from Element", lambda: "Prompt before inviting unknown users: on" in json.loads(app.accessible_controls()), timeout=90)
    assert peer.wait(timeout=30) == 0
    app.press_button("Restore default invitation warning")
    until("only the override was removed", lambda: key not in account_data(server, session, event))
    assert account_data(server, session, event)["other"] == {"keep": True}
    app.press_button("Back to chat")
    app.see("InviteDraft", left=440)
    print("PASS: Close sent no invitation. Invite anyway sent once. Never warn persisted across restart and allowed another hidden profile. Reset preserved the draft and unrelated settings.", flush=True)

    garden = api("createRoom", {"name": "Marjoram", "preset": "private_chat"})["room_id"]
    app.click("Close", left=70, right=438)
    app.click("All", right=68)
    app.press_button("Marjoram")
    until("command room selected", lambda: app.selected() == garden)
    command = "/invite @fern:chatrix.test Field survey"
    app.type_message(command, left=440)
    app.press_button("Send message")
    app.see("private")
    app.press_button("Close")
    app.see("survey", left=440)
    members = "rooms/" + quote(garden, safe="") + "/members?membership=invite"
    assert not api(members)["chunk"]
    app.press_button("Send message")
    app.press_button("Invite anyway")
    invited_fern = until("Fern's invitation", lambda: next((e for e in api(members)["chunk"]
                         if e["state_key"] == "@fern:chatrix.test"), None))
    assert invited_fern["content"]["reason"] == "Field survey"
    assert key not in account_data(server, session, event)
    app.click("All", right=68)
    app.click("Encrypted", left=70, right=438)
    app.see("InviteDraft", left=440)
    print("PASS: cancelling /invite kept the command in its composer. Confirming invited Fern with the supplied reason and preserved the workshop draft.", flush=True)

    app.open_settings()
    app.press_button("Preferences")
    app.press_button("Prompt before inviting unknown users on this device: on")
    app.button_bounds("Use account invitation warning")
    app.press_button("Back to chat")
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("InviteDraft", left=440)
    laptop = new_desktop()
    laptop.sign_in("alice")
    for device in (laptop, app):
        device.press_button("Marjoram")
        until("Marjoram open", lambda: device.selected() == garden)
        device.type_room_draft("/invite @mint:chatrix.test")
        device.press_button("Send message")
        if device is laptop:
            device.button_bounds("Invite anyway")
            device.press_button("Close")
            assert not any(e["state_key"] == "@mint:chatrix.test" for e in api(members)["chunk"])
    until("only the opted-out device sent directly", lambda: any(
        e["state_key"] == "@mint:chatrix.test" for e in api(members)["chunk"]))
    assert key not in account_data(server, session, event)
    app.open_settings()
    app.press_button("Preferences")
    app.button_bounds("Prompt before inviting unknown users: on")
    app.button_bounds("Prompt before inviting unknown users on this device: off")
    app.press_button("Use account invitation warning")
    app.press_button("Back to chat")
    app.type_room_draft("/invite @sage:chatrix.test")
    app.press_button("Send message")
    app.button_bounds("Invite anyway")
    app.press_button("Close")
    assert not any(e["state_key"] == "@sage:chatrix.test" for e in api(members)["chunk"])
    print("PASS: after restart only the opted-out device invited Mint without prompting. Reset restored the warning for Sage and cancellation sent nothing.", flush=True)
