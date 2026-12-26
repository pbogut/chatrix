"""Review simultaneous knocks in Room settings on the same disposable Synapse."""
import json
import os
import re
from pathlib import Path
from threading import Event
from urllib.parse import quote, unquote

from devtools_journey import matrix
from role_order_journey import mxid, state
from room_loading_journey import matrix_proxy
from room_tabs_journey import CHATRIX_SIZES, GENERAL, SECURITY
from unban_permissions_journey import post


CHARLIE, FERN = mxid("charlie"), mxid("fern")
THEMES = ("dark", "light")
WIDTHS = (1120, 640, 600)
CHARLIE_COLOR = {"dark": (71, 0, 0), "light": (255, 239, 228)}
REASONS = {
    CHARLIE: "Please let me join the workshop. " * 4 + "Dandelion",
    FERN: "I would like to share some seeds. " * 4 + "Bluebells",
}


def short(user):
    return REASONS[user][:120] + "…"


class Workshop:
    def __init__(self, server):
        self.server = server
        self.id = os.environ["CHATRIX_TEST_ROOM"]
        self.room = quote(self.id, safe="")
        self.users = {}
        self.owner = self.login(mxid("alice"))
        self.power = state(self.id) + "m.room.power_levels"
        self.original = matrix(server, self.owner, self.power)

    def login(self, user):
        if user not in self.users:
            self.users[user] = post(self.server, "login", {
                "type": "m.login.password", "user": user, "password": "chatrix-test-password"})
        return self.users[user]

    def rule(self, value):
        return matrix(self.server, self.owner, state(self.id) + "m.room.join_rules", {"join_rule": value})

    def levels(self, invite=50, kick=50):
        users = {**self.original.get("users", {}), mxid("bob"): 50}
        return matrix(self.server, self.owner, self.power, {**self.original, "users": users, "invite": invite, "kick": kick})

    def member(self, user):
        path = state(self.id) + "m.room.member/" + quote(user, safe="") + "?format=event"
        return matrix(self.server, self.owner, path)

    def knock(self, user, reason=None):
        body = {"reason": REASONS[user] if reason is None else reason}
        post(self.server, "knock/" + self.room, body, self.login(user))
        event = self.member(user)
        assert event["content"]["membership"] == "knock" and event["content"]["reason"] == body["reason"]
        return event

    def leave(self, user):
        post(self.server, "rooms/" + self.room + "/leave", {}, self.login(user))
        assert self.member(user)["content"]["membership"] == "leave"


