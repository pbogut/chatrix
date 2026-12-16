"""Verify public directory selection and joins through federated Synapse servers."""
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen


REMOTE = "gardens.test:9448"
UNAVAILABLE = "gardens.test:9449"


def configure():
    """Run inside the disposable Synapse volume before either server starts."""
    import yaml

    data = Path("/data")
    path = data / "homeserver.yaml"
    local = yaml.safe_load(path.read_text())
    # Both servers run in this container's loopback namespace. Each has its own
    # database and signing key. Neither federation listener is published.
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=chatrix.test", "-addext", "subjectAltName=DNS:chatrix.test,DNS:gardens.test",
                    "-keyout", "/data/federation.key", "-out", "/data/federation.pem"], check=True, capture_output=True)
    owner = data.stat()
    os.chown(data / "federation.key", owner.st_uid, owner.st_gid)
    local.update(tls_certificate_path="/data/federation.pem", tls_private_key_path="/data/federation.key",
                 federation_custom_ca_list=["/data/federation.pem"], ip_range_whitelist=["127.0.0.1"],
                 federation_domain_whitelist=[REMOTE, UNAVAILABLE])
    def listener(port, resources, tls):
        return {"port":port, "type":"http", "bind_addresses":["127.0.0.1"], "tls":tls, "resources":[{"names":resources}]}
    local["listeners"].append(listener(8448, ["federation", "keys"], True))
    path.write_text(yaml.safe_dump(local))
    remote = {**local, "server_name":REMOTE, "pid_file":"/data/remote.pid", "signing_key_path":"/data/remote.signing.key",
              "database":{"name":"sqlite3", "args":{"database":"/data/remote.db"}},
              "media_store_path":"/data/remote-media", "allow_public_rooms_over_federation":True,
              "rc_room_creation":{"per_second":20, "burst_count":40},
              "federation_domain_whitelist":["chatrix.test"],
              "listeners":[listener(8009, ["client"], False), listener(9448, ["federation", "keys"], True)]}
    (data / "remote.yaml").write_text(yaml.safe_dump(remote))


