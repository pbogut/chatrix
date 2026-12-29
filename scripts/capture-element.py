"""Capture the installed Element Desktop against the disposable Synapse fixture."""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright


def upload_image(page, sample, size, color):
    room = page.locator(".mx_RoomView_body")
    subprocess.run(["convert", "-size", size, "xc:" + color, str(sample)], check=True)
    # The packaged Desktop build strips Playwright test IDs. Drop a File on
    # the room using the same DataTransfer as dragging it from a file manager.
    transfer = page.evaluate_handle("""([base64, name]) => {
        const file = new File([Uint8Array.from(atob(base64), c => c.charCodeAt(0))],
                              name, {type: 'image/png'});
        const dt = new DataTransfer();
        dt.items.add(file);
        return dt;
    }""", [base64.b64encode(sample.read_bytes()).decode(), sample.name])
    room.dispatch_event("drop", {"dataTransfer": transfer})
    page.locator(".mx_Dialog").get_by_role("button", name="Upload", exact=True).click()


def exchange_image(page, root, output):
    upload_image(page, root / "indigo.png", "64x64", "#7146a4")
    # Element can stay at the room introduction after the first upload.
    # Bring the incoming tile into view so its encrypted thumbnail loads.
    ochre = page.locator(".mx_EventTile").filter(has_text="Ochre").last
    ochre.scroll_into_view_if_needed(timeout=90000)
    # The return image is only present after Chatrix decrypts our image and
    # sends its response. Sample the decoded image actually used by Element.
    page.wait_for_function("""() => {
        for (const img of document.querySelectorAll('.mx_EventTile img')) {
            if (!img.complete || !img.naturalWidth) continue;
            const canvas = document.createElement('canvas');
            if (img.naturalWidth !== 360 || img.naturalHeight !== 200) continue;
            canvas.width = 360;
            canvas.height = 200;
            const ctx = canvas.getContext('2d');
            try {
                ctx.drawImage(img, 0, 0);
                const rgb = (x, y) => ctx.getImageData(x, y, 1, 1).data.slice(0, 3).join();
                if (rgb(20, 20) === "183,93,41" && rgb(120, 75) === "32,191,96") return true;
            } catch {}
        }
        return false;
    }""", timeout=90000)
    page.screenshot(path=str(output / "element-received-ochre.png"))
    print("PASS: Element displayed Chatrix's decrypted ochre image", flush=True)
    sticker = page.locator(".mx_MStickerBody_wrapper")
    expect(sticker).to_be_visible(timeout=90000)
    # A sticker can use a cross-origin media URL. Sample its displayed pixels.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        shot = sticker.screenshot(path=output / "element-received-hibiscus.png")
        pixels = subprocess.run(["convert", "png:-", "-depth", "8", "rgb:-"], input=shot,
                                capture_output=True, check=True).stdout
        if pixels.count(bytes((204, 66, 113))) >= 250:
            break
    else:
        raise AssertionError("Element did not display the forwarded hibiscus sticker")
    print("PASS: Element rendered the sticker forwarded from Chatrix into the encrypted room.", flush=True)
    page.locator(".mx_MessageComposer_buttonMenu").click()
    page.get_by_text("Voice Message", exact=True).click()
    stop = page.get_by_role("button", name="Stop recording")
    stop.wait_for()
    page.locator(".mx_MessageComposer").get_by_text(re.compile(r"^0+:0[2-9]$")).first.wait_for()
    stop.click()
    page.get_by_role("button", name="Send voice message", exact=True).click()
    page.locator(".mx_RoomView_body").get_by_text("Heard", exact=True).wait_for(timeout=90000)
    print("PASS: Chatrix played the voice message recorded and sent in Element Desktop.", flush=True)
    clips = page.locator(".mx_MVoiceMessageBody")
    expect(clips).to_have_count(2, timeout=90000)
    page.evaluate("""() => {
        const start = AudioBufferSourceNode.prototype.start;
        AudioBufferSourceNode.prototype.start = function(...args) {
            const buffer = this.buffer;
            if (buffer) {
                const samples = buffer.getChannelData(0);
                let last = 0, matches = 0;
                for (let i = 1; i < samples.length; ++i) {
                    if (samples[i-1] < 0 && samples[i] >= 0) {
                        if (Math.abs(i - last - buffer.sampleRate / 725) < 2) matches++;
                        last = i;
                    }
                }
                window.heardChatrix = matches > 100;
            }
            return start.apply(this, args);
        };
    }""")
    clips.last.locator(".mx_PlayPauseButton").click()
    page.wait_for_function("window.heardChatrix === true")
    print("PASS: Element played the 725 Hz voice message that Chatrix recorded, reviewed and sent.", flush=True)
    video = page.locator(".mx_EventTile video").last
    expect(video).to_be_visible(timeout=90000)
    expect(video).to_have_attribute("poster", re.compile(".+"))
    screenshot = video.screenshot(path=output / "element-video-poster.png")
    pixels = subprocess.run(["convert", "png:-", "-depth", "8", "rgb:-"], input=screenshot,
                            capture_output=True, check=True).stdout
    assert sum(pixels.count(bytes((0, 0, b))) for b in (253, 254, 255)) > 1000
    video.click(position={"x":24, "y":video.bounding_box()["height"] - 48})
    # Element replaces its lazy-play data URL with the decrypted blob after activation.
    expect(video).to_have_attribute("src", re.compile("^blob:"))
    video.evaluate("v => v.play()")
    try:
        page.wait_for_function("""() => {
            const v = document.querySelector('.mx_EventTile video');
            return v?.currentTime > 0.2 && v.videoWidth === 480 && v.videoHeight === 270 && Math.abs(v.duration - 5) < 0.1;
        }""")
    except Exception:
        print(video.evaluate("""v => ({source: v.currentSrc.split(':')[0], ready: v.readyState, error: v.error?.message,
                                       size: [v.videoWidth,v.videoHeight], duration: v.duration, position: v.currentTime})"""), flush=True)
        raise
    print("PASS: Element decrypted the blue video poster and played Chatrix's five-second WebM at 480 × 270.", flush=True)