def element(page, server, shot, enabled):
    from playwright.sync_api import expect

    room = Workshop(server)
    tab = page.get_by_role("tab", name="People", exact=True)
    settings = page.get_by_role("button", name="Open room settings")
    settings.click()
    expect(page.get_by_role("tab", name="General", exact=True)).to_be_visible()
    expect(tab).to_have_count(0)
    room.levels()
    event = room.rule("knock")
    page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
        .currentState.getStateEvents('m.room.join_rules', '').getId() === id""", arg=[room.id, event["event_id"]])
    if not enabled:
        expect(tab).to_have_count(0)
        room.rule("invite")
        print("PASS: Element hid People in a knock room with the feature off.", flush=True)
        return
    general = page.get_by_role("tab", name="General", exact=True)
    general.focus()
    page.keyboard.press("ArrowDown")
    expect(tab).to_be_focused()
    expect(general).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Enter")
    expect(tab).to_be_focused()
    expect(tab).to_have_attribute("aria-selected", "true")
    expect(page.get_by_text("No requests", exact=True)).to_be_visible()
    rows = page.locator(".mx_PeopleRoomSettingsTab_knock")
    first, second = [rows.filter(has_text=user) for user in REASONS]
    for user in REASONS:
        room.knock(user)
    expect(rows).to_have_count(2)
    expect(first).to_contain_text(short(CHARLIE))
    expect(second).to_contain_text(short(FERN))
    first.get_by_text("See more").click()
    second.get_by_text("See more").press("Enter")
    expect(first).to_contain_text(REASONS[CHARLIE])
    expect(second).to_contain_text(REASONS[FERN])
    first.get_by_text("See less").press("Space")
    expect(first).to_contain_text(short(CHARLIE))
    expect(second).to_contain_text(REASONS[FERN])
    second.get_by_text("See less").click()
    expect(second).to_contain_text(short(FERN))
    print("PASS: Element expanded both reasons, then collapsed each separately.", flush=True)

    for theme in THEMES:
        if theme == "light":
            page.keyboard.press("Escape")
            page.get_by_role("button", name="User menu").first.click()
            page.get_by_role("menuitem", name="All settings", exact=True).click()
            dialog = page.locator(".mx_UserSettingsDialog")
            dialog.get_by_text("Appearance", exact=True).first.click()
            dialog.get_by_text("Light", exact=True).click()
            expect(dialog.get_by_role("radio", name="Light", exact=True)).to_be_checked()
            page.keyboard.press("Escape")
            settings.click()
            tab.click()
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 740})
            expect(first).to_be_visible()
            expect(second).to_contain_text(short(FERN))
            expect(first).to_have_css("font-family", re.compile("Noto Sans"))
            expect(first.locator("time")).to_have_text(re.compile(r"\d\d:\d\d"))
            avatar = first.locator("[data-color]").first
            expect(avatar).to_have_css("background-color", f"rgb{CHARLIE_COLOR[theme]}")
            assert avatar.bounding_box()["width"] == avatar.bounding_box()["height"] == 42
            deny, approve = first.locator(".mx_PeopleRoomSettingsTab_action").all()
            x, y = deny.bounding_box(), approve.bounding_box()
            assert x["width"] == x["height"] == y["width"] == y["height"] == 32
            assert y["x"] == x["x"] + 44
            expect(tab).to_have_attribute("aria-selected", "true")
            print("Element", theme, width, "People", tab.bounding_box(), "request", first.bounding_box(), x, flush=True)
            shot(f"{theme}-{width}-requests")
            if width < 1120:
                approve.scroll_into_view_if_needed()
                expect(approve).to_be_in_viewport()
                shot(f"{theme}-{width}-actions")
                avatar.scroll_into_view_if_needed()
        page.set_viewport_size({"width": 1120, "height": 740})
    approve = first.get_by_role("button", name="Approve")
    deny = second.get_by_role("button", name="Deny")
    for user, action, endpoint, row, peer in (
        (CHARLIE, approve, "invite", first, second),
        (FERN, deny, "kick", second, first),
    ):
        routes = []
        page.route("**/" + endpoint, lambda route: routes.append(route), times=1)
        with page.expect_request(lambda r: r.method == "POST" and r.url.endswith("/" + endpoint)):
            action.click()
        for name in ("Deny", "Approve"):
            expect(row.get_by_role("button", name=name)).to_be_disabled()
            expect(peer.get_by_role("button", name=name)).to_be_enabled()
        shot("waiting-" + endpoint)
        assert len(routes) == 1
        room.levels(**{endpoint: 75})
        with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/" + endpoint)) as result:
            routes[0].continue_()
        assert result.value.status == 403 and result.value.json()["errcode"] == "M_FORBIDDEN"
        page.get_by_role("button", name="OK", exact=True).click()
        assert room.member(user)["content"]["membership"] == "knock"
        room.levels()
        expect(action).to_be_enabled()
        print(f"PASS: Element disabled only {user}'s actions during /{endpoint}, showed the rejection and allowed retry.", flush=True)

    for user, action, other, endpoint, membership, levels in (
        (CHARLIE, approve, "Deny", "invite", "invite", {"kick": 75}),
        (FERN, deny, "Approve", "kick", "leave", {"invite": 75}),
    ):
        room.levels(**levels)
        expect(action).to_be_enabled()
        expect(rows.filter(has_text=user).get_by_role("button", name=other)).to_be_disabled()
        with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/" + endpoint)) as result:
            if user == CHARLIE:
                action.press("Enter")
            else:
                action.click()
        assert result.value.status == 200 and result.value.request.post_data_json["user_id"] == user
        assert room.member(user)["content"]["membership"] == membership
        expect(rows.filter(has_text=user)).to_have_count(0)
    expect(page.get_by_text("No requests", exact=True)).to_be_visible()
    room.leave(CHARLIE)
    room.rule("invite")
    expect(tab).to_have_count(0)
    print("PASS: Element invited Charlie with invite only and denied Fern with kick only. Synapse recorded invite and leave.", flush=True)


def chatrix(bob, server, until):
    sync = Event()
    sync.set()
    reading, resume_read = Event(), Event()
    refuse_list = Event()
    hold_path = "/state/m.room.member/" + mxid("bob")
    rate_limit = Event()
    expire = Event()
    invite, kick = Event(), Event()
    for gate in (resume_read, invite, kick):
        gate.set()
    posts = []

    def intercept(path, body):
        if not resume_read.is_set() and unquote(path).rstrip("/").endswith(hold_path):
            reading.set()
            assert resume_read.wait(45)
            if path.endswith("/members"):
                return 403, {"errcode": "M_FORBIDDEN", "error": "Old People list"}
        if path.endswith("/members") and refuse_list.is_set():
            return 403, {"errcode": "M_FORBIDDEN", "error": "New list unavailable"}
        if path.endswith(("/invite", "/kick")):
            posts.append((path.split("/")[-1], json.loads(body)["user_id"]))
            gate = invite if path.endswith("/invite") else kick
            assert gate.wait(45)
            if rate_limit.is_set():
                return 429, {"errcode": "M_LIMIT_EXCEEDED", "error": "Retry later", "retry_after_ms": 10}
            if expire.is_set():
                expire.clear()
                return 401, {"errcode": "M_UNKNOWN_TOKEN", "error": "Expired during review"}

    def delay_sync(_):
        assert sync.wait(45)

    bob.login(server=matrix_proxy(server, bob.cleanup, intercept, edit_sync=delay_sync))
    bob.cleanup.callback(sync.set)
    bob.cleanup.callback(resume_read.set)
    bob.cleanup.callback(invite.set)
    bob.cleanup.callback(kick.set)
    room = Workshop(server)
    room.levels()
    bob.type_message("PeopleDraft")
    bob.press_button("Room info")
    bob.press_button("Open room settings")
    bob.button_bounds("Security & Privacy")
    assert "People" not in json.loads(bob.accessible_controls())

    def selected(name, people=True, size=None):
        def matches():
            tabs = json.loads(bob.accessible_controls("--tabs"))
            if size:
                width, x, y, *_ = size
                if ["People", name == "People", x, y + 40, 40 if width < 640 else 220, 40] not in tabs:
                    return False
            return (("People" in [tab[0] for tab in tabs]) == people and
                    [t for t, active, *_ in tabs if active] == [name] and tabs)
        return until(f"{name} selected, People available: {people}", matches, 10)

    def focused(label):
        until(f"focus on {label}", lambda: label in json.loads(bob.accessible_controls("--focused")), 5)

    def key(stroke, label):
        bob.xdo("key", stroke)
        focused(label)

    def status(text):
        until(text, lambda: text in json.loads(bob.accessible_controls("--status")), 10)

    def click(label, times=1):
        x, y, w, h = bob.button_bounds(label)
        assert y >= 0 and y + h <= height - 32, (label, y, h)
        bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", "--repeat", times, 1)

    def actions(user, approve=True, deny=True):
        for action, expected in (("Approve ", approve), ("Deny ", deny)):
            label = action + user
            until(f"{label} enabled={expected}",
                  lambda: bob.accessible_controls("--can-press", label).strip() == json.dumps(expected), 10)

    def error(text):
        until(text, lambda: any(text in line for line in json.loads(bob.accessible_controls("--status"))), 10)

    def unchanged(event):
        assert room.member(event["state_key"])["event_id"] == event["event_id"]

    height = 740
    bob.focus_button(GENERAL)
    room.rule("knock")
    selected(GENERAL)
    key("Down", "People")
    selected(GENERAL)
    key("Return", "People")
    selected("People")
    status("No requests")
    key("Tab", "Back to General")
    key("shift+Tab", "People")
    key("Home", GENERAL)
    selected("People")
    key("space", GENERAL)
    selected(GENERAL)
    click("People")
    selected("People")
    focused("People")
    status("No requests")
    for user in REASONS:
        room.knock(user)
        status(short(user))
    click("See more " + CHARLIE)
    status(REASONS[CHARLIE])
    bob.focus_button("See more " + FERN)
    bob.xdo("key", "Return")
    status(REASONS[FERN])
    status(REASONS[CHARLIE])
    bob.focus_button("See less " + CHARLIE)
    bob.xdo("key", "space")
    status(short(CHARLIE))
    status(REASONS[FERN])
    click("See less " + FERN)
    status(short(FERN))
    print("PASS: Chatrix expanded and collapsed two long reasons independently by pointer and keyboard.", flush=True)

    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    appearance = bob.data / bob.session()["store"] / "appearance.json"
    for theme in THEMES:
        if theme == "light":
            bob.press_button("Back to chat")
            bob.open_settings()
            bob.press_button("Appearance")
            bob.press_button("Light")
            bob.button_bounds("✓ Light")
            bob.press_button("Back to chat")
            bob.press_button("Open room settings")
            bob.press_button("People")
        for size in CHATRIX_SIZES:
            width, x, y, left, usable = size
            bob.xdo("windowsize", "--sync", bob.window, width, 740, "mousemove", "--window", bob.window, 5, 5)
            tabs = selected("People", size=size)
            for user in REASONS:
                status(short(user))
            assert not json.loads(appearance.read_text()).get("useSystemFont")
            assert bob.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
            assert bob.corner() == ("101317" if theme == "dark" else "ffffff")
            row = json.loads(bob.accessible_controls("--group-bounds", "Join request " + CHARLIE))
            assert bob.color_area(CHARLIE_COLOR[theme], f"42x42+{row[0]}+{row[1]}") > 1000
            assert any(re.fullmatch(r"\d\d:\d\d", text) for text in json.loads(bob.accessible_controls("--status")))
            deny, approve = [bob.button_bounds(action + CHARLIE) for action in ("Deny ", "Approve ")]
            assert deny[2:] == approve[2:] == [32, 32] and approve[0] == deny[0] + 44
            assert row[0::2] == [left, usable], row
            assert approve[0] + 32 == left + usable and approve[1] == deny[1] >= row[1], (row, deny, approve)
            print("Chatrix", theme, width, "People", tabs[1], "request", row, deny, flush=True)
            name = f"{theme}-{width}-requests.png"
            image = output / ("chatrix-" + name)
            bob.run("import", "-window", bob.window, str(image))
            bob.run("convert", str(output / ("element-" + name)), str(image), "+append", str(output / ("pair-" + name)))
            if width < 1120:
                click("See more " + CHARLIE)
                status(REASONS[CHARLIE])
                bob.xdo("key", "Return")
                status(short(CHARLIE))
                for action in ("Deny ", "Approve "):
                    key("Tab", action + CHARLIE)
        bob.xdo("windowsize", "--sync", bob.window, 1120, 740)
        selected("People", size=CHATRIX_SIZES[0])

    def visible(label):
        def check():
            bx, by, bw, bh = bob.button_bounds(label)
            return left <= bx and 0 < bw <= left + usable - bx and y <= by and 0 < bh <= height - 32 - by
        until(f"{label} visible at {width} x {height}", check, 5)

    click(GENERAL)
    selected(GENERAL)
    bob.xdo("mousemove", "--window", bob.window, 560, 585, "click", "--repeat", 12, 5)
    bob.click("Name", 28)
    bob.xdo("key", "ctrl+a", "type", "Orchard")
    bob.button_bounds("Save changes")
    height = 560
    for size in CHATRIX_SIZES:
        width, x, y, left, usable = size
        bob.xdo("windowsize", "--sync", bob.window, width, height)
        selected(GENERAL if width == 1120 else "People", size=size)
        click(SECURITY)
        selected(SECURITY)
        click("People")
        tabs = selected("People")
        status(short(FERN))
        for label in ("Back to General", "Back to chat", "Refresh"):
            key("Tab", label)
            visible(label)
        for user in REASONS:
            for action in ("See more ", "Deny ", "Approve "):
                key("Tab", action + user)
                visible(action + user)
        key("shift+Tab", "Deny " + FERN)
        key("shift+Tab", "See more " + FERN)
        key("space", "See less " + FERN)
        visible("See less " + FERN)
        status(REASONS[FERN])
        bob.xdo("mousemove", "--window", bob.window, left + 100, 430, "click", "--repeat", 10, 5)
        assert bob.button_bounds("Back to General")[1] < y
        assert selected("People") == tabs
        bob.run("import", "-window", bob.window, output / f"chatrix-short-{width}.png")
        click(GENERAL)
        selected(GENERAL)
        visible("Back to settings")
        bob.button_bounds("Save changes")
        click("People")
        selected("People")
        status(short(FERN))
        visible("Back to General")
    print("PASS: At 560 px tall Tab revealed both decisions and See more at all three widths. Wheel scrolling kept the tabs fixed. Both pages reopened at the top.", flush=True)
    height = 740
    bob.xdo("windowsize", "--sync", bob.window, 1120, height)
    selected("People", size=CHATRIX_SIZES[0])
    click("Back to General")
    selected(GENERAL)
    focused("Back to settings")
    bob.xdo("mousemove", "--window", bob.window, 560, 585, "click", "--repeat", 12, 5)
    bob.click("Name", 28)
    bob.check_focused_text("Orchard")
    assert matrix(server, room.owner, state(room.id) + "m.room.name")["name"] == "Encrypted workshop"
    click("People")
    selected("People")
    key("Tab", "Back to General")
    bob.xdo("key", "Escape")
    bob.see("PeopleDraft", left=440)
    bob.press_button("Open room settings")
    selected(GENERAL)
    click("People")
    status(short(FERN))

    for user in REASONS:
        click("See more " + user)
        status(REASONS[user])
    sync.clear()
    try:
        before = room.member(CHARLIE)
        room.leave(CHARLIE)
        replacement = room.knock(CHARLIE)
        assert before["event_id"] != replacement["event_id"] and before["content"] == replacement["content"]
        click("Approve " + CHARLIE)
        error("membership changed")
        unchanged(replacement)
        assert not posts
    finally:
        sync.set()
    status(short(CHARLIE))
    status(REASONS[FERN])
    assert "membership changed" not in bob.accessible_controls("--status")
    sync.clear()
    try:
        room.leave(CHARLIE)
        click("Deny " + CHARLIE)
        error("membership changed")
        assert not posts and room.member(CHARLIE)["content"]["membership"] == "leave"
    finally:
        sync.set()
    until("withdrawal", lambda: CHARLIE not in bob.accessible_controls("--status"))
    room.knock(CHARLIE, REASONS[CHARLIE][:120])
    status(REASONS[CHARLIE][:120])
    assert "See more " + CHARLIE not in json.loads(bob.accessible_controls())
    print("PASS: With sync paused, Chatrix sent no POST for a replacement or withdrawal. Exactly 120 characters fit.", flush=True)

    bob.press_button("Back to General")
    bob.press_button("People")
    status(short(FERN))
    sync.clear()
    resume_read.clear()
    try:
        click("Approve " + FERN)
        assert reading.wait(10), "missing membership lookup"
        room.rule("invite")
        resume_read.set()
        error("join rule changed")
        assert not posts
    finally:
        resume_read.set()
        sync.set()
    selected(GENERAL, people=False)
    focused(GENERAL)
    key("Down", "Voice & Video")
    key("Home", GENERAL)
    room.rule("knock")
    selected(GENERAL)
    click("People")
    status(short(FERN))
    assert "join rule changed" not in bob.accessible_controls("--status")
    print("PASS: Changing to invite during the member lookup blocked a stale approval. Sync closed People.", flush=True)

    charlie = room.member(CHARLIE)
    fern = room.member(FERN)
    sync.clear()
    try:
        room.levels(invite=75, kick=75)
        for action, user in (("Approve ", CHARLIE), ("Deny ", FERN)):
            click(action + user)
            error("does not permit that action")
            bob.press_button("Back to General")
            bob.press_button("People")
            actions(user)
        assert not posts
        unchanged(charlie)
        unchanged(fern)
    finally:
        sync.set()
    actions(CHARLIE, False, False)
    actions(FERN, False, False)
    room.levels()
    actions(FERN)
    print("PASS: No invite or kick after power loss before sync. Both rows followed revocation and restoration.", flush=True)

    invite.clear()
    try:
        click("See more " + FERN)
        click("Approve " + FERN, times=2)
        until("delayed invite", lambda: posts)
        actions(FERN, False, False)
        status("Approving…")
        click(SECURITY)
        selected(SECURITY)
        focused(SECURITY)
        click("People")
        selected("People")
        actions(FERN, False, False)
        actions(CHARLIE)
        click("Deny " + FERN)
        bob.press_button("Back to chat")
        bob.press_button("Open room settings")
        bob.press_button("People")
        status(short(FERN))
        actions(FERN, False, False)
        click("Approve " + FERN)
        room.levels(invite=75)
        actions(CHARLIE, False, True)
    finally:
        invite.set()
    actions(FERN, False, True)
    assert posts == [("invite", FERN)]
    assert "M_FORBIDDEN" not in bob.accessible_controls("--text")
    unchanged(fern)
    room.levels()
    actions(CHARLIE)
    actions(FERN)
    print("PASS: Switching to Security and reopening settings kept Fern disabled. The previous visit's rejection and expansion stayed out.", flush=True)

    invite.clear()
    kick.clear()
    sync.clear()
    try:
        click("Approve " + CHARLIE, times=2)
        until("first invite", lambda: len(posts) >= 2)
        actions(CHARLIE, False, False)
        click("Deny " + CHARLIE)
        status("Approving…")
        actions(FERN)
        bob.focus_button("Deny " + FERN)
        bob.xdo("key", "space", "space")
        until("concurrent denial", lambda: len(posts) >= 3, 10)
        actions(FERN, False, False)
        status("Denying…")
        bob.run("import", "-window", bob.window, str(output / "chatrix-both-pending.png"))
        room.levels(invite=75, kick=75)
        invite.set()
        error("403 / M_FORBIDDEN")
        actions(CHARLIE)
        actions(FERN, False, False)
        status("Denying…")
        kick.set()
        actions(FERN)
        text = bob.accessible_controls("--text")
        assert text.count("403 / M_FORBIDDEN") == 2, text
        bob.run("import", "-window", bob.window, str(output / "chatrix-both-rejected.png"))
        assert posts[1:] == [("invite", CHARLIE), ("kick", FERN)]
        unchanged(charlie)
        unchanged(fern)
    finally:
        invite.set()
        kick.set()
        sync.set()
    actions(CHARLIE, False, False)
    actions(FERN, False, False)
    print("PASS: Synapse rejected both concurrent requests with 403. Repeated clicks and Space sent one POST per event.", flush=True)

    room.levels(kick=75)
    actions(CHARLIE, True, False)
    click("Deny " + CHARLIE)
    hold_path = "/members"
    reading.clear()
    resume_read.clear()
    sync.clear()
    try:
        bob.focus_button("Approve " + CHARLIE)
        bob.xdo("key", "Return")
        until("invite-only retry", lambda: room.member(CHARLIE)["content"]["membership"] == "invite")
        # Approving invalidates the SDK member list, even with /sync paused.
        assert reading.wait(10), "missing member list refresh"
        error("403 / M_FORBIDDEN")
        click(SECURITY)
        selected(SECURITY)
        click("People")
        selected("People")
        focused("People")
        # Distinguish the old response from the new visit's failed read.
        refuse_list.set()
        resume_read.set()
        error("New list unavailable")
        assert "Old People list" not in bob.accessible_controls("--text")
        assert "No requests" not in json.loads(bob.accessible_controls("--status"))
        focused("People")
        refuse_list.clear()
        click("Refresh")
        status(short(FERN))
        selected("People")
        assert CHARLIE not in bob.accessible_controls("--status")
        assert "M_FORBIDDEN" not in bob.accessible_controls("--text")
    finally:
        refuse_list.clear()
        resume_read.set()
        sync.set()
    print("PASS: Reopening People during /members hid the late 403. Refresh cleared the new read error and showed only Fern.", flush=True)
    room.levels(invite=75)
    actions(FERN, False, True)
    click("Approve " + FERN)
    sync.clear()
    try:
        click("Deny " + FERN)
        status("Denied")
        assert room.member(FERN)["content"]["membership"] == "leave"
        actions(FERN, False, False)
        bob.press_button("Back to General")
        bob.press_button("People")
        actions(FERN, False, False)
        click("Deny " + FERN)
        assert "M_FORBIDDEN" not in bob.accessible_controls("--text")
    finally:
        sync.set()
    status("No requests")
    assert posts[3:] == [("invite", CHARLIE), ("kick", FERN)]
    post(server, "join/" + room.room, {}, room.login(CHARLIE))
    assert room.member(CHARLIE)["content"]["membership"] == "join"
    prefix = "A" * 119
    reason = prefix + "🌷" + " Please save some meadow seeds." * 3
    name = "Fern " + "Wildflowers" * 22 + " Clover"
    matrix(server, room.login(FERN), "profile/" + quote(FERN, safe="") + "/displayname", {"displayname": name})
    request = room.knock(FERN, reason)
    assert request["content"]["displayname"] == name
    status(prefix + "…")
    click("See more " + FERN)
    status(reason)
    assert "M_FORBIDDEN" not in bob.accessible_controls("--text")
    print("PASS: Invite-only retry invited Charlie, who joined. Kick-only retry denied Fern, who knocked again.", flush=True)

    room.levels()
    actions(FERN)
    rate_limit.set()
    try:
        for action in ("Approve ", "Deny "):
            click(action + FERN)
            error("429 / M_LIMIT_EXCEEDED")
            actions(FERN)
        assert posts[5:] == [("invite", FERN), ("kick", FERN)]
        assert room.member(FERN)["content"]["membership"] == "knock"
    finally:
        rate_limit.clear()
    print("PASS: The proxy returned 429 on both decisions. Each stopped after one POST.", flush=True)

    height = 560
    for size in CHATRIX_SIZES:
        width, x, y, left, usable = size
        bob.xdo("windowsize", "--sync", bob.window, width, height)
        selected("People", size=size)
        bob.xdo("mousemove", "--window", bob.window, left + 90, 350, "click", "--repeat", 10, 4)
        nx, ny, nw, nh = json.loads(bob.accessible_controls("--paragraph-bounds", name))
        assert left <= nx and nx + nw <= left + usable and ny >= y and nh >= 40, (nx, ny, nw, nh)
        bob.run("import", "-window", bob.window, output / f"chatrix-name-{width}.png")
        bob.focus_button("Refresh")
        for action in ("See less ", "Deny ", "Approve "):
            key("Tab", action + FERN)
            visible(action + FERN)
        bob.xdo("key", "--delay", 150, "Page_Down", "Page_Down")
        text, = [s for s in json.loads(bob.accessible_controls("--status")) if "M_LIMIT_EXCEEDED" in s]
        until("People keyboard scroll", lambda:
              sum(json.loads(bob.accessible_controls("--status-bounds", text))[1::2]) <= height - 32, 5)
        for value in (reason, text):
            bx, by, bw, bh = json.loads(bob.accessible_controls("--status-bounds", value))
            assert left <= bx and bx + bw <= left + usable and y <= by and by + bh <= height - 32, (value, bx, by, bw, bh)
        bob.run("import", "-window", bob.window, output / f"chatrix-error-{width}.png")
        bob.xdo("key", "--delay", 150, "Page_Up", "Page_Up", "Page_Up")
        visible("Back to General")
    height = 740
    bob.xdo("windowsize", "--sync", bob.window, 1120, height)
    bob.xdo("key", "Escape")
    bob.button_bounds("Send message")
    device = bob.session()["session"]["device_id"]
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("PeopleDraft", left=440)
    assert bob.session()["session"]["device_id"] == device and bob.selected() == room.id
    bob.press_button("Open room settings")
    selected(GENERAL)
    click("People")
    status(prefix + "…")
    actions(FERN)
    unchanged(request)
    assert len(posts) == 7 and "M_LIMIT_EXCEEDED" not in bob.accessible_controls("--text")
    print("PASS: The long name, reason and error fit after keyboard scrolling. Restart kept the draft and original knock without replay.", flush=True)

    # Token renewal is separate from the SDK's HTTP retry policy. Reject
    # only the first attempt so an automatic replay would reach Synapse.
    for action, endpoint in (("Approve ", "invite"), ("Deny ", "kick")):
        start = len(posts)
        old = bob.session()["session"]["access_token"]
        expire.set()
        click(action + FERN)
        until("session renewed", lambda: bob.session()["session"]["access_token"] != old, 10)
        error("401 / M_UNKNOWN_TOKEN")
        actions(FERN)
        assert posts[start:] == [(endpoint, FERN)]
        assert room.member(FERN)["content"]["membership"] == "knock"
    print("PASS: Synapse renewed Bob's session after each 401. Neither decision was replayed.", flush=True)

    # Another moderator can admit Fern while Bob's checks are in progress.
    # His decision on the old knock must never kick a newly joined member.
    hold_path = "/state/m.room.join_rules"
    reading.clear()
    resume_read.clear()
    sync.clear()
    try:
        bob.focus_button("Deny " + FERN)
        bob.xdo("key", "Return")
        assert reading.wait(10), "missing join-rule lookup"
        post(server, "rooms/" + room.room + "/invite", {"user_id": FERN}, room.owner)
        post(server, "join/" + room.room, {}, room.login(FERN))
        resume_read.set()
        error("membership changed")
        assert len(posts) == 9 and room.member(FERN)["content"]["membership"] == "join"
    finally:
        resume_read.set()
        sync.set()
    status("No requests")
    print("PASS: Fern joined during the join-rule lookup. The final membership read stopped Deny before POST.", flush=True)
