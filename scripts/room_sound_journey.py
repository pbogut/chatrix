"""Compare custom notification sounds in the same DM on disposable Synapse."""
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen

from devtools_journey import matrix
from session_record_journey import account_data


EVENT = "im.vector.web.settings"
KEEP = {"keep": "untouched"}


def reference(alice, bob, dm, sound):
    server = os.environ["CHATRIX_TEST_SERVER"]
    session = alice.session()["session"]
    account = {**account_data(server, session, EVENT), "notificationSound": dict(sound, name="Lute"), "other": "retained"}
    account_data(server, session, EVENT, account)
    account_data(server, session, EVENT, KEEP, room=dm)
    # mime_guess reports .ogv as video/ogg. The sole stream is Vorbis audio.
    sample = Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "Reed.ogv"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=960:duration=0.5",
                    "-c:a", "libvorbis", "-f", "ogg", "-y", str(sample)], check=True)
    # Share Bob's private X display and test portal. Element creates its own profile.
    subprocess.run([os.environ.get("PLAYWRIGHT_PYTHON", sys.executable), "scripts/capture-element.py", "--room-sound"],
                   env=dict(bob.env, CHATRIX_TEST_ROOM=dm), check=True, timeout=180)
    after = account_data(server, session, EVENT)
    assert account.items() <= after.items(), after
    assert account_data(server, session, EVENT, room=dm) == {**KEEP, "notificationSound": None}
    assert account_data(server, bob.session()["session"], EVENT, room=dm) == {**KEEP, "notificationSound": sound}
    return sample


def check_sound(server, session, sample, settings):
    uri = settings["notificationSound"]["url"]
    assert uri.startswith("mxc://chatrix.test/")
    assert settings == {**KEEP, "notificationSound": {
        "name": sample.name, "size": sample.stat().st_size, "type": "audio/ogg", "url": uri}}, settings
    download = server + "/_matrix/client/v1/media/download/" + uri.removeprefix("mxc://")
    with urlopen(Request(download, headers={"Authorization": "Bearer " + session["access_token"]})) as response:
        assert response.headers.get_content_type() == "audio/ogg", response.headers
        assert response.read() == sample.read_bytes()
    return uri


def open_notifications(page):
    page.get_by_role("button", name="Open room settings").click()
    page.locator(".mx_TabbedView_tabLabel").filter(has_text="Notifications").click()
    page.locator(".mx_NotificationSound_browse").scroll_into_view_if_needed()
    return page.locator(".mx_SettingsTab_subsectionText code")


def element(page, server, session, output):
    from playwright.sync_api import expect

    version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
    assert version.lstrip("v") == "1.12.25", version
    dm = os.environ["CHATRIX_TEST_ROOM"]
    sample = output / "Reed.ogv"
    writes = []

    def observe(request):
        path = unquote(urlsplit(request.url).path)
        if request.method in ("PUT", "DELETE") and "/pushrules/" in path:
            writes.append(path)
        if request.method == "POST" and path.endswith("/upload"):
            writes.append(request.headers["content-type"])
        if request.method == "PUT" and path.endswith("/account_data/" + EVENT):
            writes.append((path, request.post_data_json))

    page.on("request", observe)
    current = open_notifications(page)
    account = account_data(server, session, EVENT)
    chosen = page.locator(".mx_SettingsFlag code")
    save = page.locator(".mx_NotificationSound_save")
    expect(current).to_have_text("Lute")
    expect(save).to_be_disabled()

    def choose():
        with page.expect_file_chooser() as picker:
            page.locator(".mx_NotificationSound_browse").click()
        picker.value.set_files({"name": sample.name, "mimeType": "video/ogg", "buffer": sample.read_bytes()})
        assert picker.value.element.evaluate("el => el.files[0].type") == "video/ogg"
        expect(chosen).to_have_text(sample.name)
        assert not writes

    choose()
    expect(current).to_have_text("Lute")
    assert account_data(server, session, EVENT, room=dm) == KEEP

    # Cancel the second chooser in GTK. Playwright's set_files([]) sends change.
    page.locator(".mx_NotificationSound_browse").click()
    chooser = subprocess.check_output(["xdotool", "search", "--sync", "--onlyvisible", "--name", "^Open( File)?$"],
                                      timeout=12, text=True).splitlines()[-1]
    subprocess.run(["xdotool", "windowactivate", "--sync", chooser], check=True, timeout=5)
    subprocess.run(["xdotool", "key", "Escape"], check=True)
    deadline = time.monotonic() + 8
    while subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "^Open( File)?$"],
                         stdout=subprocess.DEVNULL).returncode == 0:
        assert time.monotonic() < deadline, "Element file chooser remained open"
        time.sleep(0.1)
    expect(chosen).to_have_text(sample.name)
    assert not writes

    target = f"/user/{session['user_id']}/rooms/{dm}/account_data/{EVENT}"
    refused = None
    for step, suffix in (("upload", "/upload"), ("settings", target), ("retry", target)):
        if step != "retry":
            page.route(lambda url: unquote(urlsplit(url).path).endswith(suffix), lambda route: route.fulfill(
                status=403, json={"errcode": "M_FORBIDDEN", "error": "Sound refused"}), times=1)
        with page.expect_response(lambda r: r.request.method in ("PUT", "POST") and
                                  unquote(urlsplit(r.url).path).endswith(suffix)) as response:
            save.click()
        assert response.value.status == (200 if step == "retry" else 403)
        assert writes.pop(0) == "audio/ogg"
        saved = account_data(server, session, EVENT, room=dm)
        if step != "upload":
            path, body = writes.pop(0)
            assert path.endswith(target)
            uri = check_sound(server, session, sample, body)
        assert not writes
        assert account_data(server, session, EVENT) == account
        if step == "retry":
            assert saved == body
            assert refused and uri != refused
            page.wait_for_function("""([id, url]) =>
                window.mxSettingsStore.getValue('notificationSound', id)?.url === url""", arg=[dm, uri])
        else:
            assert saved == KEEP
        # 1.12.25 clears the draft on a rejected PUT, but keeps it after
        # the successful object's sync echo. Reopening reads the stored value.
        if step != "settings":
            expect(current).to_have_text("Lute")
            expect(chosen).to_have_text(sample.name)
            expect(save).to_be_enabled()
        else:
            expect(current).to_have_text(sample.name)
            expect(chosen).to_have_count(0)
            expect(save).to_be_disabled()
        page.screenshot(path=str(output / f"element-sound-{step}.png"))
        print("Element", step, current.all_text_contents(), chosen.all_text_contents(), save.is_enabled(), flush=True)
        if step == "settings":
            refused = uri
            page.get_by_role("button", name="Close dialog", exact=True).click()
            current = open_notifications(page)
            expect(current).to_have_text("Lute")
            choose()