def seed():
    url = "http://127.0.0.1:8009/_matrix/client/v3/"
    def post(path, body, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(Request(url + path, json.dumps(body).encode(), headers)) as response:
            return json.load(response)
    token = post("login", {"type": "m.login.password", "user": "gardener", "password": "directory-fixture"})["access_token"]
    def create(name, **options):
        room = {"name": name, "preset": "public_chat", "visibility": "public", **options}
        return post("createRoom", room, token)["room_id"]
    exchange = create("Botanical exchange")
    create("Seed bank", initial_state=[{"type": "m.room.join_rules", "state_key": "", "content": {"join_rule": "knock"}}])
    for i in range(30):
        create(f"Plot {i:02}")
    return exchange


def element(page):
    from playwright.sync_api import expect

    page.evaluate("location.hash = '/home'")
    # Let Element finish its first-login settings writes before seeding the
    # account. The join follows the directory update in the sync stream.
    page.get_by_role("treeitem", name="Home").get_by_role("button", name="Home", exact=True).click()
    Path(os.environ["CHATRIX_DIRECTORY_READY"]).touch()
    expect(page.get_by_test_id("room-name").filter(has_text="Botanical exchange")).to_be_visible(timeout=120000)
    page.locator(".mx_HomePage").get_by_text("Explore Public Rooms").click()
    picker = page.locator(".mx_GenericDropdownMenu_button")
    expect(picker).not_to_contain_text(REMOTE)
    picker.click()
    remove = page.get_by_role("button", name=f"Remove server “{REMOTE}”", exact=True)
    expect(remove).to_be_visible()
    remove.click()
    expect(remove).to_have_count(0)
    print("PASS: Element opened its own default directory and removed the server added in Chatrix.", flush=True)


def run(app, server, until, open_element):
    from session_record_journey import account_data

    container = os.environ["CHATRIX_TEST_CONTAINER"]
    remote_room = subprocess.check_output(["docker", "exec", container, "python", "/tmp/directories.py", "seed"], text=True).strip()
    app.click("Close", left=800)
    app.type_message("DirectoryDraft", left=440)
    original = app.selected()
    session = app.session()["session"]
    event = "im.vector.web.settings"
    ready = app.config / "element-directory-ready"
    peer = open_element("--directory-servers", CHATRIX_DIRECTORY_READY=str(ready))
    until("Element ready for directory changes", ready.exists, timeout=60)
    account_data(server, session, event, {**account_data(server, session, event),
                 "room_directory_servers":["other.test","configured.test"],"other":{"keep":True}})
    app.open_directory()
    app.press_button("Network: Matrix")
    def controls(device):
        return json.loads(device.accessible_controls())
    until("personal servers in the picker", lambda: "Remove other.test" in controls(app))
    assert "Remove configured.test" not in controls(app) and "Remove chatrix.test" not in controls(app)
    field = app.see("Directory", left=70, right=438)
    def add(address):
        app.xdo("mousemove", "--window", app.window, int(field["left"]) + 4, int(field["top"]) + 5, "click", 1)
        app.xdo("key", "ctrl+a")
        app.xdo("type", address)
        app.press_button("Add directory server")
    add("blocked.test")
    app.see("denied", left=70, right=438)
    assert "blocked.test" not in account_data(server, session, event)["room_directory_servers"]
    add(UNAVAILABLE)
    app.see("unavailable", left=70, right=438)
    assert UNAVAILABLE not in account_data(server, session, event)["room_directory_servers"]
    add(REMOTE)
    expected = {f"Plot {i:02}" for i in range(30)} | {"Botanical exchange", "Seed bank"}
    def both_pages():
        app.press_button("More results")
        until("all rooms from both federated pages", lambda: expected.issubset(controls(app)))
    both_pages()
    app.press_button("Network: " + REMOTE)
    until("personal server can be removed", lambda: "Remove " + REMOTE in controls(app))
    app.press_button("Network: " + REMOTE)
    until("room from the federated directory", lambda: "Botanical exchange" in controls(app))
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("DirectoryDraft", left=440)
    app.xdo("key", "ctrl+k")
    app.press_button("Public rooms")
    app.button_bounds("Directory: " + REMOTE)
    app.press_button("Directory: " + REMOTE)
    app.button_bounds("configured.test")
    app.button_bounds("other.test")
    app.press_button("Matrix (chatrix.test)")
    app.press_button("Directory: chatrix.test")
    app.press_button(REMOTE)
    app.button_bounds("Directory: " + REMOTE)
    app.xdo("key", "Return")
    def result_count(count):
        return "Results: " + str(count) in json.loads(app.accessible_controls("--status"))
    def highlighted():
        for label in controls(app):
            if label.startswith(("Join: ", "Ask to join: ")):
                raw = app.accessible_controls("--bounds", label).strip()
                if raw:
                    x, y, w, h = json.loads(raw)
                    if app.color_area((29, 31, 36), f"{w}x{h}+{x}+{y}") > w*h//2:
                        return label
    until("first remote picker page", lambda: result_count(30))
    first = until("first remote result selected", highlighted)
    app.xdo("key", "Up")
    app.button_bounds("More results")
    subprocess.run(["docker", "pause", container], check=True)
    try:
        app.xdo("key", "Return")
        until("paused second page", lambda: "Searching…" in json.loads(app.accessible_controls("--status")))
        app.xdo("key", "Return", "Return")
        app.button_bounds("More results")
        assert "Working…" not in json.loads(app.accessible_controls("--status"))
    finally:
        subprocess.run(["docker", "unpause", container], check=True)
    until("second remote picker page", lambda: result_count(32))
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/directory-second-page.png")
    # At the first new result, Down reaches the last result, then wraps.
    # Up returns to the last row, which is not the first newly loaded one.
    first_added = until("first appended room selected", highlighted)
    assert first_added != first
    app.xdo("key", "Down")
    last = until("second appended room selected", lambda: label if (label := highlighted()) != first_added else None)
    app.xdo("key", "Down")
    until("wrapped to the first result", lambda: highlighted() == first)
    app.xdo("key", "Up")
    until("wrapped to the second appended room", lambda: highlighted() == last)
    assert app.selected() == original
    app.xdo("type", "Seed bank")
    until("cleared earlier page", lambda: not any(label.startswith("Join: Plot ") for label in controls(app)))
    app.xdo("key", "Return")
    app.button_bounds("Ask to join: Seed bank")
    app.xdo("key", "Return")
    app.button_bounds("Join requested: Seed bank")
    app.xdo("key", "Escape", "Escape")
    app.see("DirectoryDraft", left=440)
    print("PASS: Ctrl+K restored the remote directory, paged with Up and Enter, and requested to join Seed bank without switching rooms.", flush=True)
    app.open_directory()
    app.press_button("Search public rooms")
    both_pages()
    until("knock appears among pending requests", lambda: "Withdraw request" in controls(app))
    assert app.selected() == original
    app.press_button("Back to rooms")
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Botanical")
    app.press_button("Public rooms")
    app.button_bounds("Directory: " + REMOTE)
    app.xdo("key", "Return")
    app.press_button("Join: Botanical exchange")
    until("joined the remote room via the directory server", lambda: app.selected() == remote_room)
    until("picker dismissed on join", lambda: "Close room switcher" not in controls(app))
    app.button_bounds("Choose room emoji")
    app.xdo("type", "WelcomeFromChatrix")
    app.xdo("key", "Return")
    app.see("WelcomeFromChatrix", left=440)
    def received():
        request = Request(server + "/_matrix/client/v3/rooms/" + quote(remote_room, safe="") + "/messages?dir=b&limit=10",
                          headers={"Authorization":"Bearer " + session["access_token"]})
        with urlopen(request) as response:
            return any(e["content"].get("body") == "WelcomeFromChatrix" for e in json.load(response)["chunk"])
    until("typed directly into the joined room", received)
    print("PASS: Ctrl+K listed configured and personal servers. After joining, typing without clicking sent WelcomeFromChatrix in Botanical exchange.", flush=True)
    assert peer.wait(timeout=90) == 0
    until("removed on the server", lambda: REMOTE not in account_data(server, session, event)["room_directory_servers"])
    app.open_directory()
    app.press_button("Network: Matrix")
    until("fallback directory and remaining server", lambda: "Remove other.test" in controls(app))
    assert "Remove " + REMOTE not in controls(app)
    settings = account_data(server, session, event)
    assert settings["other"] == {"keep":True} and "other.test" in settings["room_directory_servers"]
    def joined():
        request = Request(server + "/_matrix/client/v3/joined_rooms",
                          headers={"Authorization":"Bearer " + session["access_token"]})
        with urlopen(request) as response:
            return json.load(response)["joined_rooms"]
    app.press_button("Leave room")
    assert remote_room in joined()
    app.press_button("Confirm leave room")
    until("left the remote room", lambda: remote_room not in joined())
    app.press_button("Forget")
    app.press_button("Confirm forget")
    until("left room disappeared from past rooms", lambda: "Forget" not in controls(app) and "Confirm forget" not in controls(app))
    app.press_button("Back to rooms")
    app.all_rooms()
    app.click("Encrypted", left=70, right=438)
    app.see("DirectoryDraft", left=440)
    assert app.selected() == original
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("DirectoryDraft", left=440)
    app.open_directory()
    until("directory restored", lambda: "Search public rooms" in controls(app))
    assert "Forget" not in controls(app) and original in joined() and remote_room not in joined()
    print("PASS: after joining Botanical exchange through the remote directory, Chatrix left and forgot it. Restart kept the original room and draft and did not restore the forgotten room.", flush=True)
    print("PASS: the remote directory was validated, selected again after restart and used to join its room. A second device removed the server and kept the other settings. The workshop draft survived.", flush=True)
    app.press_button("Back to rooms")
    app.enable_device_tools()
    key = "room_directory_servers"
    app.edit_setting(key, "Account", [REMOTE], json.dumps([REMOTE]), ("Account",),
                     invalid=[REMOTE, "blocked.test"], error_word="denied")
    session = app.session()["session"]
    assert account_data(server, session, event)[key] == [REMOTE]
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("DirectoryDraft", left=440)
    app.open_directory()
    app.press_button("Network: Matrix")
    app.press_button("Search " + REMOTE)
    # All rooms have one member after Alice leaves. Synapse breaks ties
    # by room ID, so Botanical exchange can land on either page.
    both_pages()
    app.press_button("Back to rooms")
    app.edit_setting(key, "Account", None, "[]", ("Account",), invalid=[REMOTE, REMOTE], error_word="distinct")
    after = account_data(server, app.session()["session"], event)
    assert key not in after and after["other"] == {"keep":True}
    app.open_directory()
    app.press_button("Network: Matrix")
    app.button_bounds("Search configured.test")
    assert "Search " + REMOTE not in controls(app)
    assert app.selected() == original
    app.see("DirectoryDraft", left=440)
    print("PASS: the explorer rejected a forbidden directory and duplicate names. A saved directory worked after restart. Reset returned to Matrix and kept the configured directory, nested settings and draft.", flush=True)


if __name__ == "__main__":
    import sys
    if sys.argv[1] == "configure":
        configure()
    else:
        print(seed())
