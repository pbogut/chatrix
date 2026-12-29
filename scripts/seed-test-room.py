"""Create a space and encrypted room for two disposable local Synapse accounts."""
import json
import struct
import sys
import zlib
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

server, alice, bob, password = sys.argv[1:5]
assert urlparse(server).hostname in ("127.0.0.1", "localhost")


def api(method, path, data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    req = Request(server + "/_matrix/client/v3/" + path, body, headers, method=method)
    with urlopen(req, timeout=30) as response:
        return json.load(response)


def login(name):
    return api("POST", "login", {"type": "m.login.password", "identifier": {
        "type": "m.id.user", "user": name}, "password": password})


a, b = login(alice), login(bob)
tokens = a["access_token"], b["access_token"]
if sys.argv[5:] == ["--registration-token"]:
    admin = login("fixture_admin")["access_token"]
    with urlopen(Request(server + "/_synapse/admin/v1/registration_tokens/new",
                         json.dumps({"token":"orchard", "uses_allowed":1}).encode(),
                         headers={"Authorization":"Bearer " + admin, "Content-Type":"application/json"})) as response:
        assert json.load(response)["token"] == "orchard"
    api("POST", "logout", {}, admin)
if sys.argv[5:] in (["--notification-email"], ["--discovery"]):
    admin = login("fixture_admin")["access_token"]
    addresses = [{"medium":"email","address":f"{name}@chatrix.test"} for name in ["first", "second"]]
    account = b
    if sys.argv[5:] == ["--discovery"]:
        addresses.append({"medium":"msisdn", "address":"447700900101"})
        account = a
    with urlopen(Request(server + "/_synapse/admin/v2/users/" + quote(account["user_id"], safe=""),
                         json.dumps({"threepids":addresses}).encode(), method="PUT",
                         headers={"Authorization":"Bearer " + admin,"Content-Type":"application/json"})) as response:
        assert response.status == 200
    api("POST", "logout", {}, admin)


def upload_swatch(token, rgb):
    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body +
                struct.pack(">I", zlib.crc32(kind + body)))
    size = 64
    pixels = (b"\0" + bytes(rgb) * size) * size
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))
    req = Request(server + "/_matrix/media/v3/upload?filename=swatch.png", png, {
        "Content-Type": "image/png", "Authorization": "Bearer " + token}, method="POST")
    with urlopen(req, timeout=30) as response:
        return json.load(response)["content_uri"]


room_image = upload_swatch(tokens[0], (237, 74, 163))
bob_image = upload_swatch(tokens[1], (42, 191, 206))
api("PUT", "profile/" + quote(b["user_id"], safe="") + "/avatar_url", {"avatar_url": bob_image}, tokens[1])
version = {}
if sys.argv[5:] == ["--upgrade"]:
    versions = api("GET", "capabilities", token=tokens[0])["capabilities"]["m.room_versions"]["available"]
    version["room_version"] = next(v for v in versions if versions[v] == "unstable" and v.startswith("org.matrix.msc3757."))
if sys.argv[5:] in (["--role-order"], ["--admin-warning"], ["--privileged-picker"]):
    version = {"room_version": "12", "creation_content": {"additional_creators": ["@fern:chatrix.test"]}}
if sys.argv[5:] == ["--unban-permissions"]:
    version = {"room_version": "12"}
room = api("POST", "createRoom", {**version, "name": "Encrypted workshop", "invite": [b["user_id"]],
           "initial_state": [{"type": "m.room.encryption", "state_key": "",
                              "content": {"algorithm": "m.megolm.v1.aes-sha2"}},
                             {"type": "m.room.avatar", "state_key": "", "content": {"url": room_image}}]}, tokens[0])["room_id"]
api("POST", "join/" + quote(room, safe=""), {}, tokens[1])
if sys.argv[5:] == ["--search-index"]:
    # The workshop is selected during homeserver search. Its profile must
    # not supply the target's name for an invitation in Outside space.
    member = "rooms/" + quote(room, safe="") + "/state/m.room.member/" + quote(b["user_id"], safe="")
    original = api("GET", member, token=tokens[1])
    api("PUT", member, {**original, "displayname":"Juniper"}, tokens[1])
if sys.argv[5:] in (["--role-order"], ["--unban-permissions"]):
    version = {"room_version": "11"}