def element_restart(page, output):
    import array
    import wave
    from playwright.sync_api import expect
    from notification_journeys import recorded_tone
    from unban_permissions_journey import post

    dm = os.environ["CHATRIX_TEST_ROOM"]
    server = os.environ["CHATRIX_TEST_SERVER"]
    sender = post(server, "login", {"type": "m.login.password", "user": "bob", "password": "chatrix-test-password"})
    page.evaluate("id => location.hash = '/room/' + id", dm)
    current = open_notifications(page)
    expect(current).to_have_text("Reed.ogv")
    # Tap a second output of each real Web Audio source. Leave Element's
    # destination connected, with Electron muted outside the renderer.
    page.evaluate("""() => {
        const start = AudioBufferSourceNode.prototype.start;
        AudioBufferSourceNode.prototype.start = function(...args) {
            const tap = this.context.createScriptProcessor(1024, 1, 1);
            const pcm = window.tone = {rate: this.context.sampleRate, samples: []};
            tap.onaudioprocess = e => pcm.samples.push(...e.inputBuffer.getChannelData(0));
            this.connect(tap);
            tap.connect(this.context.destination);
            return start.apply(this, args);
        };
    }""")

    def hear(name, hz):
        page.evaluate("window.tone = null")
        matrix(server, sender, "rooms/" + quote(dm, safe="") + "/send/m.room.message/" + name,
               {"msgtype": "m.text", "body": name, "m.mentions": {"user_ids": ["@alice:chatrix.test"]}})
        page.wait_for_function("() => window.tone && tone.samples.length > tone.rate * 0.3")
        data = page.evaluate("window.tone")
        path = output / f"element-{name}.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, data["rate"], 0, "NONE", "not compressed"))
            wav.writeframes(array.array("h", (int(x * 32767) for x in data["samples"])).tobytes())
        assert recorded_tone(path, hz)

    hear("RoomOgg", 960)
    reset = page.locator(".mx_NotificationSound_resetSound")
    for step in ("room", "inherited"):
        with page.expect_response(lambda r: r.request.method == "PUT" and
                                  r.url.endswith("/account_data/" + EVENT)) as response:
            reset.click()
        assert response.value.ok
        assert response.value.request.post_data_json == {**KEEP, "notificationSound": None}
        expect(current).to_have_text("default")
        expect(reset).to_be_disabled()
        page.wait_for_function("id => window.mxSettingsStore.getValue('notificationSound', id)?.name === 'Lute'", arg=dm)
        if step == "room":
            hear("InheritedWav", 520)
        page.get_by_role("button", name="Close dialog", exact=True).click()
        current = open_notifications(page)
        expect(current).to_have_text("Lute")
        expect(reset).to_be_enabled()
        page.screenshot(path=str(output / f"element-reset-{step}.png"))
    print("PASS: Element played 960 Hz on restart and 520 Hz after Reset. Reopening restored the inherited name.", flush=True)