def exchange_messages(page, output):
    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))
    room = page.locator(".mx_RoomView_body")
    composer = room.locator(".mx_MessageComposer [contenteditable=true]").first
    expect(composer).to_be_editable()
    def submit(text):
        composer.fill(text)
        expect(composer).to_contain_text(text)
        room.locator(".mx_MessageComposer_sendMessage").click()
        # A local echo can appear before the command resets the editor.
        expect(composer).not_to_contain_text(text)
    submit('/html Petals <span data-mx-spoiler="Bloom"><b>Crocus</b></span> <span data-mx-spoiler="Fruit">Damson</span>')
    room.locator(".mx_EventTile_content").filter(has_text="Petals").first.wait_for(timeout=60000)
    submit('/html <font color="#fac148"><strong>Goldenrod</strong> <span data-mx-color="#ee84f3">Orchid</span> Aster</font>')
    room.locator("strong").filter(has_text="Goldenrod").first.wait_for(timeout=60000)
    submit("/rainbow Hyacinth")
    def colors(scope, body, text):
        tile = scope.locator(body).filter(has_text=text).first
        tile.wait_for(timeout=90000)
        glyphs = tile.locator("span[style*='color']").evaluate_all(
            "(spans) => spans.map(span => [span.textContent, getComputedStyle(span).color])")
        assert "".join(glyph for glyph, _ in glyphs) == text, glyphs
        return [color for _, color in glyphs]
    reference = colors(room, ".mx_EventTile_content", "Hyacinth")
    assert len(set(reference)) == len("Hyacinth")
    submit("Maple")
    room.locator("strong").filter(has_text="Present").first.wait_for(timeout=60000)
    room.locator("em").filter(has_text="Willow").first.wait_for(timeout=60000)
    plain = room.locator(".mx_EventTile").filter(has_text="PlainOak")
    plain.get_by_text("PlainOak", exact=True).first.wait_for(timeout=60000)
    assert plain.locator("em").count() == 0
    room.get_by_text("**Literal**", exact=True).wait_for(timeout=90000)
    room.locator("strong").filter(has_text="Dogwood").first.wait_for(timeout=60000)
    assert colors(room, ".mx_EventTile_content", "Gardenia") == reference
    print("PASS: Chatrix rendered Element HTML. Element received bold Markdown, literal asterisks with Markdown off, and bold text from /html with Markdown still off.", flush=True)
    original = room.locator(".mx_EventTile").filter(has_text="Maple")
    original.hover()
    original.get_by_role("button", name="Edit", exact=True).click()
    edit = page.get_by_role("textbox", name="Edit message")
    edit.fill("Birch")
    edit.press("Enter")
    edited = room.locator(".mx_EventTile").filter(has_text="Birch")
    marker = edited.locator("[data-textual-body-edited-marker]")
    marker.wait_for()
    print("Element edited marker:", marker.bounding_box(), flush=True)
    # Chatrix pins the remote edit after it has loaded both versions. Wait
    # for that round trip so Element doesn't inspect its pending local echo.
    page.locator(".mx_PinnedMessageBanner", has_text="Birch").wait_for(timeout=60000)
    summary = edited.locator(".mx_ThreadSummary", has_text="Branch")
    # The other window measures the pin banner and the draft toolbar before sending.
    summary.wait_for(timeout=120000)
    marker.press("Enter")
    history = page.locator(".mx_MessageEditHistoryDialog")
    history.locator(".mx_EditHistoryMessage_insertion", has_text="Birch").wait_for()
    history.locator(".mx_EditHistoryMessage_deletion", has_text="Maple").wait_for()
    close = history.locator(".mx_Dialog_cancelButton")
    print("Element history close and original:", close.bounding_box(),
          history.get_by_text("Maple", exact=True).last.bounding_box(), flush=True)
    page.screenshot(path=str(output / "element-edits.png"))
    close.click()
    history.wait_for(state="hidden")
    summary.click()
    panel = page.locator(".mx_ThreadPanel")
    panel.get_by_text("Branch", exact=True).wait_for(timeout=60000)
    panel.get_by_text("Birch", exact=True).first.wait_for()
    badge = panel.get_by_text("Pinned message", exact=True)
    badge.wait_for()
    pin = badge.bounding_box()
    assert round(pin["x"]) == 865 and abs(pin["height"] - 26) < 1, pin
    print("Element thread pin:", pin, flush=True)
    banner = page.locator(".mx_PinnedMessageBanner").bounding_box()
    assert round(banner["y"]) == 64 and round(banner["height"]) == 64, banner
    print("Element pin banner:", banner, flush=True)
    thread_input = panel.get_by_role("textbox").last.bounding_box()
    emoji = panel.get_by_role("button", name="Emoji", exact=True).bounding_box()
    print("Element thread draft and emoji:", thread_input, emoji, flush=True)
    assert round(thread_input["x"]) == 809 and (emoji["width"], emoji["height"]) == (26, 26)
    expect(panel.locator(".mx_MessageComposer_actions")).to_have_css("gap", "6px")
    page.screenshot(path=str(output / "element-thread.png"))
    options = panel.locator(".mx_BaseCard_header_title_button--option")
    bounds = options.bounding_box()
    print("Element thread options:", bounds, flush=True)
    assert tuple(round(bounds[k]) for k in ("x", "y", "width", "height")) == (1036, 18, 28, 28), bounds
    options.click()
    page.get_by_text("Copy link to thread", exact=True).wait_for()
    page.screenshot(path=str(output / "element-thread-options.png"))
    page.keyboard.press("Escape")
    for word in ("Birch", "Branch"):
        tile = panel.locator(".mx_EventTile").filter(has_text=word).first
        tile.locator(".mx_EventTile_line").first.hover()
        trigger = tile.get_by_role("button", name="Options", exact=True).first
        trigger_box = trigger.bounding_box()
        trigger.click()
        page.get_by_text("Forward", exact=True).last.wait_for()
        menu = page.locator(".mx_MessageContextMenu")
        box = menu.bounding_box()
        items = menu.get_by_role("menuitem").evaluate_all("items => items.map(i => [i.innerText, i.offsetWidth, i.offsetHeight])")
        print("Element thread message menu:", word, trigger_box, box, items, flush=True)
        assert abs(box["x"] + box["width"] - trigger_box["x"] - trigger_box["width"] + 17) < 1
        assert abs(box["y"] + box["height"] - trigger_box["y"] + 1) < 1
        assert all(h == 39 for _, _, h in items), items
        assert [name for name, _, _ in items] == (["View in room", "Forward", "Share", "View source", "Remove"]
                                                 if word == "Birch" else ["Forward", "Share", "Report", "View source"])
        view = page.get_by_text("View in room", exact=True)
        if word == "Birch":
            expect(view).to_be_visible()
            page.screenshot(path=str(output / "element-thread-root-menu.png"))
        else:
            expect(view).to_be_hidden()
            menu.get_by_role("menuitem", name="Share", exact=True).click()
            share = page.locator(".mx_ShareDialog")
            expect(share.get_by_role("checkbox")).to_be_checked()
            copy = share.get_by_role("button", name="Copy link", exact=True)
            social = share.locator(".mx_ShareDialog_social a")
            copy_box = copy.bounding_box()
            print("Element Share:", share.bounding_box(), "copy:", copy_box,
                  "social:", social.first.bounding_box(), flush=True)
            # The centered dialog lands on either side of y=493 by a quarter pixel.
            assert abs(copy_box["y"] - 493) <= 0.25, copy_box
            assert (copy_box["x"], copy_box["width"], copy_box["height"]) == (352, 416, 48), copy_box
            assert social.count() == 5
            for i in range(5):
                assert social.nth(i).bounding_box() == {"x":416+i*60, "y":copy_box["y"]+72, "width":48, "height":48}
            page.screenshot(path=str(output / "element-share-message.png"))
            share.get_by_text("Link to selected message", exact=True).click()
            expect(share.get_by_role("checkbox")).not_to_be_checked()
        page.keyboard.press("Escape")
    print("PASS: Element offered View in room on Birch but not its reply Branch.", flush=True)
    print("PASS: Element shows Chatrix's reply inside the edited message's thread", flush=True)
    reply = panel.get_by_role("textbox").last
    reply.fill("Leaflet")
    reply.press("Enter")
    # Chatrix opens the root menu, follows View in room and sends three replies.
    # Wait for each delivery rather than timing all of those interactions together.
    panel.locator(".mx_MEmoteBody").filter(has_text="sprouts!").wait_for(timeout=90000)
    assert colors(panel, ".mx_MEmoteBody", "sprouts!") == reference
    spoiler = panel.locator("button.mx_EventTile_spoiler").filter(has_text="Elderberry")
    expect(spoiler).to_have_count(1, timeout=60000)
    panel.get_by_text("Blossom", exact=True).wait_for(timeout=60000)
    assert spoiler.text_content().strip() == "Elderberry <Bud>"
    expect(spoiler).not_to_have_class(re.compile(r"\bvisible\b"))
    spoiler.click()
    expect(spoiler).to_have_class(re.compile(r"\bvisible\b"))
    print("PASS: Element revealed the literal text of Chatrix's /spoiler inside its encrypted thread.", flush=True)
    print("PASS: Chatrix's /rainbow message and /rainbowme thread emote matched Element's eight letter colors with Markdown off.", flush=True)
    print("PASS: Element received the reply sent from Chatrix's encrypted thread panel.", flush=True)
    page.get_by_role("button", name="Room info", exact=True).first.click()
    details = page.locator(".mx_RightPanel")
    details.get_by_role("menuitem", name=re.compile("Pinned messages")).click()
    details.get_by_text("Birch", exact=True).first.wait_for()
    page.screenshot(path=str(output / "element-pins.png"))
    print("PASS: Element shows Chatrix's pin in the room's pinned messages", flush=True)
    poll = details.locator(".mx_MPollBody", has_text="Orchard")
    poll.get_by_text("Apricot", exact=True).wait_for(timeout=90000)
    expect(poll).to_contain_text("1 vote cast", timeout=60000)
    poll.get_by_text("Apricot", exact=True).click()
    expect(poll).to_contain_text("Based on 2 votes", timeout=60000)
    options = [option.bounding_box() for option in poll.locator(".mx_PollOption").all()]
    print("Element pin poll options:", options, flush=True)
    assert len(options) == 2 and options[0]["width"] == 229
    assert options[1]["y"] - options[0]["y"] - options[0]["height"] == 16
    page.screenshot(path=str(output / "element-pin-poll.png"))
    print("PASS: Element voted in Chatrix's encrypted pinned poll and counted both votes.", flush=True)
    page.locator(".mx_LeftPanel").get_by_text("Workshop DM", exact=True).first.click()
    expect(page.locator(".mx_RoomHeader")).to_contain_text("Workshop DM")
    forward = page.locator(".mx_RoomView_body .mx_EventTile").filter(has_text="Branch")
    expect(forward).to_have_count(1, timeout=60000)
    expect(forward.get_by_text("Branch", exact=True)).to_be_visible(timeout=60000)
    page.screenshot(path=str(output / "element-forward.png"))
    print("PASS: the forwarded thread reply arrived as a message in the DM", flush=True)
    dialog = page.locator(".mx_ForwardDialog")
    entry = dialog.locator(".mx_ForwardList_entry").first
    preview = dialog.locator(".mx_ForwardDialog_preview")
    def open_forward():
        forward.locator(".mx_EventTile_line").hover()
        forward.get_by_role("button", name="Options", exact=True).click()
        page.get_by_text("Forward", exact=True).last.click()
        preview.get_by_text("Branch", exact=True).wait_for()
        entry.wait_for()
    open_forward()
    close = dialog.locator(".mx_Dialog_cancelButton").bounding_box()
    send = entry.locator(".mx_ForwardList_sendButton").bounding_box()
    print("Element Forward dialog, close, preview, first result, Send:", dialog.bounding_box(), close,
          dialog.locator(".mx_ForwardDialog_preview").bounding_box(), entry.bounding_box(), send, flush=True)
    assert close == {"x":816, "y":58, "width":28, "height":28}
    assert entry.bounding_box()["height"] == 44 and abs(send["y"] - 284.5) <= 1
    assert abs(send["x"] - 732) <= 1 and abs(send["width"] - 74) <= 1 and send["height"] == 32
    page.screenshot(path=str(output / "element-forward-dialog.png"))
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    print("PASS: Element opened Forward on Branch with a 44 px first row and a 32 px Send button.", flush=True)
    for label, layout, left, height in [("Message bubbles", "Bubbles", 652, 60), ("IRC (experimental)", "IRC", 450, 22.5)]:
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        settings = page.locator(".mx_UserSettingsDialog")
        settings.get_by_text("Appearance", exact=True).first.click()
        settings.get_by_text(label, exact=True).first.click()
        page.keyboard.press("Escape")
        expect(settings).to_be_hidden()
        open_forward()
        body = preview.locator(".mx_EventTile_body").bounding_box()
        print("Element Forward", layout, body, preview.bounding_box(), flush=True)
        assert abs(body["x"] - left) <= 1 and preview.bounding_box()["height"] == height
        page.screenshot(path=str(output / ("element-forward-" + layout + ".png")))
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()