space = api("POST", "createRoom", {**version, "name": "Lab", "creation_content": {
    **version.get("creation_content", {}), "type": "m.space"}}, tokens[0])["room_id"]
if sys.argv[5:] == ["--admin-warning"]:
    from admin_warning_journey import seed
    seed(room, space, api, login, a, b)
if sys.argv[5:] == ["--privileged-picker"]:
    from privileged_picker_journey import seed
    seed(room, space, api, login, a, b)
if sys.argv[5:] == ["--role-order"]:
    from role_order_journey import seed
    seed(room, space, api, login, a, b)
if sys.argv[5:] in (["--roles"], ["--recent-searches"]):
    charlie = login("charlie")
    api("POST", "rooms/" + quote(room, safe="") + "/invite", {"user_id":charlie["user_id"]}, tokens[0])
    api("POST", "join/" + quote(room, safe=""), {}, charlie["access_token"])
    api("POST", "logout", {}, charlie["access_token"])
if sys.argv[5:] in (["--roles"], ["--general-avatars"], ["--profile-retry"], ["--profile-levels"], ["--directory-visibility"], ["--alias-validation"], ["--unban-permissions"]):
    api("POST", "rooms/" + quote(space, safe="") + "/invite", {"user_id": b["user_id"]}, tokens[0])
    api("POST", "join/" + quote(space, safe=""), {}, tokens[1])
if sys.argv[5:] == ["--unban-permissions"]:
    from unban_permissions_journey import seed
    seed(room, space, api, tokens[0])
if sys.argv[5:] == ["--alias-validation"]:
    for target in (room, space):
        state = "rooms/" + quote(target, safe="") + "/state/"
        api("PUT", state + "m.room.join_rules/", {"join_rule": "public"}, tokens[0])
        powers = api("GET", state + "m.room.power_levels", token=tokens[0])
        powers["events"].update({"m.room.topic": 0, "m.room.canonical_alias": 0})
        api("PUT", state + "m.room.power_levels/", powers, tokens[0])
    cedar = "#cedar:chatrix.test"
    api("PUT", "directory/room/" + quote(cedar, safe=""), {"room_id": space}, tokens[0])
    api("PUT", "rooms/" + quote(space, safe="") + "/state/m.room.canonical_alias/",
        {"alias": cedar, "alt_aliases": [cedar]}, tokens[0])
    api("PUT", "directory/list/room/" + quote(space, safe=""), {"visibility": "public"}, tokens[0])
if sys.argv[5:] in (["--general-avatars"], ["--profile-retry"], ["--profile-levels"]):
    api("PUT", "rooms/" + quote(space, safe="") + "/state/m.room.avatar/",
        {"url": upload_swatch(tokens[0], (157, 70, 113))}, tokens[0])
    for target, color in [(room, (42, 91, 166)), (space, (151, 174, 66))]:
        state = "rooms/" + quote(target, safe="") + "/state/"
        member = state + "m.room.member/" + quote(b["user_id"], safe="")
        api("PUT", member, {**api("GET", member, token=tokens[1]),
                            "avatar_url": upload_swatch(tokens[1], color)}, tokens[1])
        powers = api("GET", state + "m.room.power_levels", token=tokens[0])
        powers["events"].update({"m.room.topic": 0, "m.room.avatar": 0})
        if sys.argv[5:] == ["--profile-retry"]:
            powers["events"]["m.room.name"] = 0
        api("PUT", state + "m.room.power_levels/", powers, tokens[0])
if sys.argv[5:] == ["--space-people"]:
    bay = api("POST", "createRoom", {"name":"Bay", "creation_content":{"type":"m.space"},
              "invite":[a["user_id"]]}, tokens[1])["room_id"]
    powers_path = "rooms/" + quote(bay, safe="") + "/state/m.room.power_levels"
    powers = api("GET", powers_path, token=tokens[1])
    powers["invite"] = 50
    api("PUT", powers_path, powers, tokens[1])
    api("POST", "join/" + quote(bay, safe=""), {}, tokens[0])
    cove = api("POST", "createRoom", {"name":"Cove", "preset":"public_chat",
               "creation_content":{"type":"m.space"}}, tokens[1])["room_id"]
    powers_path = "rooms/" + quote(cove, safe="") + "/state/m.room.power_levels"
    powers = api("GET", powers_path, token=tokens[1])
    powers["invite"] = 50
    api("PUT", powers_path, powers, tokens[1])
    api("POST", "join/" + quote(cove, safe=""), {}, tokens[0])
    api("PUT", "rooms/" + quote(space, safe="") + "/state/m.space.child/" + quote(bay, safe=""),
        {"via":["chatrix.test"]}, tokens[0])
    api("PUT", "user/" + quote(a["user_id"], safe="") + "/rooms/" + quote(space, safe="")
        + "/account_data/im.vector.web.settings", {"other":{"keep":True}}, tokens[0])
