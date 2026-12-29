"""Inspect the AT-SPI tree of a disposable Chatrix window. Run with system Python."""
import json
import sys
from contextlib import contextmanager

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib

Atspi.init()
desktop = Atspi.get_desktop(0)
pid = int(sys.argv[1])
buttons = {}
focused = []
tabs = []
tab_layout = {}
radios = []
switches = {}
text = []
role = {"--checked": Atspi.Role.CHECK_BOX, "--checkbox-bounds": Atspi.Role.CHECK_BOX,
        "--press-radio": Atspi.Role.RADIO_BUTTON,
        "--press-checkbox": Atspi.Role.CHECK_BOX, "--checkbox-state": Atspi.Role.CHECK_BOX,
        "--paragraph-bounds": Atspi.Role.PARAGRAPH,
        "--menu-item": Atspi.Role.MENU_ITEM, "--link": Atspi.Role.LINK, "--status": Atspi.Role.STATUS_BAR,
         "--status-bounds": Atspi.Role.STATUS_BAR, "--timers": Atspi.Role.TIMER, "--timer-bounds": Atspi.Role.TIMER, "--slider-bounds": Atspi.Role.SLIDER,
         "--image-bounds": Atspi.Role.IMAGE, "--splitter-bounds": Atspi.Role.SEPARATOR,
         "--toolbar-bounds": Atspi.Role.TOOL_BAR, "--toolbar-buttons": Atspi.Role.TOOL_BAR,
         "--group-bounds": Atspi.Role.PANEL,
         "--heading-bounds": Atspi.Role.HEADING,
         "--focus-splitter": Atspi.Role.SEPARATOR}.get(
    sys.argv[2] if len(sys.argv) > 2 else "", Atspi.Role.PUSH_BUTTON)


@contextmanager
def while_present():
    try:
        yield
    except GLib.Error as error:
        # A render can retire the node between any two AT-SPI calls.
        if not error.message.startswith(("/org/a11y/atspi/accessible/", "Unknown object '/org/a11y/atspi/accessible/")):
            raise


def visit(node):
    if sys.argv[2:3] == ["--text"] and node.get_name():
        text.append(node.get_name())
    if sys.argv[2:3] == ["--focused"] and node.get_state_set().contains(Atspi.StateType.FOCUSED):
        focused.append(node.get_name())
    actual = node.get_role()
    if sys.argv[2:3] == ["--radios"] and actual == Atspi.Role.RADIO_BUTTON:
        rect = node.get_extents(Atspi.CoordType.WINDOW)
        radios.append([node.get_parent().get_name(), node.get_name(),
                       node.get_state_set().contains(Atspi.StateType.CHECKED),
                       rect.x, rect.y, rect.width, rect.height])
    # AccessKit maps Role::Switch to a toggle button with the PRESSED state on Linux.
    if sys.argv[2:3] == ["--switches"] and actual == Atspi.Role.TOGGLE_BUTTON:
        rect = node.get_extents(Atspi.CoordType.WINDOW)
        states = node.get_state_set()
        switches[node.get_name()] = {"pressed": states.contains(Atspi.StateType.PRESSED),
                                     "enabled": states.contains(Atspi.StateType.ENABLED),
                                     "action": bool(node.get_action_iface() and node.get_n_actions()),
                                     "bounds": [rect.x, rect.y, rect.width, rect.height]}
    if sys.argv[2:3] == ["--tabs"] and actual == Atspi.Role.PAGE_TAB:
        rect = node.get_extents(Atspi.CoordType.WINDOW)
        tabs.append([node.get_name(), node.get_state_set().contains(Atspi.StateType.SELECTED),
                     rect.x, rect.y, rect.width, rect.height])
    if sys.argv[2:3] == ["--tab-layout"] and actual in (Atspi.Role.PAGE_TAB_LIST, Atspi.Role.SCROLL_PANE):
        rect = node.get_extents(Atspi.CoordType.WINDOW)
        key = "tabs" if actual == Atspi.Role.PAGE_TAB_LIST else node.get_name()
        tab_layout[key] = [rect.x, rect.y, rect.width, rect.height]
    if actual == role or (role == Atspi.Role.PUSH_BUTTON and actual in (Atspi.Role.TOGGLE_BUTTON, Atspi.Role.PAGE_TAB)):
        # Optional horizontal bounds disambiguate a rail avatar from a child
        # with the same name in the contents panel.
        if len(sys.argv) < 6 or sys.argv[2] not in ("--bounds", "--image-bounds", "--status-bounds"):
            buttons[node.get_name()] = node
        else:
            rect = node.get_extents(Atspi.CoordType.WINDOW)
            if int(sys.argv[4]) <= rect.x < int(sys.argv[5]):
                buttons[node.get_name()] = node
    for i in range(node.get_child_count()):
        child = node.get_child_at_index(i)
        if child:
            with while_present():
                visit(child)


