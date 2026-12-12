import { div, svg } from "gpui-kit";
import { Button, Input, InputState, Link, Popover, h_flex, v_flex } from "gpui-base";
import { openVoiceRecorder, openLocationShare, presentation, shareLocationPin } from "chatrix";

export function encryptionWarning(id, colors, t) {
  const warning = t("Messages in this room are not end-to-end encrypted");
  return div().id(id).role("status").accessibility_label(warning).tooltip(warning)
    .flex_none().text_color(colors.accent).child(svg("shipped/icons/unencrypted.svg").w(16).h(16));
}

export function composerIcon(id, icon, label, colors) {
  return Button.new(id).accessibility_label(label).tooltip(label)
    .w(26).h(26).flex_none().items_center().justify_center().rounded(13).cursor_pointer()
    .text_color(colors.text).hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
    .child(svg(`shipped/icons/${icon}.svg`).w(20).h(20));
}

export function attachButton(id, label, colors, disabled, choose) {
  return composerIcon(id, "attachment", label, colors).disabled(disabled).on_click((_, cx) => choose(cx));
}

export function mapUrl([lat, lon]) {
  return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=16/${lat}/${lon}`;
}

export function mapLink(row, colors) {
  const [lat, lon] = row.location;
  return Link.new("map-" + row.id).text_color(colors.accent)
    .href(mapUrl(row.location))
    .accessibility_label(`Open ${lat}, ${lon} in OpenStreetMap`).child(`Open map · ${lat}, ${lon}`);
}

export class ShareMenu {
  render(room, thread, colors) {
    if (this.room !== room || this.thread !== thread) {
      this.room = room; this.thread = thread; this.form = null;
    }
    const form = this.form;
    const button = (label, action) => Button.new(label).justify_start().cursor_pointer().px(6).py(4).rounded(5).bg(colors.button)
      .text_color(colors.buttonText).accessibility_label(label).child(label).on_click((_, cx) => action(cx));
    const content = v_flex().w(260).max_w_full().gap(6).p(8).bg(colors.panel).text_color(colors.text);
    if (form?.pin) {
      const field = state => Input.new(state).w_full().h(34).px(6).bg(colors.field);
      content.child(div().font_semibold().child("Share location pin"))
        .child(field(form.coords)).child(field(form.label))
        .when(!!form.error, el => el.child(form.error))
        .child(h_flex().gap(6).child(button("Cancel", cx => { this.form = null; cx.notify(); }))
          .child(button("Post pin", cx => {
            if (form.sending) return;
            const parts = form.coords.value().split(",").map(s => s.trim());
            if (parts.length !== 2 || parts.some(s => !s || !Number.isFinite(Number(s)))) {
              form.error = "Enter latitude and longitude, separated by a comma."; cx.notify(); return;
            }
            form.sending = true; form.error = ""; cx.notify();
            cx.spawn(async cx => {
              try {
                const args = [room, Number(parts[0]), Number(parts[1]), form.label.value()];
                if (thread) args.push(thread);
                await shareLocationPin(...args);
                if (this.form === form) this.form = null;
              } catch (e) { form.error = String(e.message || e); }
              form.sending = false; cx.notify();
            });
          })));
    } else if (form) {
      content.child(button("Voice message", cx => {
        this.form = null; cx.notify();
        if (thread) openVoiceRecorder(room, thread); else openVoiceRecorder(room);
      }));
      if (presentation().locationSharing) {
        content.child(button("Location pin", cx => {
          form.pin = true;
          form.coords = InputState.new({placeholder: "Latitude, longitude"});
          form.label = InputState.new({placeholder: "Optional description"});
          cx.notify();
        })).child(button("Current location", cx => {
          this.form = null; cx.notify();
          if (thread) openLocationShare(room, thread); else openLocationShare(room);
        }));
      }
    }
    return Popover.new("share-menu").anchor("bottom_left").open(!!form)
      .on_open_change((open, cx) => { this.form = open ? {} : null; cx.notify(); })
      .trigger(div().id("share").p(5).cursor_pointer().accessibility_label("Share media or location").child("Share"))
      .content(content);
  }
}
