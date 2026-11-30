"""Compare the three device-local room orders using the same seeded activity."""
RECENT = ["Maple", "Willow", "Larch"]
UNREAD = ["Willow", "Maple", "Larch"]
ALPHABETIC = ["Larch", "Maple", "Willow"]


def element(page):
    from playwright.sync_api import expect

    page.get_by_role("treeitem", name="Home").get_by_role("button", name="Home", exact=True).click()
    rows = page.locator(".mx_RoomListItemView").get_by_test_id("room-name")
    def check(expected):
        expect(rows.filter(has_text="Larch")).to_be_visible()
        expect(rows.filter(has_text="Maple")).to_be_visible()
        expect(rows.filter(has_text="Willow")).to_be_visible()
        assert [name for name in rows.all_text_contents() if name in RECENT] == expected

    check(RECENT)
    for choice, order in [("Unread first", UNREAD), ("A-Z", ALPHABETIC), ("Latest activity", RECENT)]:
        page.get_by_role("button", name="Room Options", exact=True).click()
        page.get_by_role("menuitemradio", name=choice, exact=True).click()
        check(order)
    print("PASS: Element reordered Larch, Maple and Willow by name, unread state and latest activity.", flush=True)


def chatrix(alice, until, new_device):
    def check(desktop, expected):
        def order():
            rows = sorted(desktop.words(), key=lambda word: int(word["top"]))
            return [r["text"] for r in rows if 74 < int(r["left"]) < 438 and r["text"] in RECENT]
        until(f"{desktop.name}: {expected}", lambda: order() == expected)

    def sort(title):
        alice.press_button("Room Options")
        alice.press_button(title)

    check(alice, RECENT)
    alice.type_message("WorkshopDraft", left=440)
    sort("Unread first")
    check(alice, UNREAD)
    sort("A-Z")
    check(alice, ALPHABETIC)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("WorkshopDraft", left=440)
    check(alice, ALPHABETIC)
    laptop = new_device()
    laptop.login("alice")
    check(laptop, RECENT)
    alice.click("Larch", left=74, right=438)
    alice.see("Larch", left=440)
    alice.type_message("LarchDraft", left=440)
    alice.xdo("key", "alt+Down")
    alice.see("Maple", left=440)
    alice.xdo("key", "alt+Up")
    alice.see("LarchDraft", left=440)
    sort("Latest activity")
    check(alice, RECENT)
    print("PASS: all three orders matched Element. A-Z survived restart and affected Alt+Down; a second device kept Latest activity.", flush=True)
