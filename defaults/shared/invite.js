import { div } from "gpui-kit";
import { Button, Input, InputState, v_flex } from "gpui-base";
import { contactLabel, invitePerson, reviewEmailInvite, searchPeople } from "chatrix";

const email = value => /^[^\s@]+@[^\s@]+$/.test(value);

export class InviteForm {
  constructor(roomId) {
    this.roomId = roomId;
    this.query = InputState.new({placeholder: "Name or Matrix ID"});
    this.results = [];
    this.query.on("change", (_, cx) => {
      this.results = []; this.notice = ""; cx.notify();
    });
    this.query.on("submit", (_, cx) => this.search(cx));
  }
  search(cx) {
    const query = this.query.value().trim();
    if (!query || this.sending || email(query)) return;
    cx.spawn(async cx => {
      try {
        const results = await searchPeople(query);
        if (this.query.value().trim() !== query) return;
        this.results = results;
        this.notice = results.length ? "" : "No matches in the directory";
      } catch (e) { if (this.query.value().trim() === query) this.notice = String(e); }
      cx.notify();
    });
  }
  render(room, colors, close) {
    const button = (id, label, action) => Button.new(id).cursor_pointer().rounded(6).p(6)
      .accessibility_label(label).focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.field))
      .on_click((_, cx) => action(cx)).child(label);
    const id = this.query.value().trim();
    return v_flex().gap(6).id("room-invite").overflow_y_scrollbar()
      .child(div().font_semibold().child("Invite to " + room.name))
      .child(Input.new(this.query).h(36).px(6).disabled(!!this.sending).bg(colors.field))
      .when(!email(id), el => el.child(button("search-invitees", "Find people", cx => this.search(cx))))
      .when(room.canInviteByEmail && !id, el => el.child("You can also enter an email address."))
      .when(room.canInvite && email(id) && !room.canInviteByEmail, el => el.child("Email invitations are disabled. Enter a Matrix ID."))
      .when(room.canInviteByEmail && email(id), el => el.child(button("invite-email", "Review email invitation", cx => {
        if (this.sending) return;
        this.sending = true; this.notice = ""; cx.notify();
        cx.spawn(async cx => {
          try { await reviewEmailInvite(id, room.id); }
          catch (e) { if (this.roomId === room.id) this.notice = String(e); }
          this.sending = false; cx.notify();
        });
      })))
      .children(this.results.filter(p => p.id !== id).map(p => {
        const name = contactLabel(p.id) || p.name;
        return button(p.id, name && name !== p.id ? `${name} · ${p.id}` : p.id, () => {
          if (!this.sending) this.query.set_value(p.id);
        });
      }))
      .when(room.canInvite && /^@[^:\s]+:\S+$/.test(id), el => el.child(
        button("send-invite", this.sending ? "Sending…" : "Send invitation", cx => {
          if (this.sending) return;
          this.sending = true; cx.notify();
          cx.spawn(async cx => {
            try {
              await invitePerson(id, room.id);
              if (this.roomId === room.id) {
                this.query.set_value(""); this.notice = "Invitation sent to " + id;
              }
            } catch (e) { if (this.roomId === room.id) this.notice = String(e); }
            this.sending = false; cx.notify();
          });
        }).bg(colors.button).text_color(colors.buttonText)))
      .when(!!this.notice, el => el.child(div().child(this.notice)))
      .when(!room.canInvite, el => el.child("Your role cannot invite people to this room."))
      .child(button("close-invite", "Close", close));
  }
}