api("PUT", "rooms/" + quote(space, safe="") + "/state/m.space.child/" + quote(room, safe=""),
    {"via": [a["user_id"].split(":", 1)[1]]}, tokens[0])
outside = api("POST", "createRoom", {"name": "Outside space"}, tokens[0])["room_id"]
if sys.argv[5:] == ["--leave-review"]:
    from leave_journey import seed
    seed(api, tokens, space)
if sys.argv[5:] == ["--space-people"]:
    api("PUT", "rooms/" + quote(bay, safe="") + "/state/m.space.child/" + quote(outside, safe=""),
        {"via":["chatrix.test"]}, tokens[1])
if sys.argv[5:] == ["--element-directory"]:
    api("POST", "createRoom", {"name":"Botanical commons", "creation_content":{"type":"m.space"},
        "visibility":"public", "preset":"public_chat"}, tokens[1])
    preview = api("POST", "createRoom", {"name":"Botanical gallery", "visibility":"public", "preset":"public_chat",
        "initial_state":[{"type":"m.room.history_visibility","state_key":"","content":{"history_visibility":"world_readable"}}]},
        tokens[1])["room_id"]
    api("PUT", "rooms/" + quote(preview, safe="") + "/send/m.room.message/preview",
        {"msgtype":"m.text", "body":"GalleryDahlia"}, tokens[1])
    for name, topic in [("Garden Fern", "Botany"), ("Garden NSfW", "Test room"), ("Garden Moss", "Test: nsFW")]:
        api("POST", "createRoom", {"name":name, "topic":topic, "visibility":"public", "preset":"public_chat"}, tokens[1])
    bridged = api("POST", "createRoom", {"name":"Garden Apple", "preset":"public_chat"}, tokens[1])["room_id"]
    api("PUT", "directory/list/appservice/orchard-rooms/" + quote(bridged, safe=""),
        {"visibility":"public"}, "directory-fixture-token")
if sys.argv[5:] == ["--keyboard"]:
    api("POST", "createRoom", {"name":"Meadow"}, tokens[0])
if sys.argv[5:] in (["--room-order"], ["--sections"]):
    names = ["Larch", "Willow", "Maple"]
    if sys.argv[5:] == ["--room-order"]:
        # Compare exceptional sort scores in one flat list rather than sorting inside sections.
        names.extend(["Pine", "Yew", "Oak"])
        api("PUT", "user/" + quote(a["user_id"], safe="") + "/account_data/im.vector.web.settings",
            {"RoomList.showSections":False}, tokens[0])
    for name in names:
        tree = api("POST", "createRoom", {"name":name}, tokens[0])["room_id"]
        api("PUT", "rooms/" + quote(tree, safe="") + "/send/m.room.message/activity",
            {"msgtype":"m.text", "body":"Latest in " + name}, tokens[0])
        if name in ("Pine", "Yew"):
            api("PUT", "user/" + quote(a["user_id"], safe="") + "/rooms/" + quote(tree, safe="") + "/tags/m.lowpriority",
                {}, tokens[0])
        if name in ("Yew", "Oak"):
            api("PUT", "pushrules/global/override/" + quote(tree, safe=""),
                {"actions":[], "conditions":[{"kind":"event_match", "key":"room_id", "pattern":tree}]}, tokens[0])
        if sys.argv[5:] == ["--sections"] and name != "Maple":
            tag = "m.favourite" if name == "Willow" else "m.lowpriority"
            api("PUT", "user/" + quote(a["user_id"], safe="") + "/rooms/" + quote(tree, safe="") + "/tags/" + tag,
                {}, tokens[0])
            if name == "Larch":
                api("PUT", "user/" + quote(a["user_id"], safe="") + "/rooms/" + quote(tree, safe="")
                    + "/tags/u.botany", {"order":0.41}, tokens[0])
        if name == "Willow":
            api("PUT", "user/" + quote(a["user_id"], safe="") + "/rooms/" + quote(tree, safe="")
                + "/account_data/m.marked_unread", {"unread":True}, tokens[0])
