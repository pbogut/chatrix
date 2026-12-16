import { div } from "gpui-kit";
import { h_flex, v_flex, ScrollHandle } from "gpui-base";
import { closeSettings } from "account";

export class KeyboardPage {
  constructor(cx) {
    this.scroll = ScrollHandle.new();
    this.back = cx.focus_handle();
  }

  open() {
    this.scroll.scroll_to_y(0);
    this.back.focus();
  }

  render(content, back, chat, p, mod, t) {
    const scroll = this.scroll;
    content.h_full().key_context("ChatrixShortcuts")
      .child(h_flex().flex_wrap().gap(8).child(back.track_focus(this.back)).child(chat))
      .child(div().font_semibold().child(t("Keyboard shortcuts")))
      .child(v_flex().id("shortcuts").flex_1().min_h(0).pr(14)
        .overflow_y_scrollbar().track_scroll(scroll).children(keyboardShortcuts(p, mod, t)));
    const page = () => Math.max(40, scroll.viewport_size().height - 40);
    const move = target => (_, cx) => {
      scroll.scroll_to_y(target(scroll.offset().y));
      cx.stop_propagation(); cx.notify();
    };
    content.on_action("shortcuts-escape", () => closeSettings())
      .on_action("shortcuts-home", move(() => 0))
      .on_action("shortcuts-end", move(() => scroll.content_size().height))
      .on_action("shortcuts-up", move(y => y - 40))
      .on_action("shortcuts-down", move(y => y + 40))
      .on_action("shortcuts-pageup", move(y => y - page()))
      .on_action("shortcuts-pagedown", move(y => y + page()));
    return h_flex().size_full().justify_center().bg(p.colors.background).child(content);
  }
}

function keyboardShortcuts(p, mod, t) {
  const mac = mod === "Cmd";
  const c = p.colors;
  const shortcut = ([action, keys, enabled = true]) => {
    const title = enabled ? t(action) : t("{action} (disabled)", {action:t(action)});
    const combo = h_flex().items_center().flex_none().gap(4);
    for (const [index, key] of keys.split("+").entries()) {
      if (index) combo.child(div().child("+"));
      combo.child(h_flex().justify_center().min_w(32).py(4).px(6).rounded(4)
        .border(1).border_b(3).border_color(c.muted).child(key));
    }
    return h_flex().items_center().gap(8).text_size(14 + p.fontDelta)
      .role("list_item").accessibility_label(`${title}: ${keys}`)
      .child(div().flex_1().min_w(0).child(title)).child(combo);
  };
  const group = (name, rows) => v_flex().gap(20).pt(20)
    .child(div().font_semibold().text_size(20 + p.fontDelta).role("heading").accessibility_label(t(name)).child(t(name)))
    .child(v_flex().role("list").gap(4).children(rows.map(shortcut)));
  return [
    group("Message composer", [
      ["Send message", p.ctrlEnterToSend ? mod + "+Enter" : "Enter"],
      ["New line", p.ctrlEnterToSend ? "Enter" : "Shift+Enter"],
      ["Bold", mod + "+B", p.markdown],
      ["Italic", mod + "+I", p.markdown],
      ["Quote", mod + "+Shift+>", p.markdown],
      ["Insert link", mod + "+Shift+L", p.markdown],
      ["Code", mod + "+E", p.markdown],
      ["Undo edit", mod + "+Z"],
      ["Redo edit", mac ? "Cmd+Shift+Z" : "Ctrl+Y"],
      ["Start of draft", mod + "+Home"],
      ["End of draft", mod + "+End"],
      ["Cancel reply or edit", "Esc"],
      ["Edit next message at the end of an unchanged edit", "↓"],
      ["Edit previous message at the start of a draft or unchanged edit", "↑"],
      ["Next message in composer history", "Ctrl+Alt+↓"],
      ["Previous message in composer history", "Ctrl+Alt+↑"],
      ["Open sticker picker", mod + "+;", p.showStickersButton],
    ]),
    group("Room", [
      ["Search this room", mod + "+F", p.ctrlFForSearch],
      ["Attach a file", mod + "+Shift+U"],
      ["Dismiss read marker and jump to bottom", "Esc"],
      ["Jump to oldest unread message", "Shift+Page Up"],
      ["Scroll up in the timeline", "Page Up"],
      ["Scroll down in the timeline", "Page Down"],
      ["First loaded message outside the editor", mod + "+Home"],
      ["Latest message outside the editor", mod + "+End"],
    ]),
    group("Room list", [
      ["Open focused room", "Enter"],
      ["Collapse section", "←"],
      ["Expand section", "→"],
      ["Next item", "↓"],
      ["Previous item", "↑"],
      ["First item", "Home"],
      ["Last item", "End"],
    ]),
    group("Accessibility", [
      ["Close dialog or context menu", "Esc"],
      ["Activate focused button", "Enter"],
      ["Save image in viewer", mod + "+S"],
    ]),
    group("Navigation", [
      ["Account menu", mod + "+`"],
      ["Toggle right panel", mod + "+."],
      ["Expand or collapse spaces", mod + "+Shift+D"],
      ["Show keyboard shortcuts", mod + "+/"],
      ["Home", mac ? "Ctrl+Shift+H" : "Ctrl+Alt+H"],
      ["Jump to room", mod + "+K"],
      ["Next unread room or DM", "Alt+Shift+↓"],
      ["Previous unread room or DM", "Alt+Shift+↑"],
      ["Next room or DM", "Alt+↓"],
      ["Previous room or DM", "Alt+↑"],
      ["Open settings", mod + "+,"],
      ["Switch to space by number", mod + "+1–9"],
      ["Back in history", mac ? "Cmd+[" : "Alt+←"],
      ["Forward in history", mac ? "Cmd+]" : "Alt+→"],
      ["Next landmark", "F6"],
      ["Previous landmark", "Shift+F6"],
    ]),
    group("Autocomplete", [
      ["Cancel autocomplete", "Esc"],
      ["Next suggestion", "↓"],
      ["Previous suggestion", "↑"],
      ["Accept suggestion", "Enter"],
      ["Force completion", "Tab"],
    ]),
  ];
}