def compare_preferences(page, root, output):
    upload_image(page, root / "fern.png", "640x400", "#488766")
    room = page.locator(".mx_RoomView_body")
    room.get_by_text("Measured", exact=True).wait_for(timeout=60000)

    def appearance():
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        dialog = page.locator(".mx_UserSettingsDialog")
        dialog.get_by_text("Appearance", exact=True).first.click()
        return dialog

    dialog = appearance()
    dialog.get_by_text("Large", exact=True).click()
    page.keyboard.press("Escape")
    room.get_by_text("Restored", exact=True).wait_for(timeout=90000)
    dialog = appearance()
    assert dialog.get_by_role("radio", name="Default", exact=True).is_checked()
    page.screenshot(path=str(output / "element-image-size.png"))
    print("PASS: Element read the restored timeline image size from Chatrix", flush=True)


def compare_sidebar(page, output, server, session):
    from session_record_journey import account_data
    from sidebar_journey import ALL, OUTSIDE, VIDEO
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_text("Sidebar", exact=True).first.click()
    home = dialog.get_by_role("checkbox", name="Home", exact=True)
    all_rooms = dialog.get_by_role("checkbox", name=ALL, exact=True)
    outside = dialog.get_by_role("checkbox", name=OUTSIDE, exact=True)
    video = dialog.get_by_role("checkbox", name=VIDEO, exact=True)
    expect(home).to_be_checked()
    expect(home).to_be_disabled()
    expect(video).to_have_accessible_description(re.compile("^Group all private video rooms and conferences\\."))
    assert not all_rooms.is_checked() and not outside.is_checked()
    assert not video.is_checked()
    # Element can write initial defaults before seeing existing account data.
    # Seed the preservation check after both clients have opened the room.
    event = "im.vector.web.settings"
    account_data(server, session, event, {**account_data(server, session, event), "unrelated":"keep",
        "Spaces.enabledMetaSpaces":{"home-space":False, "custom-space":True, "orphans-space":True}})
    expect(outside).to_be_checked()
    expect(home).not_to_be_checked()
    expect(home).to_be_enabled()
    expect(all_rooms).to_be_disabled()
    home.press("Space")
    expect(home).to_be_checked()
    expect(home).to_be_disabled()
    expect(all_rooms).to_be_enabled()
    dialog.get_by_text(OUTSIDE, exact=True).click()
    expect(outside).not_to_be_checked()
    expect(page.locator('.mx_SpaceButton[aria-label="Other rooms"]')).to_have_count(0)
    # Both choices replace one account-data event. Wait for the new group
    # on the rail before changing the second field.
    video.check()
    conferences = page.locator('.mx_SpaceButton[aria-label="Conferences"]')
    expect(conferences).to_be_visible()
    all_rooms.check()
    expect(page.locator('.mx_SpaceButton[aria-label="All Chats"]')).to_be_visible(timeout=30000)
    saved = account_data(server, session, event)
    assert saved["Spaces.allRoomsInHome"] and saved["Spaces.enabledMetaSpaces"]["video-rooms-space"], saved
    page.get_by_role("button", name="Close dialog", exact=True).click()
    icon = conferences.locator(".mx_SpaceButton_icon svg").bounding_box()
    assert (icon["width"], icon["height"]) == (18, 18)
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog.get_by_text("Sidebar", exact=True).first.click()
    expect(outside).to_be_checked(timeout=90000)
    expect(all_rooms).not_to_be_checked(timeout=30000)
    expect(video).not_to_be_checked(timeout=90000)
    box = video.bounding_box()
    assert (box["x"], box["width"], box["height"]) == (342, 20, 20) and abs(box["y"] - 445) <= 1, box
    print("Element Sidebar video checkbox:", box, flush=True)
    page.screenshot(path=str(output / "element-sidebar.png"))
    page.get_by_role("button", name="Close dialog", exact=True).click()
    other = page.locator('.mx_SpaceButton[aria-label="Other rooms"]')
    expect(other).to_be_visible()
    icon = other.locator(".mx_SpaceButton_icon svg").bounding_box()
    assert (icon["width"], icon["height"]) == (18, 18)
    print("PASS: Element received both sidebar changes from Chatrix", flush=True)


def compare_notifications(page, output):
    def settings():
        panel = page.locator(".mx_RightPanel")
        if not panel.is_visible():
            page.get_by_role("button", name="Room info", exact=True).first.click()
        panel.get_by_role("menuitem", name="Settings").click()
        page.locator(".mx_TabbedView_tabLabel").filter(has_text="Notifications").click()
    settings()
    expect(page.locator("#roomNotificationSetting-all_messages")).to_be_checked()
    page.locator("label").filter(has=page.locator("#roomNotificationSetting-mute")).click()
    page.get_by_role("button", name="Close dialog", exact=True).click()
    page.locator(".mx_RoomView_body").get_by_text("Resonance", exact=True).wait_for(timeout=90000)
    settings()
    expect(page.locator("#roomNotificationSetting-all_messages_loud")).to_be_checked()
    page.screenshot(path=str(output / "element-room-notifications.png"))
    print("PASS: Element read Chatrix's All messages rule after muting the same room in Element.", flush=True)


def compare_policies(page):
    room = page.locator(".mx_RoomView_body")
    room.get_by_role("button", name=re.compile("Show anyways", re.I)).first.wait_for()
    expect(room.get_by_text("Marigold", exact=True)).to_be_visible()
    expect(room.get_by_text("Aster", exact=True)).to_have_count(0)
    assert not room.get_by_text(re.compile("Welcome @alice:")).is_visible()
    later = page.get_by_role("button", name="Later", exact=True)
    if later.is_visible():
        later.click()
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_text("Ignored users", exact=True).first.click()
    rule = dialog.locator("li").filter(has_text="@bob:*")
    rule.get_by_text("Remove", exact=True).click()
    expect(rule).to_have_count(0)
    dialog.get_by_label("Server or user ID to ignore").fill("*.test")
    dialog.get_by_text("Ignore", exact=True).click()
    expect(dialog.locator("li").filter(has_text="*.test")).to_be_visible()
    page.keyboard.press("Escape")
    room.get_by_text("Restored", exact=True).wait_for(timeout=90000)
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog.get_by_text("Ignored users", exact=True).first.click()
    expect(dialog.get_by_text("You have not ignored anyone.")).to_be_visible()
    print("PASS: Element hid the message revealed only in Chatrix, read its personal rule, published a server rule and saw Chatrix remove it.", flush=True)


