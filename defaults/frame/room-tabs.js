import { ScrollHandle, v_flex } from "gpui-base";
import { closeSettings } from "account";
import { SettingsTabs } from "./settings-tabs.js";

export function askToJoin(access) {
  return access?.join === "knock" && access.knockSupported;
}

export function offersPeople({space}, access) {
  return !space && askToJoin(access);
}

const panelGap = 8;

// Keep handles by destination. People can appear or disappear during sync.
export class RoomTabs extends SettingsTabs {
  constructor(cx, open) {
    super(cx, [
      {name:"General", icon:"settings"},
      {name:"People", icon:"group", visible:offersPeople},
      {name:"Voice & Video", icon:"video", visible:({space}, access) => !space && access?.elementCall != null},
      {name:"Security & Privacy", icon:"lock", visible:({space}) => !space},
      {name:"Security & Privacy", icon:"visible", visible:({space}) => space},
      {name:"Roles & Permissions", icon:"verified"},
      {name:"Notifications", icon:"notifications", visible:({space}) => !space},
      {name:"Bridges", icon:"extensions", visible:({space}, access, s) => !space && access && s.bridgeState},
      {name:"Polls", icon:"poll", visible:({space}) => !space},
      {name:"Advanced", icon:"preferences", visible:(_, access, s) => s.advancedSettings},
    ].map(tab => ({...tab, open:cx => open(cx, tab.name)})));
    this.body = ScrollHandle.new();
    cx.bind_keys([{keystroke:"escape", action:"close-room-settings", context:"ChatrixRoomSettings"}]);
  }
  panel(locked) {
    return v_flex().id("room-settings-page").h_full().gap(panelGap).pr(14)
      .overflow_y_scrollbar().track_scroll(this.body)
      .key_context("ChatrixRoomSettings").on_action("close-room-settings", () => {
        if (!locked) closeSettings();
      });
  }
  listPanel(locked) {
    const scroll = this.body;
    return this.panel(locked).on_key_down(({keystroke}, cx) => {
      const step = Math.max(40, scroll.viewport_size().height - 40);
      const delta = {up:-40, down:40, pageup:-step, pagedown:step}[keystroke];
      if (!delta) return;
      scroll.scroll_to_y(scroll.offset().y + delta);
      cx.stop_propagation(); cx.notify();
    });
  }
  rows(panel) {
    const scroll = this.body;
    let count = 0;
    return {
      get count() { return count; },
      add(row) {
        const index = count++;
        panel.child(row.flex_none().on_key_up(({key}, cx) => {
          if (key === "tab") { scroll.scroll_to_item(index); cx.notify(); }
        }));
      },
    };
  }
  bridgeRows(panel, page) {
    const rows = this.rows(panel);
    const {measure, track} = page.layout(panelGap, this.body);
    // General observes its panel too. Each page needs an initial measurement
    // even when a tab switch leaves the viewport exactly the same size.
    panel.id("bridge-settings-page").on_size_change(measure("panel"));
    return (row, target) => {
      if (target) {
        track(target, rows.count);
        row.track_focus(target.handle);
      }
      rows.add(v_flex().id("bridge-row-" + rows.count).on_size_change(measure(rows.count)).child(row));
    };
  }
  profilePanel(editor, locked, form, actions, feedback) {
    const panel = this.panel(locked);
    if (feedback && feedback !== editor.feedback) this.body.scroll_to_item(1);
    editor.feedback = feedback;

    // The form and the feedback block are the first two children. Follow a
    // reflow only if the user could see the block before the size changed.
    const sizes = editor.profileSizes ??= {};
    const measure = part => ({height}, cx) => {
      const offset = this.body.offset().y;
      const visible = () => {
        const top = sizes.form + panelGap - offset;
        return top >= 0 && top + sizes.actions <= sizes.panel;
      };
      const wasVisible = visible();
      sizes[part] = height;
      if (feedback && wasVisible && !visible()) {
        this.body.scroll_to_item(1);
        cx.notify();
      }
    };
    panel.on_size_change(measure("panel"))
      .child(form.id("profile-fields").on_size_change(measure("form")));
    if (actions) panel.child(actions.id("profile-actions").on_size_change(measure("actions")));
    return panel;
  }
  focusPage(name, cx) {
    this.focus(this.visible.findIndex(tab => tab.name === name), cx);
  }
  render(cx, active, panel, s, t, {busy, editor, fields}, access) {
    const title = t(fields.space ? "Settings" : "Room Settings");
    const name = (s.settingsRoomName || fields.name || editor.id).replace(/[\t\r\n ]+/g, " ");
    // Element keeps room and space labels at 640. Below that, leave room
    // for the form by using the same icons and hints as user settings.
    const view = super.render(active, panel, s, t, busy, busy, cx, {
      heading:title + " - " + name, compactAt:639, visibleArgs:[fields, access, s],
    }).id("room-settings").on_size_change((_, cx) => cx.notify());
    // Direct entry focuses the panel before the filtered tab list is mounted.
    if (this.active !== active) this.scroll.scroll_to_item(this.visible.findIndex(tab => tab.name === active));
    this.active = active;
    return view;
  }
}
