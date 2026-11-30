"""Measure the same timeline word with a device font and text-size override."""
import json
import os
from pathlib import Path
import subprocess


def check_fonts(alice, laptop, until):
    laptop.login("alice")
    alice.click("Close", left=800)
    laptop.click("Close", left=800)
    word = "Millilitre"
    alice.send(word)
    def width(device):
        # The composer can still contain the submitted word until the queue
        # acknowledges it. Only measure the text that made it into the timeline.
        def timeline_word():
            for buttons in (False, True):
                for row in device.words(buttons=buttons, enlarged=buttons):
                    if row["text"] == word and int(row["left"]) >= 440 and int(row["top"]) < 666:
                        return int(row["width"])
        return until(f"{device.name}: timeline text width", timeline_word)
    laptop.see(word, left=440)
    original = width(alice)
    other = width(laptop)

    def appearance():
        alice.xdo("key", "ctrl+comma")
        alice.click("Appearance")
    def scroll(down):
        alice.xdo("mousemove", "--window", alice.window, 590, 450, "click", "--repeat", 32, 5 if down else 4)
    def advanced():
        appearance()
        scroll(True)
        alice.click("advanced")
        scroll(True)
    def back():
        scroll(False)
        alice.click("chat")
    def restart():
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()

    advanced()
    alice.click("Use", buttons=True, left=350)
    scroll(True)
    alice.click("family", dy=29)
    alice.xdo("type", 'Absent, "DejaVu Sans Mono", Noto Sans')
    alice.click("Apply")
    back()
    mono = width(alice)
    assert mono > original + 10, (original, mono)
    assert abs(width(laptop) - other) <= 2
    restart()
    assert abs(width(alice) - mono) <= 2
    advanced()
    alice.see("Absent")
    alice.click("Use", buttons=True, left=350)
    back()
    until("restored proportional text width", lambda: abs(width(alice) - original) <= 2)

    def choose(size):
        appearance()
        scroll(True)
        alice.click("Text")
        scroll(True)
        alice.click(str(size), buttons=True)
        back()
    choose(36)
    assert width(alice) > original * 1.9
    alice.type_message("Bloom :sunflower")
    alice.see("sunflower", buttons=True)
    alice.xdo("key", "Tab")
    alice.xdo("key", "Return")
    laptop.see("Bloom", left=440)
    alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-font-36.png"))
    def sunflower(device):
        row = device.see("Bloom", left=440)
        x = int(row["left"]) + int(row["width"])
        crop = f"54x54+{x}+{int(row['top']) - 8}"
        pixels = subprocess.check_output(["import", "-window", device.window, "-crop", crop, "-depth", "8", "rgb:-"], env=device.env)
        # The rasterizer blends layers: solid Twemoji petals can be a few
        # levels darker than the CPAL color #ffac33 on a dark background.
        colors = list(zip(pixels[::3], pixels[1::3], pixels[2::3]))
        petals = sum(abs(r - 255) <= 6 and abs(g - 172) <= 6 and abs(b - 51) <= 6 for r,g,b in colors)
        colored = sum(max(rgb) - min(rgb) > 70 for rgb in colors)
        return petals, colored
    until("Twemoji sunflower petals", lambda: sunflower(alice)[0] > 30)
    assert sunflower(laptop)[0] > 8
    large_width = width(alice)
    advanced()
    alice.click("Bundled")
    back()
    def system_sunflower():
        petals, colored = sunflower(alice)
        return petals < 10 and colored > 100
    until("system sunflower replaced the shipped glyph", system_sunflower)
    assert abs(width(alice) - large_width) <= 2
    restart()
    assert width(alice) > original * 1.9 and abs(width(laptop) - other) <= 2
    assert system_sunflower() and sunflower(laptop)[0] > 8
    choose(9)
    # At 9 px the timeline letters are only eight pixels tall. Measure the
    # last two light-text lines (Millilitre and Bloom) without OCR.
    def small_lines():
        width = 230
        pixels = subprocess.check_output(["import", "-window", alice.window, "-crop", f"{width}x400+485+265",
                                          "-depth", "8", "rgb:-"], env=alice.env)
        lines = []
        line = set()
        for y in range(400):
            row = pixels[y * width * 3:(y + 1) * width * 3]
            letters = {x for x,(r,g,b) in enumerate(zip(row[::3], row[1::3], row[2::3]))
                       if min(r,g,b) >= 160 and max(r,g,b) - min(r,g,b) < 12}
            if letters:
                line.update(letters)
            elif line:
                lines.append(max(line) - min(line) + 1)
                line.clear()
        return lines[-2:]
    until("both timeline words shrank at 9 px", lambda: len(sizes := small_lines()) == 2 and all(12 < n < original * .75 for n in sizes))
    appearance()
    # The whole dialog fits at 9 px. Read the small labels at 4x so we can
    # activate Reset without relying on its vertical position.
    screenshot = Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-font-9-settings.png"
    alice.run("import", "-window", alice.window, str(screenshot))
    image = subprocess.check_output(["convert", str(screenshot),
                                     "-crop", "440x550+342+148", "+repage", "-resize", "400%", "-colorspace", "gray",
                                     "-threshold", "65%", "-negate", "png:-"])
    tsv = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "6", "tsv"], input=image, capture_output=True, check=True).stdout
    reset = next(line.split("\t") for line in tsv.decode().splitlines() if line.endswith("\tReset"))
    alice.xdo("mousemove", "--window", alice.window, 342 + int(reset[6]) // 4 + 3, 148 + int(reset[7]) // 4 + 3, "click", 1)
    back()
    assert abs(width(alice) - original) <= 2
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    (alice.config / "config.json").write_text(json.dumps({"setting_defaults": {"UIFeature.advancedSettings": False}}))
    alice.start()
    alice.see("Bloom", left=440)
    appearance()
    scroll(True)
    assert not any(w["text"].lower() == "advanced" for w in alice.words())
    print("PASS: the open timeline used the device font and the 9 and 36 px sizes. Changing the emoji font replaced the sunflower without resizing ordinary text. Device choices survived restart, reset restored defaults, and deployment hid the advanced controls.", flush=True)