def capture(root, output, mode, resume_device=None, *, federate=None, advanced=True, labs=None, on_room=None,
            driver=None):
    server = os.environ["CHATRIX_TEST_SERVER"]
    assert server.startswith("http://127.0.0.1:")
    login = Request(server + "/_matrix/client/v3/login", json.dumps({
        "type": "m.login.password", "identifier": {"type": "m.id.user", "user": "bob" if mode in ("--space-level", "--upgrade-level", "--address-level", "--privacy-levels", "--profile-levels", "--redaction-levels", "--messages", "--media", "--widgets", "--widget-permissions", "--unban-permissions", "--admin-warning", "--privileged-picker", "--join-requests", "--requests-off", "--permission-defaults", "--acl-level", "--notify-level", "--widget-level", "--message-levels", "--invite-level", "--notify-replies", "--thread-read-all") else "alice"},
        "password": "chatrix-test-password", "initial_device_display_name": "Element reference",
    }).encode(), {"Content-Type": "application/json"})
    if not resume_device:
        with urlopen(login, timeout=15) as response:
            session = json.load(response)
    profile = root / "profile"
    config = root / "config.json"
    config.write_text(json.dumps({
        "default_server_config": {"m.homeserver": {"base_url": server, "server_name": "chatrix.test"}},
        **({"default_federate":federate} if federate is not None else {}),
        "force_verification": False, "default_theme": "dark", "disable_guests": True,
        **({"bug_report_endpoint_url":"local"} if mode == "--help-tabs" else {}),
        "setting_defaults": {"analyticsOptIn": False,
            **({"readMarkerInViewThresholdMs":180000, "readMarkerOutOfViewThresholdMs":180000}
               if mode == "--timeline-dividers" else {}),
            **({"UIFeature.advancedSettings":advanced} if mode == "--room-alternatives" else {}),
            **({"UIFeature.allowCreatingPublicSpaces":False} if mode == "--public-spaces" else {}),
            **({"UIFeature.allowCreatingPublicRooms":False} if mode == "--public-rooms" else {})},
        **({"posthog":{"project_api_key":"fixture", "api_host":server}} if mode in ("--session-records", "--analytics", "--security-tabs") else {}),
        **({"integrations_rest_url":"https://manager.example", "integrations_ui_url":"https://manager.example/ui"} if mode in ("--integration-provisioning", "--widget-level") else {}),
        **(labs if labs is not None else {"show_labs_settings": True,
            "features": {"feature_video_rooms": mode == "--sidebar", "feature_mjolnir": mode == "--mjolnir",
                         **({"feature_bridge_state": "enable"} if mode == "--bridge-tabs" else {}),
                         **({"feature_ask_to_join": True} if mode in ("--join-requests", "--invite-level") else {})}}),
    }))
    env = dict(os.environ, HOME=str(root), XDG_CONFIG_HOME=str(root / "config"),
               XDG_DATA_HOME=str(root / "data"), XDG_CACHE_HOME=str(root / "cache"))
    env.pop("WAYLAND_DISPLAY", None)
    with (output / "element.log").open("w") as log:
        # The disposable X session has no keyring. Element would otherwise wait
        # for its native first-launch storage consent dialog before loading a page.
        microphone = ["--mute-audio"] if mode in ("--room-sound", "--notify-replies", "--reply-sender") else []
        if mode == "--media":
            wav = root / "microphone.wav"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                            "sine=frequency=810:sample_rate=48000:duration=5", str(wav)], check=True)
            microphone = ["--mute-audio", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                          "--use-file-for-fake-audio-capture=" + str(wav)]
        portfile = profile / "DevToolsActivePort"
        if resume_device:
            portfile.unlink(missing_ok=True)
        proc = subprocess.Popen(["element-desktop", *microphone, f"--config={config}", "--storage-mode=force-plaintext",
                                 f"--profile-dir={profile}", "--user-data-dir=" + str(profile),
                                 "--remote-debugging-port=0", "--ozone-platform=x11", "--force-device-scale-factor=1"],
                                env=env, stdout=log, stderr=log)
        try:
            with (nullcontext(driver) if driver else sync_playwright()) as playwright:
                for _ in range(200):
                    if portfile.exists(): break
                    assert proc.poll() is None, "Element exited; see element.log"
                    time.sleep(0.1)
                port, socket = portfile.read_text().splitlines()[:2]
                browser = playwright.chromium.connect_over_cdp(f"ws://127.0.0.1:{port}{socket}", timeout=20000)
                context = browser.contexts[0]
                page = context.pages[0] if context.pages else context.wait_for_event("page", timeout=30000)
                page.wait_for_url("vector://**", timeout=30000)
                if mode == "--desktop-menus":
                    window = subprocess.check_output(
                        ["xdotool", "search", "--sync", "--onlyvisible", "--class", "^Element$"], text=True,
                        timeout=15).splitlines()[-1]
                    subprocess.run(["xdotool", "windowsize", "--sync", window, "1120", "740"], check=True)
                else:
                    page.set_viewport_size({"width": 1120, "height": 740})
                if resume_device:
                    page.locator(".mx_LeftPanel").wait_for(timeout=45000)
                    assert page.evaluate("window.mxMatrixClientPeg.get().getDeviceId()") == resume_device
                    if on_room:
                        return on_room(page)
                    if mode == "--redaction-levels":
                        from redaction_levels_journey import element_restart
                        element_restart(page)
                        return
                    if mode == "--conditional-tabs":
                        from conditional_tabs_journey import element_restart
                        element_restart(page, labs)
                        return
                    from recovery_indicator_journey import element
                    element(page, output, restarted=True)
                    return
                # Same session keys as Element's own Playwright login fixture.
                page.evaluate("values => { for (const [k,v] of Object.entries(values)) localStorage.setItem(k,v) }", {
                    "mx_hs_url": server, "mx_user_id": session["user_id"], "mx_device_id": session["device_id"],
                    "mx_access_token": session["access_token"], "mx_has_access_token": "true",
                    "mx_has_pickle_key": "false", "mx_is_guest": "false", "mx_local_settings": json.dumps({
                        "language": "en", "theme": "dark", "use_system_theme": False,
                        "useSystemFont": True, "systemFont": "Noto Sans",
                    }),
                })
                compare_font = mode in (None, "--space-level", "--upgrade-level", "--address-level", "--privacy-levels", "--profile-levels", "--redaction-levels", "--reference", "--visual", "--message-tools", "--timeline-dividers", "--image-viewer", "--room-rows", "--session-records", "--keyboard", "--room-tabs", "--poll-tabs", "--bridge-tabs", "--notification-tabs", "--security-tabs", "--encryption-tabs", "--help-tabs", "--conditional-tabs", "--recovery-indicator", "--profile-retry", "--privileged-picker", "--role-order", "--admin-warning", "--join-requests", "--requests-off", "--room-mentions", "--permission-defaults", "--acl-level", "--notify-level", "--widget-level", "--message-levels", "--invite-level")
                if compare_font:
                    # The first window can still save device defaults as it unloads.
                    # Restore the comparison font before the new window reads settings.
                    page.add_init_script("""(() => {
                        const settings = JSON.parse(localStorage.getItem("mx_local_settings") || "{}");
                        settings.useSystemFont = true;
                        settings.systemFont = "Noto Sans";
                        localStorage.setItem("mx_local_settings", JSON.stringify(settings));
                    })()""")
                page.reload()
                try:
                    page.locator(".mx_LeftPanel").wait_for(timeout=45000)
                    if compare_font:
                        expect(page.locator("body")).to_have_css("--cpd-font-family-sans", re.compile("Noto Sans"))
                    def shot(name):
                        later = page.get_by_role("button", name="Later", exact=True)
                        if later.is_visible():
                            later.evaluate("button => button.click()")
                            expect(later).to_be_hidden()
                        if mode not in ("--section-announcement", "--sections") and page.get_by_text("Introducing Sections", exact=True).is_visible():
                            page.get_by_role("button", name="Ok", exact=True).evaluate_all(
                                "buttons => buttons.forEach(button => button.click())")
                        page.evaluate("document.fonts.ready.then(() => true)")
                        page.screenshot(path=str(output / f"element-{name}.png"), animations="disabled")
                        print(f"Captured Element {name}", flush=True)
                    page.evaluate("location.hash = '/home'")
                    page.locator(".mx_HomePage").wait_for()
                    shot("home")
                    if mode == "--conditional-tabs":
                        from conditional_tabs_journey import element
                        element(page, shot)
                        return session["device_id"]
                    if mode == "--help-tabs":
                        from help_tabs_journey import element
                        element(page, shot)
                        return
                    if mode == "--bridge-tabs":
                        from bridge_tabs_journey import element
                        element(page, server, session, shot)
                        return
                    if mode == "--poll-tabs":
                        from poll_tabs_journey import element
                        element(page, server, session, shot)
                        return
                    if mode == "--notification-tabs":
                        from notification_tabs_journey import element
                        element(page, shot)
                        return
                    if mode == "--security-tabs":
                        from security_tabs_journey import element
                        element(page, shot)
                        return
                    if mode == "--encryption-tabs":
                        from encryption_tabs_journey import element
                        element(page, output)
                        return
                    if mode == "--recovery-indicator":
                        from recovery_indicator_journey import element
                        element(page, output)
                        return session["device_id"]
                    if mode == "--section-announcement":
                        later = page.get_by_role("button", name="Later", exact=True)
                        page.add_locator_handler(later, lambda: later.click())
                        intro = page.get_by_text("Introducing Sections", exact=True)
                        expect(intro).to_be_visible(timeout=30000)
                        Path(os.environ["CHATRIX_ANNOUNCEMENT_READY"]).touch()
                        expect(intro).to_be_hidden(timeout=60000)
                        print("PASS: Element dismissed its open sections announcement after Chatrix acknowledged it.", flush=True)
                        return
                    if mode == "--room-rows":
                        from room_rows_journey import element
                        element(page, output)
                        return
                    if mode == "--visual":
                        from visual_journey import capture_element
                        capture_element(page, shot, session)
                        return
                    if mode == "--public-spaces":
                        from public_spaces_journey import element
                        element(page, server, session)
                        return
                    if mode == "--public-rooms":
                        from public_rooms_journey import element
                        element(page, server, session)
                        return
                    if mode is None or mode == "--reference":
                        fallback = page.get_by_role("button", name="User menu").first.locator("[data-color]").first
                        expect(fallback).to_have_css("background-color", "rgb(34, 0, 106)")
                        expect(fallback).to_have_css("color", "rgb(173, 156, 254)")
                    if mode == "--mjolnir":
                        # Element checks the list when it first renders each message.
                        ready = """() => {
                            const get = key => window.mxSettingsStore.getValue(key, null);
                            const id = get("mjolnirPersonalRoom");
                            const list = id && window.mxMatrixClientPeg.get().getRoom(id);
                            return {enabled:get("feature_mjolnir"), subscribed:!!id && get("mjolnirRooms").includes(id),
                                entity:list?.currentState.getStateEvents("m.policy.rule.user", "rule:@bob:*")?.getContent().entity};
                        }"""
                        try:
                            page.wait_for_function(f"""() => {{
                                const state = ({ready})();
                                return state.enabled && state.subscribed && state.entity === "@bob:*";
                            }}""", polling=100)
                        except Exception:
                            print("Element moderation list:", page.evaluate(ready), flush=True)
                            raise
                    page.evaluate("id => location.hash = '/room/' + id", os.environ["CHATRIX_TEST_ROOM"])
                    page.get_by_role("button", name="Room info", exact=True).first.wait_for()
                    shot("room")
                    if mode == "--timeline-dividers":
                        from timeline_dividers_journey import element
                        element(page, shot)
                        return
                    if mode == "--message-tools":
                        from message_tools_journey import element
                        element(page, shot)
                        return
                    if mode == "--image-viewer":
                        from viewer_comparison import element
                        element(page)
                        return
                    if on_room:
                        on_room(page)
                        return session["device_id"]
                    if mode == "--room-sound":
                        from room_sound_journey import element
                        element(page, server, session, output)
                        return session["device_id"]
                    if mode == "--redaction-levels":
                        from redaction_levels_journey import element
                        element(page, server, session, shot)
                        return session["device_id"]
                    if mode == "--leave-review":
                        from leave_journey import element
                        element(page, server, session, shot)
                        return
                    if mode == "--room-tabs":
                        from room_tabs_journey import element
                        element(page, shot)
                        return
                    if mode == "--role-order":
                        from role_order_journey import element
                        element(page, shot)
                        return
                    if mode == "--admin-warning":
                        from admin_warning_journey import element
                        element(page, server, session, shot)
                        return
                    if mode == "--privileged-picker":
                        from privileged_picker_journey import element
                        element(page, server, session, shot)
                        return
                    if mode == "--unban-permissions":
                        from unban_permissions_journey import element
                        element(page, server, session, shot)
                        return
                    if mode in ("--join-requests", "--requests-off"):
                        from join_requests_journey import element
                        element(page, server, shot, mode == "--join-requests")
                        return
                    if mode == "--directory-visibility":
                        from directory_visibility_journey import element
                        element(page, server, session, os.environ["CHATRIX_TEST_ROOM"], shot)
                        return
                    if mode == "--alias-validation":
                        from alias_validation_journey import element
                        element(page, shot)
                        return
                    if mode == "--profile-retry":
                        from profile_retry_journey import element
                        element(page, server, session, shot)
                        return
                    if mode == "--room-alternatives":
                        from room_alternatives_journey import element
                        element(page, server, session, shot, federate, advanced)
                        return
                    if mode == "--settings-explorer":
                        from settings_explorer_journey import element
                        element(page)
                        return
                    if mode in ("--poll-buttons", "--sticker-buttons"):
                        from composer_buttons_journey import element
                        element(page, mode == "--sticker-buttons")
                        return
                    if mode == "--widgets":
                        from widget_journey import element
                        element(page, server, session)
                        return
                    if mode == "--widget-permissions":
                        from widget_permission_journey import element
                        element(page)
                        return
                    if mode == "--integration-provisioning":
                        from integration_provisioning_journey import element
                        element(page, session)
                        return
                    if mode == "--send-scroll":
                        from send_scroll_journey import element
                        element(page)
                        return
                    if mode == "--code-blocks":
                        from code_block_journey import element
                        element(page)
                        return
                    if mode == "--effects":
                        from effects_journey import element
                        element(page)
                        return
                    if mode == "--room-mentions":
                        from room_mentions_journey import element
                        element(page, shot)
                        return
                    if mode == "--mention-images":
                        from mention_image_journey import element
                        element(page)
                        return
                    if mode == "--historical-profiles":
                        from historical_profile_journey import element
                        element(page)
                        return
                    if mode == "--gif-autoplay":
                        from gif_journey import element
                        element(page)
                        return
                    if mode == "--themes":
                        composer = page.locator(".mx_MessageComposer [contenteditable=true]").first
                        composer.fill("QuickDraft")
                        quick = page.get_by_role("button", name="Quick settings", exact=True)
                        box = quick.bounding_box()
                        icon = quick.locator("svg").bounding_box()
                        assert (box["width"], box["height"]) == (32, 32)
                        assert (icon["width"], icon["height"]) == (24, 24)
                        quick.click()
                        picker = page.locator(".mx_QuickThemeSwitcher")
                        picker.get_by_text("Dark", exact=True).click()
                        picker.get_by_role("option", name="Light", exact=True).click()
                        expect(picker).to_be_hidden()
                        expect(composer).to_contain_text("QuickDraft")
                        quick.click()
                        page.get_by_role("button", name="All settings", exact=True).click()
                        dialog = page.locator(".mx_UserSettingsDialog")
                        dialog.get_by_text("Appearance", exact=True).first.click()
                        expect(dialog.get_by_role("radio", name="Light", exact=True)).to_be_checked()
                        print("PASS: Element's quick theme choice reached Appearance and kept the workshop draft.", flush=True)
                        return
                    if mode == "--room-order":
                        from room_order_journey import element
                        element(page)
                        return
                    if mode == "--long-list":
                        from room_order_journey import element_long_list
                        element_long_list(page, shot)
                        return
                    if mode in ("--recent-searches", "--recent-search-readback"):
                        from recent_search_journey import element
                        element(page, mode == "--recent-search-readback")
                        return
                    if mode == "--recent-emoji":
                        from recent_emoji_journey import element
                        element(page, server, session, shot)
                        return
                    if mode == "--sections":
                        from room_order_journey import element_sections
                        element_sections(page, server, session)
                        return
                    if mode == "--space-people":
                        from space_people_journey import element
                        element(page)
                        return
                    if mode == "--analytics":
                        from analytics_journey import element
                        element(page)
                        return
                    if mode == "--session-records":
                        from session_record_journey import element
                        element(page, server, session)
                        return
                    if mode == "--directory-servers":
                        from directory_servers_journey import element
                        element(page)
                        return
                    if mode == "--invite-warning":
                        from invite_warning_journey import element
                        element(page)
                        return
                    if mode == "--redactions":
                        from redaction_journey import element
                        element(page)
                        return
                    if mode == "--membership-events":
                        from membership_journey import element
                        element(page)
                        return
                    if mode == "--keyboard":
                        later = page.get_by_role("button", name="Later", exact=True)
                        # Dismiss the session toast without moving focus out of the F6 cycle.
                        page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))
                        composer = page.locator(".mx_MessageComposer [contenteditable=true]").first
                        # The deep-linked workshop can open with Home still excluding Lab's rooms.
                        # Start F6 on a room that actually has a row in the active list.
                        page.locator('.mx_SpaceButton[aria-label="Home"]').click()
                        page.get_by_test_id("room-name").filter(has_text="Outside space").click()
                        expect(page.locator(".mx_RoomHeader")).to_contain_text("Outside space")
                        expect(composer).to_be_focused()
                        landmarks = [
                            page.locator(".mx_SpaceButton_active").first,
                            page.locator("#room-list-search-button"),
                            page.locator(".mx_RoomListItemView_selected").first,
                            composer,
                        ]
                        for key, order in [("F6", (0, 1, 2, 3)), ("Shift+F6", (2, 1, 0, 3))]:
                            for index in order:
                                page.keyboard.press(key)
                                expect(landmarks[index]).to_be_focused()
                        print("PASS: F6 and Shift+F6 wrapped between the active space, Search, selected room and composer in Element Desktop.", flush=True)
                        rail = page.locator("nav.mx_SpacePanel")
                        collapsed = rail.bounding_box()["width"]
                        page.keyboard.press("Control+Shift+d")
                        expect(rail).not_to_have_class(re.compile(r"\bcollapsed\b"))
                        expanded = rail.bounding_box()["width"]
                        assert expanded > collapsed
                        page.keyboard.press("Control+Shift+d")
                        expect(rail).to_have_class(re.compile(r"\bcollapsed\b"))
                        print(f"Element spaces rail widths: {collapsed} collapsed, {expanded} expanded", flush=True)
                        separator = page.locator(".mx_Separator").first
                        separator.focus()
                        page.keyboard.press("End")
                        expect(separator).to_have_attribute("data-separator-type", "border")
                        maximum = separator.bounding_box()["x"]
                        page.keyboard.press("ArrowLeft")
                        expect(separator).to_be_focused()
                        step = maximum - separator.bounding_box()["x"]
                        # Element rounds a fractional panel width to a whole percentage.
                        group = page.evaluate("innerWidth") - collapsed - 1
                        assert 0.045 <= step / group <= 0.055, (step, group)
                        page.keyboard.press("Enter")
                        expect(separator).to_have_attribute("data-separator-type", "bar")
                        page.keyboard.press("Enter")
                        expect(separator).to_have_attribute("data-separator-type", "border")
                        assert abs(separator.bounding_box()["x"] - maximum + step) <= group * 0.005
                        page.keyboard.press("ArrowRight")
                        expect(separator).to_be_focused()
                        assert abs(separator.bounding_box()["x"] - maximum) <= group * 0.005
                        page.keyboard.press("Home")
                        expect(separator).to_have_attribute("data-separator-type", "bar")
                        page.keyboard.press("End")
                        expect(separator).to_have_attribute("data-separator-type", "border")
                        assert abs(separator.bounding_box()["x"] - maximum) <= group * 0.005
                        print(f"PASS: Element's focused room list divider moved {step} px per arrow, toggled with Enter and reached both limits with Home and End.", flush=True)
                        from space_focus_journey import element
                        element(page, separator, composer)
                        composer.focus()
                        page.keyboard.press("Control+Backquote")
                        all_settings = page.get_by_role("menuitem", name="All settings", exact=True)
                        expect(all_settings).to_be_visible()
                        page.keyboard.press("Control+Backquote")
                        expect(all_settings).to_be_hidden()
                        page.keyboard.press("Control+k")
                        spotlight = page.locator(".mx_SpotlightDialog")
                        expect(spotlight.get_by_role("textbox")).to_be_focused()
                        page.keyboard.type("Workshop DM")
                        spotlight.locator(".mx_SpotlightDialog_option").filter(has_text="Workshop DM").first.wait_for()
                        page.keyboard.press("Enter")
                        expect(page.locator(".mx_RoomHeader")).to_contain_text("Workshop DM")
                        expect(page.locator(".mx_MessageComposer [contenteditable=true]").first).to_be_focused()
                        page.keyboard.type("/whois @bob:chatrix.test ")
                        page.keyboard.press("Enter")
                        panel = page.locator(".mx_RightPanel")
                        expect(panel.get_by_text("@bob:chatrix.test", exact=True).first).to_be_visible()
                        page.keyboard.press("Escape")
                        page.keyboard.type("FernDraft")
                        expect(page.locator(".mx_MessageComposer [contenteditable=true]").first).to_contain_text("FernDraft")
                        expect(page.locator(".mx_EventTile").filter(has_text="/whois")).to_have_count(0)
                        filters = page.get_by_role("listbox", name="Room list filters")
                        rooms_filter = filters.get_by_role("option", name="Rooms", exact=True)
                        if not rooms_filter.is_visible():
                            page.get_by_role("button", name="Expand filter list").click()
                        rooms_filter.press("Enter")
                        rows = page.locator(".mx_RoomListItemView")
                        # With the DM filtered out, the same keys leave its draft alone.
                        expect(rows.get_by_text("Workshop DM", exact=True)).to_have_count(0)
                        composer.focus()
                        page.keyboard.press("Alt+ArrowDown")
                        expect(composer).to_contain_text("FernDraft")
                        header = page.locator(".mx_RoomHeader")
                        rows.get_by_text("Outside space", exact=True).click()
                        expect(header).to_contain_text("Outside space")
                        expect(composer).to_be_focused()
                        names = rows.get_by_test_id("room-name").all_text_contents()
                        assert "Meadow" in names and len(names) >= 2
                        index = names.index("Outside space")
                        rows.nth(index).focus()
                        keys = [] if index == 0 else [("Home", 0)]
                        for key, i in keys + [("ArrowDown", 1), ("ArrowUp", 0), ("End", len(names) - 1), ("Home", 0)]:
                            page.keyboard.press(key)
                            expect(rows.nth(i)).to_be_focused()
                            expect(header).to_contain_text("Outside space")
                        for delta in [1] * len(names) + [-1] * len(names):
                            if names[index] != "Workshop invitation":
                                composer.focus()
                            index = (index + delta) % len(names)
                            page.keyboard.press("Alt+ArrowDown" if delta == 1 else "Alt+ArrowUp")
                            if names[index] == "Workshop invitation":
                                expect(page.get_by_role("heading", name="Do you want to join Workshop invitation?")).to_be_visible()
                            else:
                                expect(header).to_contain_text(names[index])
                        for direction in ("ArrowDown", "ArrowUp"):
                            rows.get_by_text("Meadow", exact=True).click(button="right")
                            page.get_by_role("menuitem", name="Mark as unread").click()
                            meadow = rows.filter(has=page.get_by_test_id("room-name").filter(has_text="Meadow"))
                            expect(meadow).to_have_class(re.compile(r"\b_bold_"))
                            composer.focus()
                            names = rows.get_by_test_id("room-name").all_text_contents()
                            page.keyboard.press("Alt+Shift+" + direction)
                            unread = [name for name in names if name in ("Outside space", "Meadow", "Workshop invitation")]
                            step = 1 if direction == "ArrowDown" else -1
                            if unread[(unread.index("Outside space") + step) % len(unread)] == "Workshop invitation":
                                expect(page.get_by_role("heading", name="Do you want to join Workshop invitation?")).to_be_visible()
                                page.keyboard.press("Alt+Shift+" + direction)
                            expect(header).to_contain_text("Meadow")
                            rows.get_by_text("Outside space", exact=True).click()
                            expect(header).to_contain_text("Outside space")
                        print("PASS: used Ctrl+K, Enter, /whois and Escape to open a contact and return to typing in Element.", flush=True)
                        print("PASS: Element wrapped both ways through its filtered rooms and both unread shortcuts reached Meadow.", flush=True)
                        composer.focus()
                        page.keyboard.press("Control+/")
                        lists = page.locator(".mx_KeyboardShortcut_shortcutList")
                        expect(lists.first).to_be_visible()
                        groups = lists.evaluate_all("""lists => lists.map(list =>
                            Array.from(list.children, row =>
                                Array.from(row.querySelectorAll("kbd"), key => key.textContent.trim()).join("+")))""")
                        page.screenshot(path=output / "element-keyboard.png")
                        # Calls and Labs are outside the desktop chat milestone.
                        groups = [keys for keys in groups if len(keys) > 2]
                        assert list(map(len, groups)) == [17, 8, 5, 3, 15, 5], groups
                        (output / "element-shortcuts.json").write_text(json.dumps(groups))
                        print("PASS: Ctrl+/ opened Element's 53 chat shortcuts in six groups.", flush=True)
                        tabs = page.locator(".mx_UserSettingsDialog .mx_TabbedView_tabLabels").get_by_role("tab")
                        keyboard = tabs.filter(has_text="Keyboard")
                        expect(keyboard).to_have_attribute("aria-selected", "true")
                        names = tabs.all_text_contents()
                        assert names[:7] == ["Account", "Sessions", "Appearance", "Notifications",
                                             "Preferences", "Keyboard", "Sidebar"], names
                        assert names[-1] == "Help & About", names
                        keyboard.focus()
                        for key, index in [("Home", 0), ("ArrowUp", -1), ("ArrowDown", 0), ("End", -1)]:
                            page.keyboard.press(key)
                            expect(tabs.nth(index)).to_be_focused()
                            expect(keyboard).to_have_attribute("aria-selected", "true")
                        for width, size in [(1120, 220), (640, 40)]:
                            page.set_viewport_size({"width":width, "height":740})
                            expect(keyboard).to_have_css("width", f"{size}px")
                            expect(keyboard).to_have_css("height", "40px")
                            page.screenshot(path=output / f"element-settings-tabs-{width}.png")
                            dialog = page.locator(".mx_UserSettingsDialog")
                            tabs.nth(2).press("Enter")
                            expect(tabs.nth(2)).to_have_attribute("aria-selected", "true")
                            expect(dialog.get_by_role("radio", name="Dark", exact=True)).to_be_checked()
                            page.screenshot(path=output / f"element-appearance-tabs-{width}.png")
                            tabs.nth(6).click()
                            expect(tabs.nth(6)).to_have_attribute("aria-selected", "true")
                            from sidebar_journey import element_sidebar
                            element_sidebar(page, dialog, output, width)
                            keyboard.press("Space")
                            expect(keyboard).to_have_attribute("aria-selected", "true")
                            print(f"PASS: Element opened Appearance, Sidebar and Keyboard at {width} px.", flush=True)
                        from preferences_tabs_journey import element as preferences_tabs
                        preferences_tabs(page, output)
                        # The compact layout remounts the tab labels on resize.
                        tabs.last.press("Enter")
                        expect(tabs.last).to_have_attribute("aria-selected", "true")
                        print("PASS: Element settings tabs wrapped without selecting. Enter chose Help & About. Tabs:", names, flush=True)
                        return
                    if mode == "--media":
                        exchange_image(page, root, output)
                        return
                    if mode == "--mjolnir":
                        compare_policies(page)
                        return
                    if mode == "--messages":
                        exchange_messages(page, output)
                        return
                    if mode == "--appearance":
                        compare_preferences(page, root, output)
                        return
                    if mode == "--desktop-menus":
                        page.get_by_role("button", name="User menu").first.click()
                        page.get_by_role("menuitem", name="All settings", exact=True).click()
                        dialog = page.locator(".mx_UserSettingsDialog")
                        dialog.get_by_text("Preferences", exact=True).first.click()
                        label = "Always show the window menu bar"
                        pinned = dialog.get_by_role("switch", name=label)
                        expect(pinned).not_to_be_checked()
                        expect(dialog.get_by_role("switch", name="Warn before quitting")).to_be_checked()
                        height = page.evaluate("innerHeight")
                        dialog.get_by_text(label, exact=True).click()
                        expect(pinned).to_be_checked()
                        page.wait_for_function("h => innerHeight < h", arg=height)
                        # The native menu sits above Electron's web contents.
                        shot = output / "element-native-menu.png"
                        deadline = time.monotonic() + 10
                        while True:
                            subprocess.run(["import", "-window", window, str(shot)], check=True)
                            png = subprocess.check_output(["magick", str(shot), "-crop", "500x28+0+0", "-resize", "200%", "png:-"])
                            labels = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "7"],
                                input=png, capture_output=True, check=True).stdout.decode()
                            if all(name in labels for name in ("File", "Edit", "View", "Window", "Help")):
                                break
                            assert time.monotonic() < deadline, labels
                        dialog.get_by_text(label, exact=True).click()
                        expect(pinned).not_to_be_checked()
                        page.wait_for_function("h => innerHeight === h", arg=height)
                        print("PASS: Element Desktop showed and hid its native menu bar. Quit warnings were on by default.", flush=True)
                        return
                    if mode == "--directory":
                        def explore(show_labelled):
                            page.evaluate("location.hash = '/home'")
                            page.locator(".mx_HomePage").get_by_text("Explore Public Rooms").click()
                            dialog = page.locator(".mx_SpotlightDialog")
                            dialog.get_by_role("textbox", name="Search").fill("Garden")
                            expect(dialog.get_by_text("Garden Fern", exact=True)).to_be_visible()
                            for name in ("Garden Moss", "Garden NSfW"):
                                expect(dialog.get_by_text(name, exact=True)).to_have_count(int(show_labelled))
                            if not show_labelled:
                                from picker_directory_journey import check_public_row
                                fern = dialog.locator(".mx_SpotlightDialog_option").filter(has_text="Garden Fern")
                                for width in (640, 1120):
                                    page.set_viewport_size({"width":width, "height":740})
                                    expect(fern).to_be_visible()
                                    image = os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/element-public-{width}.png"
                                    page.screenshot(path=image)
                                    box = fern.bounding_box()
                                    print(f"Element {width} public room: {box}", flush=True)
                                    check_public_row(width, [box[k] for k in ("x", "y", "width", "height")], image)
                            dialog.locator(".mx_GenericDropdownMenu_button").click()
                            page.get_by_role("menuitemradio", name="Orchard bridge").click()
                            expect(dialog.get_by_text("Garden Apple", exact=True)).to_be_visible()
                            expect(dialog.get_by_text("Garden Fern", exact=True)).to_have_count(0)
                            dialog.locator(".mx_GenericDropdownMenu_button").click()
                            # The first group is this homeserver; configured servers also offer Matrix.
                            page.get_by_role("menuitemradio", name="Matrix", exact=True).first.click()
                            expect(dialog.get_by_text("Garden Fern", exact=True)).to_be_visible()
                            page.keyboard.press("Escape")
                        explore(False)
                        page.get_by_role("button", name="User menu").first.click()
                        page.get_by_role("menuitem", name="All settings", exact=True).click()
                        dialog = page.locator(".mx_UserSettingsDialog")
                        dialog.get_by_text("Preferences", exact=True).first.click()
                        dialog.get_by_text("Show NSFW content", exact=True).click()
                        expect(dialog.get_by_role("switch", name="Show NSFW content")).to_be_checked()
                        page.keyboard.press("Escape")
                        explore(True)
                        setting = Request(server + "/_matrix/client/v3/user/" + session["user_id"] + "/account_data/im.vector.web.settings",
                                          headers={"Authorization": "Bearer " + session["access_token"]})
                        deadline = time.monotonic() + 90
                        while time.monotonic() < deadline:
                            with urlopen(setting) as response:
                                if "SpotlightSearch.showNsfwPublicRooms" not in json.load(response):
                                    break
                            time.sleep(.25)
                        else:
                            raise AssertionError("directory override still present after reset")
                        explore(False)
                        return
                    if mode == "--composer":
                        page.get_by_role("button", name="User menu").first.click()
                        page.get_by_role("menuitem", name="All settings", exact=True).click()
                        dialog = page.locator(".mx_UserSettingsDialog")
                        dialog.get_by_text("Preferences", exact=True).first.click()
                        suggestions = dialog.get_by_role("switch", name="Enable Emoji suggestions while typing")
                        replacement_label = "Automatically replace plain text Emoji"
                        replacement = dialog.get_by_role("switch", name=replacement_label)
                        surround_label = "Surround selected text when typing special characters"
                        surround = dialog.get_by_role("switch", name=surround_label)
                        expect(surround).not_to_be_checked()
                        dialog.get_by_text(surround_label, exact=True).click()
                        expect(surround).to_be_checked()
                        expect(replacement).not_to_be_checked()
                        dialog.get_by_text(replacement_label, exact=True).click()
                        expect(replacement).to_be_checked()
                        expect(suggestions).to_be_checked()
                        dialog.get_by_text("Enable Emoji suggestions while typing", exact=True).click()
                        expect(suggestions).not_to_be_checked()
                        page.keyboard.press("Escape")
                        room = page.locator(".mx_RoomView_body")
                        moss = room.locator(".mx_EventTile").filter(has_text="Moss")
                        expect(moss).to_contain_text("Moss 🙂 mixD ❤️", timeout=45000)
                        room.get_by_text("Literal :-) end :D", exact=True).wait_for(timeout=90000)
                        room.get_by_text("Garden :sunflower", exact=True).wait_for(timeout=90000)
                        room.get_by_text("Orchard 🌻 blooms", exact=True).wait_for(timeout=90000)
                        page.get_by_role("button", name="User menu").first.click()
                        page.get_by_role("menuitem", name="All settings", exact=True).click()
                        dialog.get_by_text("Preferences", exact=True).first.click()
                        expect(suggestions).to_be_checked()
                        expect(replacement).not_to_be_checked()
                        print("PASS: Element read the restored emoji suggestion preference from Chatrix.", flush=True)
                        expect(surround).not_to_be_checked()
                        page.keyboard.press("Escape")
                        expect(room.locator("code").filter(has_text="Fern *spores*")).to_be_visible(timeout=60000)
                        guide = room.get_by_role("link", name="Field guide", exact=True)
                        expect(guide).to_have_attribute("href", "https://example.org/ferns", timeout=60000)
                        quote = room.locator("blockquote").filter(has_text="Under the canopy")
                        expect(quote).to_contain_text("New shoots", timeout=60000)
                        print("PASS: Element displayed literal asterisks in code, a named link with the typed URL, and both lines of the quote.", flush=True)
                        composer = page.locator(".mx_MessageComposer [contenteditable=true]").first
                        composer.fill("Poppy")
                        composer.press("Control+a")
                        bar = page.locator(".mx_MessageComposerFormatBar_shown")
                        expect(bar).to_be_visible()
                        geometry = bar.evaluate("""bar => {
                            const selection = document.getSelection().getRangeAt(0).getBoundingClientRect();
                            const bounds = bar.getBoundingClientRect();
                            return {left:bounds.left, bottom:bounds.bottom, textLeft:selection.left, textTop:selection.top,
                                buttons:[...bar.querySelectorAll('button')].map(button => {
                                    const r = button.getBoundingClientRect();
                                    return {width:r.width, height:r.height};
                                })};
                        }""")
                        assert len(geometry["buttons"]) == 6, geometry
                        assert all(b == {"width":28, "height":28} for b in geometry["buttons"]), geometry
                        assert abs(geometry["left"] - geometry["textLeft"]) <= 1, geometry
                        assert geometry["bottom"] <= geometry["textTop"], geometry
                        page.screenshot(path=str(output / "element-selection-formatting.png"))
                        buttons = bar.locator("button")
                        buttons.first.focus()
                        page.keyboard.press("ArrowRight")
                        expect(buttons.nth(1)).to_be_focused()
                        page.keyboard.press("Space")
                        expect(composer).to_contain_text("Poppy")
                        composer.press("Enter")
                        expect(page.locator(".mx_EventTile em").filter(has_text=re.compile("^Poppy$"))).to_be_visible()
                        expect(bar).to_have_count(0)
                        print("PASS: Element placed six 28px formatting buttons above the selected word. Right and Space activated Italic; Enter sent the emphasized text and hid the bar.", flush=True)
                        composer.fill("Meadow Poppy\nClover")
                        composer.press("Control+Home")
                        for _ in range(7):
                            page.keyboard.press("ArrowRight")
                        page.keyboard.press("Control+Shift+End")
                        expect(bar).to_be_visible()
                        geometry = bar.evaluate("""bar => {
                            const selection = document.getSelection().getRangeAt(0).getBoundingClientRect();
                            const bounds = bar.getBoundingClientRect();
                            return {left:bounds.left, bottom:bounds.bottom, textLeft:selection.left, textTop:selection.top};
                        }""")
                        assert abs(geometry["left"] - geometry["textLeft"]) <= 1, geometry
                        assert geometry["bottom"] <= geometry["textTop"], geometry
                        page.screenshot(path=str(output / "element-selection-multiline.png"))
                        composer.press("Control+a")
                        composer.press("Backspace")
                        expect(bar).to_have_count(0)
                        print("PASS: Element anchored a partial multiline selection at its bounding rectangle's top-left corner.", flush=True)
                        return
                    if mode == "--emoji":
                        large = page.locator(".mx_EventTile_bigEmoji")
                        expect(large).to_have_count(1)
                        expect(large).to_have_css("font-size", "48px")
                        page.get_by_role("button", name="User menu").first.click()
                        page.get_by_role("menuitem", name="All settings", exact=True).click()
                        dialog = page.locator(".mx_UserSettingsDialog")
                        dialog.get_by_text("Preferences", exact=True).first.click()
                        toggle = dialog.get_by_role("switch", name="Enable big emoji in chat")
                        expect(toggle).to_be_checked()
                        dialog.get_by_text("Enable big emoji in chat", exact=True).click()
                        expect(toggle).not_to_be_checked()
                        page.keyboard.press("Escape")
                        # Element rebuilds the message body when the room is reopened.
                        setting = Request(server + "/_matrix/client/v3/user/" + session["user_id"] + "/account_data/im.vector.web.settings",
                                          headers={"Authorization": "Bearer " + session["access_token"]})
                        deadline = time.monotonic() + 90
                        while time.monotonic() < deadline:
                            with urlopen(setting) as response:
                                if "TextualBody.disableBigEmoji" not in json.load(response):
                                    break
                            time.sleep(.25)
                        else:
                            raise AssertionError("Chatrix did not remove the emoji size override")
                        page.reload()
                        expect(large).to_have_count(1, timeout=30000)
                        print("PASS: resetting the preference in Chatrix restored Element's 48 px emoji-only message.", flush=True)
                        return
                    if mode == "--previews":
                        page.get_by_role("button", name="User menu").first.click()
                        page.get_by_role("menuitem", name="All settings", exact=True).click()
                        dialog = page.locator(".mx_UserSettingsDialog")
                        dialog.get_by_text("Preferences", exact=True).first.click()
                        dialog.get_by_text("Always hide", exact=True).click()
                        expect(dialog.get_by_role("radio", name="In private rooms")).to_be_checked(timeout=90000)
                        print("PASS: Element received the private-room media preview choice from Chatrix.", flush=True)
                        from room_media_journey import element
                        element(page, shot)
                        return
                    if mode == "--sidebar":
                        compare_sidebar(page, output, server, session)
                        return
                    if mode == "--notifications":
                        compare_notifications(page, output)
                        return
                    page.get_by_role("button", name="Room info", exact=True).first.click()
                    panel = page.locator(".mx_RightPanel")
                    panel.get_by_role("menuitem", name="People").wait_for()
                    shot("details")
                    panel.get_by_role("menuitem", name="People").click()
                    panel.get_by_text("bob", exact=True).first.click()
                    panel.get_by_text("@bob:chatrix.test", exact=True).first.wait_for()
                    shot("profile")
                    page.get_by_role("button", name="User menu").first.click()
                    page.get_by_role("menuitem", name="All settings", exact=True).click()
                    page.locator(".mx_UserSettingsDialog").wait_for()
                    shot("settings")
                except Exception:
                    if mode == "--help-tabs":
                        raise  # Never dump the Help panel or its disclosure on failure.
                    page.screenshot(path=str(output / "element-failure.png"))
                    print(page.locator("body").inner_text()[:2500])
                    raise
        finally:
            proc.terminate()
            proc.wait(timeout=20)


