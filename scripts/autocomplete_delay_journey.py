"""Time the first member suggestion on two devices of the same account."""
import json
import time


def run(alice, laptop, until):
    for app in (alice, laptop):
        app.click("DM", left=70, right=438)
        app.click("Close", left=800)
        app.see("Welcome", left=440)

    def measure(app):
        app.type_message("Draft ")
        start = time.monotonic()
        app.xdo("type", "@bo")
        until("Bob's avatar in the suggestion menu",
              lambda: app.color_area((42, 191, 206), "550x100+550+550") > 240)
        elapsed = time.monotonic() - start
        app.xdo("key", "Escape", "ctrl+a", "BackSpace")
        until("suggestions closed", lambda: app.color_area((42, 191, 206), "550x100+550+550") < 240)
        return elapsed

    def settings():
        alice.xdo("key", "ctrl+comma")
        alice.press_button("Preferences")

    baseline = measure(alice)
    settings()
    x, y, width, _ = until("delay editor", lambda: json.loads(alice.accessible_controls("--bounds", "Save autocomplete delay").strip() or "null"))
    alice.xdo("mousemove", "--window", alice.window, x + width // 2, y - 20, "click", 1, "key", "ctrl+a", "type", "2400")
    alice.see("2400")
    alice.press_button("Save autocomplete delay")
    until("saved device delay", lambda: "Use default autocomplete delay" in json.loads(alice.accessible_controls()))
    stored = json.loads((alice.data / alice.session()["store"] / "appearance.json").read_text())
    assert stored["autocompleteDelay"] == 2400, stored
    alice.press_button("Back to chat")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    (alice.config / "config.json").write_text(json.dumps({"setting_defaults":{"autocompleteDelay":900}}))
    alice.start()
    alice.see("Welcome", left=440)
    slow = measure(alice)
    other = measure(laptop)
    assert 2.3 <= slow and max(baseline, other) < 1 and slow - other > 1.6, (baseline, slow, other)
    settings()
    alice.press_button("Use default autocomplete delay")
    until("reset device delay", lambda: "Use default autocomplete delay" not in json.loads(alice.accessible_controls()))
    alice.press_button("Back to chat")
    inherited = measure(alice)
    assert .8 <= inherited < slow - .5, (baseline, inherited, slow)
    print(f"PASS: first member suggestion in {baseline:.2f}s by default, {slow:.2f}s after saving 2400 ms and restarting, "
          f"{other:.2f}s on the other device, and {inherited:.2f}s after restoring the 900 ms deployment default.", flush=True)