api("PUT", "rooms/" + quote(outside, safe="") + "/send/m.room.message/swatch",
    {"msgtype": "m.image", "body": "Workshop swatch", "url": room_image}, tokens[0])
if sys.argv[5:] == ["--pin-media"]:
    from pin_media_journey import seed
    seed(server, tokens[0], outside, api)
if sys.argv[5:] == ["--edit-pages"]:
    bridge = "directory-fixture-token"
    path = "rooms/" + quote(outside, safe="") + "/"
    api("POST", path + "invite", {"user_id": "@gardenbridge:chatrix.test"}, tokens[0])
    api("POST", path + "join", {}, bridge)
    parent = api("PUT", path + "send/m.room.message/wood", {"msgtype":"m.text", "body":"Redwood"}, bridge)
for i in range(65):
    body = "Beginning" if i == 0 else "Newest" if i == 64 else f"Archive entry {i}"
    if sys.argv[5:] == ["--search"] and i == 6:
        body = "Redwood"
    if sys.argv[5:] == ["--layout"] and 0 < i < 64:
        body = f"Archive{i:02}"
    sent = api("PUT", "rooms/" + quote(outside, safe="") + f"/send/m.room.message/seed-{i}",
        {"msgtype": "m.text", "body": body}, tokens[0])
    if sys.argv[5:] == ["--edit-pages"] and i == 20:
        maple = api("PUT", path + "send/m.room.message/maple", {"msgtype":"m.text", "body":"Maple"}, bridge)
        # A removed edit in Maple's historical page, before Alice's first sync.
        fir = api("PUT", path + "send/m.room.message/fir?ts=1700000000099", {
            "msgtype":"m.text", "body":"* Fir",
            "m.new_content":{"msgtype":"m.text", "body":"Fir"},
            "m.relates_to":{"rel_type":"m.replace", "event_id":maple["event_id"]},
        }, bridge)
        api("PUT", path + "redact/" + quote(fir["event_id"], safe="") + "/fir", {}, bridge)
    if sys.argv[5:] == ["--edit-pages"] and i == 38:
        for rank, word in enumerate(("Aspen", "Walnut", "Poplar", "Hazel", "Juniper")):
            api("PUT", path + f"send/m.room.message/{word}?ts={1700000000100 + rank}", {
                "msgtype":"m.text", "body":"* " + word,
                "m.new_content":{"msgtype":"m.text", "body":word},
                "m.relates_to":{"rel_type":"m.replace", "event_id":maple["event_id"]},
            }, bridge)
    if sys.argv[5:] == ["--edit-pages"] and i in (5, 35):
        # Backwards from Newest, the first 40-event page has Alder. The
        # second has the two tied edits and the original. Cypress is newest.
        versions = [("Birch", 2), ("Cedar", 2)] if i == 5 else [("Alder", 1), ("Cypress", 3)]
        for word, rank in versions:
            api("PUT", path + f"send/m.room.message/{word}?ts={1700000000000 + rank}", {
                "msgtype":"m.text", "body":"* " + word,
                "m.new_content":{"msgtype":"m.text", "body":word},
                "m.relates_to":{"rel_type":"m.replace", "event_id":parent["event_id"]},
            }, bridge)
        if i == 35:
            # A higher timestamp from a different sender cannot edit Redwood.
            api("PUT", path + "send/m.room.message/other", {
                "msgtype":"m.text", "body":"* Pine",
                "m.new_content":{"msgtype":"m.text", "body":"Pine"},
                "m.relates_to":{"rel_type":"m.replace", "event_id":parent["event_id"]},
            }, tokens[0])
    if sys.argv[5:] == ["--search"]:
        if i == 6:
            redwood = sent["event_id"]
        if i == 30:
            # The first forward page crosses this edit but not the laptop's later ones.
            api("PUT", "rooms/" + quote(outside, safe="") + "/send/m.room.message/seed-elm", {
                "msgtype": "m.text", "body": "* Elmwood",
                "m.new_content": {"msgtype": "m.text", "body": "Elmwood"},
                "m.relates_to": {"rel_type": "m.replace", "event_id": redwood},
            }, tokens[0])
    if i == 0 and sys.argv[5:] in (["--search"], ["--layout"]):
        api("PUT", "rooms/" + quote(outside, safe="") + "/state/m.room.pinned_events",
            {"pinned":[sent["event_id"]]}, tokens[0])
