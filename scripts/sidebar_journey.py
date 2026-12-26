"""Compare the Sidebar account controls in the two desktop clients."""
import json
import subprocess


TITLE = "Spaces to show"
INTRO = "Spaces are ways to group rooms and people. Alongside the spaces you're in, you can use some pre-built ones too."
ALL = "Show all rooms"
OUTSIDE = "Rooms outside of a space"
VIDEO = "Video rooms and conferences"
DEVICE = "Show all rooms in Home on this device"
HELP = {
    "Home": "Home is useful for getting an overview of everything.",
    ALL: "Show all your rooms in Home, even if they're in a space.",
    OUTSIDE: "Group all your rooms that aren't part of a space in one place.",
}


def element_sidebar(page, dialog, output, width):
    from playwright.sync_api import expect

    heading = dialog.get_by_role("heading", name=TITLE, exact=True)
    expect(heading).to_be_visible()
    intro = dialog.get_by_text(INTRO, exact=True)
    expect(dialog.get_by_role("checkbox")).to_have_count(3)
    bounds = {"heading": heading.bounding_box(), "intro": intro.bounding_box()}
    for name, help_text in HELP.items():
        control = dialog.get_by_role("checkbox", name=name, exact=True)
        expect(control).to_have_accessible_description(help_text)
        expect(control).to_be_checked(checked=name == "Home")
        expect(control).to_be_enabled(enabled=name != "Home")
        bounds[name] = control.bounding_box()
        bounds[help_text] = dialog.get_by_text(help_text, exact=True).bounding_box()
    print(f"Element Sidebar at {width}:", bounds, flush=True)
    (output / f"element-sidebar-{width}.json").write_text(json.dumps(bounds))
    page.mouse.move(1, 1)
    page.screenshot(path=output / f"element-sidebar-tabs-{width}.png")
    dialog.get_by_role("checkbox", name=ALL, exact=True).press("Tab")
    expect(dialog.get_by_role("checkbox", name=OUTSIDE)).to_be_focused()


def checkbox(app, until, name, checked, enabled=True, timeout=35):
    def state():
        return json.loads(app.accessible_controls("--checkbox-state", name) or "{}")

    def matches():
        current = state()
        return (current.get("checked") is checked and current.get("enabled") is enabled
                and current.get("action") is enabled and current)

    try:
        current = until(f"{name} checked={checked}, enabled={enabled}", matches, timeout=timeout)
    except AssertionError as error:
        raise AssertionError(f"{error}; found {state()}") from error
    if name in HELP:
        assert current["description"] == HELP[name], (name, current)


def check_sidebar(app, output, width):
    reference = json.loads((output / f"element-sidebar-{width}.json").read_text())

    def compare(key, actual, dimensions):
        expected = [reference[key][dim] for dim in dimensions]
        assert all(abs(a - b) <= 1 for a, b in zip(actual, expected)), (key, actual, expected)

    heading = json.loads(app.accessible_controls("--heading-bounds", TITLE))
    intro = json.loads(app.accessible_controls("--paragraph-bounds", INTRO))
    compare("heading", heading[:2], ["x", "y"])
    compare("intro", intro, ["x", "y", "width", "height"])
    squares = []
    for name, help_text in HELP.items():
        x, y, w, h = app.checkbox_bounds(name)
        assert x + w == intro[0] + (638 if width == 1120 else 466) and 20 <= h <= 24, (name, x, y, w, h)
        # The label is clickable too. Measure just the painted square inside the row.
        pixels = subprocess.check_output(["import", "-window", app.window, "-crop",
            f"24x26+{x-2}+{y-2}", "-depth", "8", "rgb:-"], env=app.env)
        ink = [i for i in range(24 * 26) if pixels[3*i:3*i+3] != pixels[:3]]
        checked = json.loads(app.accessible_controls("--checked", name))
        assert (len(ink) > 200) == checked, (name, checked, len(ink))
        if checked and name != "Home":
            assert pixels.count(bytes.fromhex("129a78")) > 250, (name, "missing green fill")
        xs, ys = [i % 24 for i in ink], [i // 24 for i in ink]
        square = [x - 2 + min(xs), y - 2 + min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1]
        assert square[2:] == [20, 20], (name, square)
        compare(name, square, ["x", "y", "width", "height"])
        squares.append(square)
        help_box = json.loads(app.accessible_controls("--paragraph-bounds", help_text))
        compare(help_text, help_box[:2], ["x", "y"])
        assert help_box[0] == x + 32 and help_box[3] <= 21, help_box
    print(f"PASS: Sidebar at {width}, heading {heading}, introduction {intro}, checkboxes {squares}.", flush=True)