for i in range(desktop.get_child_count()):
    app = desktop.get_child_at_index(i)
    if app and app.get_process_id() == pid:
        visit(app)

if sys.argv[2:3] == ["--text"]:
    print(json.dumps(text))
elif sys.argv[2:3] == ["--tabs"]:
    print(json.dumps(tabs))
elif sys.argv[2:3] == ["--tab-layout"]:
    print(json.dumps(tab_layout))
elif sys.argv[2:3] == ["--radios"]:
    print(json.dumps(radios))
elif sys.argv[2:3] == ["--switches"]:
    print(json.dumps(switches))
elif sys.argv[2:3] == ["--focused"]:
    print(json.dumps(focused))
elif sys.argv[2:3] == ["--toolbar-buttons"]:
    toolbar = buttons.get(sys.argv[3])
    if toolbar:
        with while_present():
            items = []
            for i in range(toolbar.get_child_count()):
                button = toolbar.get_child_at_index(i)
                rect = button.get_extents(Atspi.CoordType.WINDOW)
                items.append([button.get_name(), rect.x, rect.y, rect.width, rect.height])
            print(json.dumps(items))
elif sys.argv[2:3] in (["--status"], ["--timers"]):
    print(json.dumps(sorted(buttons)))
elif sys.argv[2:3] in (["--focus-if-present"], ["--focus-splitter"]):
    node = buttons.get(sys.argv[3])
    with while_present():
        if node and node.grab_focus():
            print("focused")
elif sys.argv[2:3] in (["--press-if-present"], ["--press-checkbox"], ["--press-radio"], ["--menu-item"], ["--link"]):
    node = buttons.get(sys.argv[3])
    # A rerender can retire the node after the walk. The caller waits for
    # "pressed" and retries the lookup against the next tree if needed.
    with while_present():
        if node and node.get_n_actions() and node.do_action(0):
            print("pressed")
elif sys.argv[2:3] in (["--bounds"], ["--checkbox-bounds"], ["--paragraph-bounds"], ["--toolbar-bounds"], ["--group-bounds"], ["--heading-bounds"], ["--splitter-bounds"], ["--slider-bounds"], ["--image-bounds"], ["--timer-bounds"], ["--status-bounds"]):
    node = buttons.get(sys.argv[3])
    if node:
        with while_present():
            rect = node.get_extents(Atspi.CoordType.WINDOW)
            print(json.dumps([rect.x, rect.y, rect.width, rect.height]))
elif sys.argv[2:3] in (["--pressed"], ["--checked"]):
    node = buttons.get(sys.argv[3])
    if node:
        with while_present():
            state = Atspi.StateType.CHECKED if sys.argv[2] == "--checked" else Atspi.StateType.PRESSED
            print(json.dumps(node.get_state_set().contains(state)))
elif sys.argv[2:3] == ["--checkbox-state"]:
    node = buttons.get(sys.argv[3])
    if node:
        with while_present():
            states = node.get_state_set()
            print(json.dumps({"checked": states.contains(Atspi.StateType.CHECKED),
                              "enabled": states.contains(Atspi.StateType.ENABLED),
                              "action": bool(node.get_action_iface() and node.get_n_actions()),
                              "description": node.get_description()}))
elif sys.argv[2:3] == ["--can-press"]:
    node = buttons.get(sys.argv[3])
    if node:
        with while_present():
            print(json.dumps(bool(node.get_action_iface() and node.get_n_actions())))
elif len(sys.argv) > 2:
    node = buttons[sys.argv[2]]
    assert node.get_n_actions() and node.do_action(0), f"no action for {sys.argv[2]}"
else:
    print(json.dumps(sorted(buttons)))