dm = api("POST", "createRoom", {"is_direct": True, "name": "Workshop DM", "invite": [b["user_id"]]}, tokens[0])["room_id"]
if sys.argv[5:] == ["--recent-searches"]:
    api("PUT", "user/" + quote(a["user_id"], safe="") + "/account_data/im.vector.riot.breadcrumb_rooms",
        {"rooms":[dm, room]}, tokens[0])
api("POST", "join/" + quote(dm, safe=""), {}, tokens[1])
if sys.argv[5:] in (["--element-emoji"], ["--recent-emoji"]):
    prefix = "rooms/" + quote(dm, safe="") + "/send/m.room.message/"
    def emoji_event(tx, body, **content):
        return api("PUT", prefix + tx, {"msgtype":"m.text", "body":body, **content}, tokens[1])["event_id"]
    root = emoji_event("garden", "Garden 🌻")
    emoji_event("text-selector", "🌻\ufe0e")
    emoji_event("extra-selector", "↔️\ufe0f")
    emoji = "🌻\ufe0f 👩🏽‍🚀 ↔️ 🇦🇦"
    emoji_event("room-emoji", emoji)
    emoji_event("thread-emoji", emoji, **{"m.relates_to":{"rel_type":"m.thread", "event_id":root,
        "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})
if sys.argv[5:] == ["--element-previews"]:
    for sender, color, body in [(0, (181, 83, 46), "Sienna"), (1, (120, 63, 171), "Violet")]:
        api("PUT", "rooms/" + quote(dm, safe="") + "/send/m.room.message/" + body, {
            "msgtype":"m.image", "body":body, "url":upload_swatch(tokens[sender], color),
            "info":{"w":64,"h":64,"mimetype":"image/png"},
        }, tokens[sender])
if sys.argv[5:] == ["--read-markers"]:
    prefix = "rooms/" + quote(dm, safe="") + "/"
    prior = api("PUT", prefix + "send/m.room.message/previous",
                {"msgtype":"m.text", "body":"Rosemary"}, tokens[1])["event_id"]
    api("POST", prefix + "receipt/m.read.private/" + quote(prior, safe=""), {}, tokens[0])
if sys.argv[5:] == ["--search"]:
    for target, body in [(dm, "Amber Sequoia"), (outside, "Amber Sycamore")]:
        api("PUT", "rooms/" + quote(target, safe="") + "/send/m.room.message/amber",
            {"msgtype":"m.text", "body":body}, tokens[1] if target == dm else tokens[0])
if sys.argv[5:] == ["--polls"]:
    prefix = "rooms/" + quote(dm, safe="") + "/send/"
    kind, text = "org.matrix.msc3381.poll.", "org.matrix.msc1767.text"
    solstice = api("PUT", prefix + kind + "start/oldpoll", {text:"Solstice", kind+"start":{
        "question":{text:"Solstice"}, "kind":kind+"disclosed", "max_selections":1,
        "answers":[{"id":"a",text:"Morning"}, {"id":"b",text:"Evening"}]}}, tokens[0])["event_id"]
    api("PUT", prefix + kind + "response/oldvote", {"m.relates_to":{"rel_type":"m.reference","event_id":solstice},
        kind+"response":{"answers":["a"]}}, tokens[0])
    api("PUT", "rooms/" + quote(dm, safe="") + "/state/m.room.pinned_events", {"pinned":[solstice]}, tokens[0])
    for i in range(72):
        if i == 71:
            # Only the reaction fits in the initial sync. It must not make
            # the pin loader treat the poll's cached relations as complete.
            api("PUT", prefix + "m.reaction/recent", {"m.relates_to":{
                "rel_type":"m.annotation", "event_id":solstice, "key":"🌞"}}, tokens[0])
        api("PUT", prefix + f"m.room.message/history-{i}", {"msgtype":"m.text","body":f"Almanac entry {i}"}, tokens[0])
for own, peer, token in [(a, b, tokens[0]), (b, a, tokens[1])]:
    api("PUT", "user/" + quote(own["user_id"], safe="") + "/account_data/m.direct", {peer["user_id"]: [dm]}, token)
if sys.argv[5:] in (["--message-notifications"], ["--grouped-notifications"]):
    third = login("charlie")
    for name, state in [("Meadow", []), ("Harbor", [{"type":"m.room.encryption", "state_key":"",
                                                     "content":{"algorithm":"m.megolm.v1.aes-sha2"}}])]:
        group = api("POST", "createRoom", {"name":name, "invite":[b["user_id"],third["user_id"]], "initial_state":state}, tokens[0])["room_id"]
        for member in [b, third]:
            api("POST", "join/" + quote(group, safe=""), {}, member["access_token"])
    api("POST", "logout", {}, third["access_token"])
api("PUT", "rooms/" + quote(dm, safe="") + "/send/m.room.message/mention",
    {"msgtype": "m.text", "body": "Welcome " + a["user_id"], "m.mentions": {"user_ids": [a["user_id"]]}}, tokens[1])
if sys.argv[5:] == ["--room-rows"]:
    from room_rows_journey import seed
    seed(api, tokens, b["user_id"], outside, dm)
if sys.argv[5:] == ["--search-index"]:
    member = "rooms/" + quote(dm, safe="") + "/state/m.room.member/" + quote(b["user_id"], safe="")
    original = api("GET", member, token=tokens[1])
    api("PUT", member, {**original, "displayname":"Sorrel"}, tokens[1])
if sys.argv[5:] == ["--previews"]:
    def message(target, key, body, **fields):
        prefix = "rooms/" + quote(target, safe="") + "/send/m.room.message/"
        return api("PUT", prefix + key, {"msgtype":"m.text", "body":body, **fields},
                   tokens[1] if target == dm else tokens[0])["event_id"]
    original = message(outside, "sprout", "Sprout")
    message(outside, "seedling", "> <@alice:chatrix.test> Sprout\n\nSeedling",
            **{"m.relates_to":{"m.in_reply_to":{"event_id":original}}})
    message(dm, "literal", "A+b <br> & a+B")
    original = message(dm, "willow", "Willow")
    reply = message(dm, "birch", "> <@bob:chatrix.test> Willow\n\nBirch",
                    **{"m.relates_to":{"m.in_reply_to":{"event_id":original}}})
    message(dm, "edit", "* Dogwood Secret", **{
        "m.relates_to":{"rel_type":"m.replace", "event_id":reply},
        "m.new_content":{"msgtype":"m.text", "body":"Dogwood Secret", "format":"org.matrix.custom.html",
                         "formatted_body":"<mx-reply><blockquote>Willow</blockquote></mx-reply>"
                                          "<b>Dogwood</b> <span data-mx-spoiler>Secret</span>"}})
if sys.argv[5:] == ["--membership-events"]:
    prefix = "rooms/" + quote(dm, safe="") + "/"
    api("POST", prefix + "kick", {"user_id":b["user_id"]}, tokens[0])
    for leave in [True, False]:
        api("POST", prefix + "invite", {"user_id":b["user_id"]}, tokens[0])
        api("POST", prefix + "join", {}, tokens[1])
        if leave:
            api("POST", prefix + "leave", {}, tokens[1])
    member = prefix + "state/m.room.member/" + quote(b["user_id"], safe="")
    original = api("GET", member, token=tokens[1])
    api("PUT", member, {**original, "displayname":"Coriander"}, tokens[1])
    api("PUT", member, {**original, "displayname":"Coriander", "avatar_url":room_image}, tokens[1])
    api("PUT", prefix + "send/m.room.message/herb", {"msgtype":"m.text", "body":"Parsley"}, tokens[1])
if sys.argv[5:] == ["--historical-profiles"]:
    prefix = "rooms/" + quote(dm, safe="") + "/"
    member = prefix + "state/m.room.member/" + quote(b["user_id"], safe="")
    original = api("GET", member, token=tokens[1])
    api("PUT", member, {**original, "displayname":"Juniper", "avatar_url":bob_image}, tokens[1])
    for i in range(71):
        body = "Saffron" if i == 35 else f"Leaf {i}"
        api("PUT", prefix + "send/m.room.message/leaf" + str(i),
            {"msgtype":"m.text", "body":body}, tokens[int(i == 35)])
    api("PUT", member, {**original, "displayname":"Fern", "avatar_url":bob_image}, tokens[1])
    root = api("PUT", prefix + "send/m.room.message/alder", {"msgtype":"m.text", "body":"Alder"}, tokens[0])["event_id"]
    api("PUT", prefix + "send/m.room.message/marigold", {"msgtype":"m.text", "body":"Marigold"}, tokens[1])
    api("PUT", prefix + "send/m.room.message/thyme", {"msgtype":"m.text", "body":"Thyme",
        "m.relates_to":{"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}}, tokens[1])
if sys.argv[5:] == ["--element-media"]:
    api("PUT", "rooms/" + quote(dm, safe="") + "/send/m.sticker/flower",
        {"body": "Hibiscus", "url": upload_swatch(tokens[1], (204, 66, 113)),
         "info": {"mimetype": "image/png", "w": 64, "h": 64}}, tokens[1])
    api("PUT", "user/" + quote(a["user_id"], safe="") + "/rooms/" + quote(dm, safe="")
        + "/account_data/io.element.msc4278.media_preview_config", {"media_previews": "off"}, tokens[0])
if sys.argv[5:] == ["--long-list"]:
    for i in range(24):
        details = {"name": f"Grove {i:02}"}
        if i == 14:
            details.update(is_direct=True, invite=[b["user_id"]])
        grove = api("POST", "createRoom", details, tokens[0])["room_id"]
        if i == 12:
            api("PUT", "user/" + quote(a["user_id"], safe="") + "/rooms/" + quote(grove, safe="")
                + "/account_data/m.marked_unread", {"unread":True}, tokens[0])
        if i == 14:
            api("POST", "join/" + quote(grove, safe=""), {}, tokens[1])
            api("PUT", "user/" + quote(a["user_id"], safe="") + "/account_data/m.direct",
                {b["user_id"]: [dm, grove]}, tokens[0])
            api("PUT", "rooms/" + quote(grove, safe="") + "/send/m.room.message/leaf",
                {"msgtype":"m.text", "body":"Leaf", "m.mentions":{"user_ids":[a["user_id"]]}}, tokens[1])
else:
    api("POST", "createRoom", {"name": "Workshop invitation", "invite": [a["user_id"]]}, tokens[1])
if sys.argv[5:] == ["--element-sidebar"]:
    api("POST", "createRoom", {"name": "Studio", "creation_content": {"type": "org.matrix.msc3417.call"}}, tokens[0])
    api("PUT", "user/" + quote(a["user_id"], safe="") + "/account_data/im.vector.web.settings",
        {"Spaces.enabledMetaSpaces": {"home-space": False, "custom-space": True}, "unrelated": "keep"}, tokens[0])
if sys.argv[5:] == ["--avatars"]:
    admin = login("fixture_admin")["access_token"]
    # A finite creator level lets us test the kick threshold on an open invitation.
    studio = api("POST", "createRoom", {"name":"Portrait studio", "preset":"public_chat", "room_version":"11"}, tokens[0])["room_id"]
    gallery = api("POST", "createRoom", {"name": "Portrait gallery", "preset": "public_chat"}, admin)["room_id"]
    api("POST", "join/" + quote(gallery, safe=""), {}, tokens[0])
    def admin_api(method, path, data):
        req = Request(server + "/_synapse/admin/" + path, json.dumps(data).encode(),
                      {"Authorization": "Bearer " + admin, "Content-Type": "application/json"}, method=method)
        with urlopen(req, timeout=30) as response:
            return json.load(response)
    last_avatar = upload_swatch(admin, (183, 121, 67))
    for name in [f"portrait{i:02}" for i in range(44)] + ["yarrow", "zinnia"]:
        uid = f"@{name}:chatrix.test"
        avatar_url = {"zinnia": last_avatar, "yarrow": "mxc://chatrix.test/missing-image"}.get(name, bob_image)
        admin_api("PUT", "v2/users/" + quote(uid, safe=""), {"displayname": name, "avatar_url": avatar_url})
        admin_api("POST", "v1/join/" + quote(gallery, safe=""), {"user_id": uid})
        if name.startswith("portrait") and name < "portrait18":
            admin_api("POST", "v1/join/" + quote(studio, safe=""), {"user_id": uid})
    api("POST", "logout", {}, admin)
for token in tokens:
    api("POST", "logout", {}, token)
print(room)
