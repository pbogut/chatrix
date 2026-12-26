"""Compare existing room and space address editors on one disposable Synapse."""
import json
import os
from threading import Event
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen

from devtools_journey import matrix
from room_loading_journey import matrix_proxy


def element(page, shot):
    from playwright.sync_api import expect

    page.get_by_role("button", name="Open room settings").click()
    local_group = page.get_by_role("group", name="Local Addresses")
    local = local_group.get_by_role("textbox")
    other = page.get_by_role("group", name="Published Addresses").get_by_role("textbox")
    expect(local).to_have_attribute("maxlength", "241")
    expect(other).to_have_attribute("maxlength", "254")
    local.fill("a" * 242)
    expect(local).to_have_value("a" * 241)
    for value, error in [("bad name", "Some characters not allowed"), ("cedar", "This address is already in use")]:
        local.fill(value)
        local.press("Enter")
        expect(page.get_by_text(error, exact=True)).to_be_visible()
        expect(local).to_be_focused()
        expect(local).to_have_value(value)
    shot("taken-local")
    other.fill("cedar:chatrix.test")
    other.press("Enter")
    expect(page.get_by_text("This address does not point at this room", exact=True)).to_be_visible()
    expect(other).to_be_focused()
    shot("wrong-room")
    page.route("**/rooms/*/aliases*", lambda route: route.fulfill(
        status=403, json={"errcode": "M_FORBIDDEN", "error": "Address check unavailable"}), times=1)
    with page.expect_response(lambda r: "/aliases" in r.url and r.status == 403):
        page.get_by_role("tab", name="Security & Privacy").click()
    expect(page.get_by_text("To link to this room, please add an address.")).to_be_visible()
    expect(page.get_by_role("button", name="Retry")).to_have_count(0)
    shot("failed-address-list")
    page.keyboard.press("Escape")
    page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
    page.get_by_role("menuitem", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Security & Privacy").click()
    writes = []
    page.on("request", lambda r: writes.append(r.url) if r.method == "PUT" and "/state/m.room.canonical_alias" in r.url else None)
    other.fill("cedar:chatrix.test")
    with page.expect_response(lambda r: "/directory/room/" in r.url and "cedar" in r.url):
        other.press("Enter")
    expect(other).to_have_value("cedar:chatrix.test")
    local_group.locator("summary").click()
    expect(local).to_have_attribute("maxlength", "241")
    assert not writes
    shot("duplicate-space")
    print("PASS: Element capped local input at 241 characters, refocused invalid, taken and wrong-room addresses, showed the public room warning without Retry on HTTP 403 and skipped Lab's duplicate.", flush=True)


def run(app, server, workshop, until, owner):
    lookups, writes, lists = [], [], []
    release, sync = Event(), Event()
    release.set()
    sync.set()
    reject = None
    hold, wait_for_lookup = None, 1

    def intercept(path, body):
        nonlocal reject
        path = unquote(path)
        if path.endswith("/aliases"):
            lists.append(path)
        elif "/directory/room/" in path and not body:
            lookups.append(path.split("/directory/room/")[1])
        elif body and any(s in path for s in ("/directory/room/", "/state/m.room.canonical_alias", "/directory/list/room/")):
            writes.append((path, json.loads(body)))
        held_lookup = hold and path.endswith(hold) and lookups.count(hold) >= wait_for_lookup
        if held_lookup or (body and path.endswith("#rush:chatrix.test")):
            assert release.wait(45)
        if body and path.endswith("#basil:chatrix.test") and "room_id" in json.loads(body):
            # The mapping succeeds but the check before automatic publication fails.
            reject = "#basil:chatrix.test"
        elif reject and path.rstrip("/").endswith(reject) and (body or reject != "/state/m.room.canonical_alias"):
            reject = None
            return 403, {"errcode": "M_FORBIDDEN", "error": "Address check unavailable"}

    def delay_sync(_):
        assert sync.wait(45)

    app.login(server=matrix_proxy(server, app.cleanup, intercept, edit_sync=delay_sync))
    app.cleanup.callback(release.set)
    app.cleanup.callback(sync.set)
    session = app.session()
    selection = app.data / session["store"] / "selection.json"
    app.type_message("CrocusDraft")
    app.press_button("Lab")
    app.button_bounds("Open space menu")
    lab = until("Lab selected", lambda: (s := json.loads(selection.read_text())["space"]).startswith("!") and s)

    def api(path, value=None):
        return matrix(server, owner, path, value)

    def delete_mapping(path, account):
        request = Request(server + "/_matrix/client/v3/" + path, method="DELETE",
                          headers={"Authorization": "Bearer " + account["access_token"]})
        with urlopen(request, timeout=10) as response:
            assert response.status == 200

    def buttons():
        return json.loads(app.accessible_controls())

    def status(text):
        try:
            until(text, lambda: any(s == text or s.startswith(text + ": ")
                                   for s in json.loads(app.accessible_controls("--status"))), 12)
        except AssertionError:
            print("Status:", app.accessible_controls("--status"), "Lookups:", lookups, "Writes:", writes, flush=True)
            app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/address-failure.png")
            raise

    def stored():
        # Read both destinations as Alice directly, bypassing Bob's proxy and sync.
        result = {}
        for target in (workshop, lab):
            path = quote(target, safe="")
            room = "rooms/" + path
            events = {e["type"]: (e["event_id"], e["content"]) for e in api(room + "/state")
                      if e["type"] in ("m.room.canonical_alias", "m.room.join_rules", "m.room.topic")}
            local = sorted(api(room + "/aliases")["aliases"])
            for alias in local:
                assert api("directory/room/" + quote(alias, safe=""))["room_id"] == target
            visibility = api("directory/list/room/" + path)["visibility"]
            assert visibility == ("public" if target == lab else "private")
            result[target] = events, local, visibility
        return result

    def replace(text):
        app.xdo("key", "ctrl+a")
        app.xdo("type", text)

    def rejected(text, error):
        replace(text)
        app.xdo("key", "Return")
        status(error)
        app.check_focused_text(text)

    def delay_lookup(alias, number):
        nonlocal hold, wait_for_lookup
        hold, wait_for_lookup = alias, lookups.count(alias) + number
        release.clear()
        replace(alias)
        app.xdo("key", "Return")
        until(f"lookup {number} for {alias}", lambda: lookups.count(alias) == wait_for_lookup)

    app.press_button("Open room settings")
    reject = "/aliases"
    app.press_button("Security & Privacy")
    retry = "Could not check room addresses. Retry"
    app.focus_button(retry)
    assert "Add a room address" not in buttons()
    app.xdo("key", "Return")
    app.button_bounds("Add a room address")
    assert len(lists) == 2 and retry not in buttons()
    app.press_button("Add a room address")
    app.button_bounds("Create local address")
    before = stored()
    assert not before[workshop][1] and before[lab][1] == ["#cedar:chatrix.test"]
    app.press_button("Create local address")
    status("Enter a room address.")
    invalid = "Invalid room address. Try letters, numbers, dots, underscores or hyphens."
    for text in ["bad name", "#cedar", "a,b", "a%b", "cedar:chatrix.test", "bad "]:
        rejected(text, invalid)
    longest = "w" * (255 - len("#:chatrix.test"))
    rejected(longest + "x", "The full room address must fit in 255 characters.")
    assert not lookups and not writes
    taken = "This room address is already in use."
    rejected("cedar", taken)
    assert stored() == before and not writes
    print("PASS: Enter retried the failed public room lookup. Invalid and 256-byte local addresses never reached the directory. Cedar stayed in Lab and Bob could correct every input.", flush=True)

    failed = "Could not check the room address. Try again."
    hold = "#stale:chatrix.test"
    release.clear()
    replace("stale")
    app.xdo("key", "Return", "Return")
    until("pending lookup", lambda: hold in lookups)
    status("Checking room address…")
    replace("iris")
    reject = "#iris:chatrix.test"
    release.set()
    app.xdo("key", "Return")
    status(failed)
    app.check_focused_text("iris")
    assert lookups.count(hold) == 1 and not writes and stored() == before

    # Neither a lookup failure after creation nor a rejected state PUT should
    # leave the local address taken on retry.
    requests = len(lists)
    rejected("basil", failed)
    assert len(lists) == requests + 1, (requests, lists, lookups)
    # Ruma sends {} on a directory DELETE and the room ID on a PUT.
    assert [body for _, body in writes] == [{"room_id": workshop}, {}], writes
    assert stored() == before, (before, stored())
    reject = "/state/m.room.canonical_alias"
    save_error = "Could not save the published addresses. Refresh addresses and try again."
    rejected("iris", save_error)
    assert len(writes) == 5 and writes[-1][1] == {} and stored() == before, (writes, before, stored())
    app.xdo("key", "Return", "Return")
    iris = "#iris:chatrix.test"
    status("Main address: " + iris)
    assert len(writes) == 7 and stored()[workshop][1] == [iris]
    requests = len(lists)
    reject = "/aliases"
    app.press_button("Back to Security & Privacy")
    status("Who can join · public")
    app.button_bounds(retry)
    assert "Add a room address" not in buttons()
    app.press_button(retry)
    until("fresh check after Iris", lambda: len(lists) == requests + 2 and
          "Checking room addresses" not in app.accessible_controls("--status"))
    assert {retry, "Add a room address"}.isdisjoint(buttons())
    print("PASS: Editing cancelled the held availability result. HTTP 403 blocked Iris, then rejection of the first canonical write undid its mapping. Enter retried once and made Iris main.", flush=True)

    def profile_field(target):
        app.xdo("mousemove", "--window", app.window, 560, 580, "click", "--repeat", 12, 5)
        app.click("Topic" if target == workshop else "Description", 28)

    def open_editor(target, draft=False):
        if target == workshop:
            app.press_button("Open room settings")
        else:
            app.space_menu("Space settings")
        if draft:
            app.button_bounds("Leave room" if target == workshop else "Leave space")
            profile_field(target)
            app.xdo("type", "UnsavedProfile")
            app.button_bounds("Save changes")
        if target == lab:
            app.press_button("Security & Privacy")
        app.press_button("Room addresses")
        app.button_bounds("Add alternative")

    def chat():
        app.press_button("Back to chat")
        app.type_message("")
        app.check_focused_text("CrocusDraft")
        assert app.selected() == workshop and json.loads(selection.read_text())["space"] == lab

    def permission(target, level):
        state = "rooms/" + quote(target, safe="") + "/state/m.room.power_levels"
        powers = api(state)
        powers["events"]["m.room.canonical_alias"] = level
        api(state + "/", powers)

    chat()
    cedar = "#cedar:chatrix.test"
    wrong = "This address belongs to another room."
    duplicate = "This address is already published."
    for target, main, other, name in [(workshop, iris, cedar, "sorrel"), (lab, cedar, iris, longest)]:
        open_editor(target, draft=True)
        status("Main address: " + main)
        app.press_button("Show local addresses")
        app.press_button("Create local address")
        status("Enter a room address.")
        before, count = stored(), len(writes)
        lookups_before = len(lookups)
        rejected("bad#alias", invalid)
        rejected(longest + "x", "The full room address must fit in 255 characters.")
        assert len(lookups) == lookups_before
        rejected(main[1:].split(":")[0], taken)
        assert stored() == before and len(writes) == count
        if target == lab:
            release.clear()
            replace("rush")
            app.xdo("key", "Return")
            until("Rush PUT after availability check", lambda: len(writes) == count + 1)
            assert writes[-1][1] == {"room_id": lab}
            api("directory/room/%23rush%3Achatrix.test", {"room_id": workshop})
            before, count = stored(), len(writes)
            release.set()
            status(taken)
            app.check_focused_text("rush")
            assert stored() == before and len(writes) == count
        replace(name)
        app.xdo("key", "Return")
        alias = "#" + name + ":chatrix.test"
        app.button_bounds("Delete local address: " + alias)
        assert stored()[target][1] == sorted([*before[target][1], alias]) and len(writes) == count + 1
        app.press_button("Hide local addresses")
        app.press_button("Add alternative")
        status("Enter an address with a room name and server, such as garden:example.org.")
        before, count = stored(), len(writes)
        lookups_before = len(lookups)
        rejected(longest + "x:chatrix.test", "The full room address must fit in 255 characters.")
        assert len(lookups) == lookups_before
        rejected(other[1:], wrong)
        assert stored() == before and len(writes) == count
        if target == workshop:
            # Move Hazel to Lab after validation, before Rust's final resolution.
            hazel = "#hazel:chatrix.test"
            path = "directory/room/" + quote(hazel, safe="")
            api(path, {"room_id": workshop})
            delay_lookup(hazel, 2)
            delete_mapping(path, owner)
            api(path, {"room_id": lab})
            before = stored()
            release.set()
            status(wrong)
            app.check_focused_text(hazel)
            assert stored() == before and len(writes) == count
            print("PASS: Alice moved Hazel between checks. Bob kept the rejected address and sent no canonical write.", flush=True)

            delay_lookup(iris, 2)
            api("rooms/" + quote(workshop, safe="") + "/state/m.room.canonical_alias/",
                {"alias": iris, "alt_aliases": [iris]})
            before = stored()
            release.set()
            status(duplicate)
            app.check_focused_text(iris)
            assert stored() == before and len(writes) == count
        else:
            # Keep Bob's public-space controls visible while Alice closes Lab.
            sync.clear()
            rule = "rooms/" + quote(lab, safe="") + "/state/m.room.join_rules/"
            api(rule, {"join_rule": "invite"})
            closed = stored()
            rejected(alias[1:], "Only public spaces offer room addresses.")
            assert stored() == closed and len(writes) == count
            api(rule, {"join_rule": "public"})
            before = stored()
            sync.set()
            app.button_bounds("Add alternative")
        reject = alias
        rejected(alias[1:], failed)
        assert stored() == before and len(writes) == count

        # Bob still sees his old role. The write must check the actual one.
        sync.clear()
        permission(target, 50)
        app.xdo("key", "Return")
        status("Your role cannot change published addresses.")
        assert len(writes) == count and stored() == before
        sync.set()
        until("publishing permission lost", lambda: "Add alternative" not in buttons())
        permission(target, 0)
        app.button_bounds("Add alternative")
        reject = "/state/m.room.canonical_alias"
        app.press_button("Add alternative")
        status(save_error)
        app.check_focused_text(alias[1:])
        assert len(writes) == count + 1 and stored() == before
        app.xdo("key", "Return")
        status(alias + " · alternative")
        after = stored()
        content = after[target][0]["m.room.canonical_alias"][1]
        assert content == {"alias": main, "alt_aliases": [main, alias]}, content
        app.click("Alternative", 27)
        rejected(" " + alias + " ", duplicate)
        assert stored() == after and len(writes) == count + 2
        reject = alias
        delay_lookup(alias, 1)
        if target == lab:
            app.press_button("Back to Security & Privacy")
        app.press_button("Back to General")
        app.button_bounds("Save changes")
        release.set()
        until("discarded lookup failed", lambda: reject is None)
        profile_field(target)
        app.check_focused_text("UnsavedProfile")
        assert failed not in app.accessible_controls("--status")
        assert stored() == after and len(writes) == count + 2
        app.press_button("Cancel")
        chat()
        print(f"PASS: {main} kept its mapping and listing through wrong-room, failed lookup, stale permission, denied PUT and duplicate attempts. Alice read back the {len(alias)}-byte alternative.", flush=True)

    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("CrocusDraft", left=440)
    assert app.session()["session"]["device_id"] == session["session"]["device_id"]
    for target in (workshop, lab):
        open_editor(target)
        published = after[target][0]["m.room.canonical_alias"][1]
        status("Main address: " + published["alias"])
        for alias in published["alt_aliases"]:
            status(alias + " · alternative")
        chat()
    assert stored() == after
    print("PASS: Restart restored the device, Lab selection and CrocusDraft. Both editors reopened with the same main and alternatives. Alice verified event IDs, local mappings and listings.", flush=True)

    # A local creator without canonical permission can leave an alternative
    # pointing nowhere. Repair only its mapping, keeping the original event.
    api("rooms/" + quote(workshop, safe="") + "/state/m.room.canonical_alias/", {"alt_aliases": [iris]})
    permission(workshop, 50)
    original = stored()
    delete_mapping("directory/room/" + quote(iris, safe=""), session["session"])
    missing = stored()[workshop]
    assert iris not in missing[1] and missing[0] == original[workshop][0]
    permission(workshop, 0)
    open_editor(workshop)
    status("Main address: None")
    app.press_button("Show local addresses")
    app.press_button("Create local address")
    status("Enter a room address.")
    count = len(writes)
    replace("iris")
    app.xdo("key", "Return")
    app.button_bounds("Delete local address: " + iris)
    assert len(writes) == count + 1 and stored() == original
    chat()
    print("PASS: Recreating the missing mapping for an existing alternative kept the canonical event and left main unset.", flush=True)
