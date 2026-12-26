"""Time the first member suggestion on two devices of the same account."""
import json
import time


def run(alice, laptop, until):
    for app in (alice, laptop):
        app.click("DM", left=70, right=438)
        app.see("Welcome", left=440)

    def measure(app):
        app.type_message("Draft ")
        start = time.monotonic()
        app.xdo("type", "@bo")
        x, y, w, h = app.button_bounds("Mention bob @bob:chatrix.test")
        # Measure the suggestion itself. Loading its thumbnail can take longer.
        elapsed = time.monotonic() - start
        region = f"{w}x{h}+{x}+{y}"
        until("Bob's avatar in the suggestion menu", lambda: app.color_area((42, 191, 206), region) > 240)
        app.xdo("key", "Escape", "ctrl+a", "BackSpace")
        until("suggestions closed", lambda: app.color_area((42, 191, 206), region) < 240)
        return elapsed

    def explorer():
        alice.type_message("/devtools")
        alice.press_button("Send message")
        alice.press_button("Settings explorer")
        alice.press_button("autocompleteDelay")
        assert not any(name in json.loads(alice.accessible_controls()) for name in
                       ("Edit Account", "Edit Shared room", "Edit Your account in this room", "Edit Room on this device"))
    def value(number):
        until("autocomplete explorer value", lambda: {
            "Value: " + str(number), "Value in this room: " + str(number)
        }.issubset(set(json.loads(alice.accessible_controls("--status")))))
    def edit(text):
        alice.click("JSON", dy=34)
        alice.xdo("key", "ctrl+a")
        alice.xdo("type", "--", text)
        alice.press_button("Save setting value")

    baseline = measure(alice)
    explorer()
    value(200)
    path = alice.data / alice.session()["store"] / "appearance.json"
    previous = json.loads(path.read_text())
    alice.press_button("Edit Device")
    for invalid in ("true", "-1", "1.5", "4294967296", '"200"'):
        edit(invalid)
        alice.see("integer")
        assert json.loads(path.read_text()) == previous
    edit("2400")
    value(2400)
    stored = json.loads(path.read_text())
    assert stored["autocompleteDelay"] == 2400, stored
    alice.press_button("Close")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    (alice.config / "config.json").write_text(json.dumps({"setting_defaults":{"autocompleteDelay":900}}))
    alice.start()
    alice.see("Welcome", left=440)
    slow = measure(alice)
    other = measure(laptop)
    assert 2.3 <= slow and max(baseline, other) < 1 and slow - other > 1.6, (baseline, slow, other)
    explorer()
    value(2400)
    alice.press_button("Edit Device")
    edit("null")
    value(900)
    assert "autocompleteDelay" not in json.loads(path.read_text())
    alice.press_button("Close")
    inherited = measure(alice)
    assert .8 <= inherited < slow - .5, (baseline, inherited, slow)
    print(f"PASS: first member suggestion in {baseline:.2f}s by default, {slow:.2f}s after saving 2400 ms and restarting, "
          f"{other:.2f}s on the other device, and {inherited:.2f}s after restoring the 900 ms deployment default.", flush=True)
    print("PASS: the explorer exposed only device editing for autocomplete delay, rejected invalid types and out-of-range values without changing saved preferences, and reset to the deployment value with null.", flush=True)
