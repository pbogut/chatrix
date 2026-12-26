import { ScrollHandle, v_flex } from "gpui-base";
import { closeSettings } from "account";
import { SettingsTabs } from "./settings-tabs.js";

export function askToJoin(access) {
  return access?.join === "knock" && access.knockSupported;
}

export function offersPeople({space}, access) {
  return !space && askToJoin(access);
}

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
      {name:"Bridges", icon:"extensions", visible:({space}, _, s) => !space && s.bridgeState},
      {name:"Polls", icon:"poll", visible:({space}) => !space},
      {name:"Advanced", icon:"preferences", visible:(_, access, s) => s.advancedSettings},
    ].map(tab => ({...tab, open:cx => open(cx, tab.name)})));
    this.body = ScrollHandle.new();
    cx.bind_keys([{keystroke:"escape", action:"close-room-settings", context:"ChatrixRoomSettings"}]);
  }
  panel(locked) {
    return v_flex().id("room-settings-page").h_full().gap(8).pr(14)
      .overflow_y_scrollbar().track_scroll(this.body)
      .key_context("ChatrixRoomSettings").on_action("close-room-settings", () => {
        if (!locked) closeSettings();
      });
  }
  focusPage(name, cx) {
    this.focus(this.visible.findIndex(tab => tab.name === name), cx);
  }
  render(cx, active, panel, s, t, {busy, editor, fields}, access) {
    const title = t(fields.space ? "Settings" : "Room Settings");
    const name = (s.settingsRoomName || fields.name || editor.id).replace(/[\t\r\n ]+/g, " ");
    // Element keeps room and space labels at 640. Below that, leave room
    // for the form by using the same icons and hints as user settings.
    return super.render(active, panel, s, t, busy, busy, cx, {
      heading:title + " - " + name, compactAt:639, visibleArgs:[fields, access, s],
    }).id("room-settings").on_size_change((_, cx) => cx.notify());
  }
}