if __name__ == "__main__":
    assert shutil.which("element-desktop")
    output = Path(os.environ.get("CHATRIX_TEST_ARTIFACTS") or tempfile.mkdtemp(prefix="element-reference-"))
    output.mkdir(parents=True, exist_ok=True)
    print("Reference output:", output, flush=True)
    mode = next(iter(sys.argv[1:]), None)
    if mode == "--conditional-tabs":
        from conditional_tabs_journey import HIDDEN, LOCKED
        with tempfile.TemporaryDirectory(prefix="element-fixture-") as tmp:
            device = capture(Path(tmp), output, mode, labs={})
            for labs in (HIDDEN, LOCKED):
                capture(Path(tmp), output, mode, resume_device=device, labs=labs)
        sys.exit(0)
    if mode == "--join-requests":
        with tempfile.TemporaryDirectory(prefix="element-fixture-") as tmp:
            capture(Path(tmp), output, "--requests-off")
    deployments = [(True, True), (False, True), (False, False)] if mode == "--room-alternatives" else [(None, True)]
    for federate, advanced in deployments:
        with tempfile.TemporaryDirectory(prefix="element-fixture-") as tmp:
            device = capture(Path(tmp), output, mode, federate=federate, advanced=advanced)
            if mode == "--room-sound":
                from room_sound_journey import element_restart
                capture(Path(tmp), output, mode, resume_device=device, on_room=lambda page: element_restart(page, output))
            if mode in ("--recovery-indicator", "--redaction-levels"):
                capture(Path(tmp), output, mode, resume_device=device)
