import { View, div } from "gpui-kit";
import { Input, InputState, v_flex, h_flex } from "gpui-base";
import { details, perform, closeSettings } from "account";

export default class Account extends View {
  init() {
    this.server = InputState.new({placeholder: "https://matrix.org"});
    this.user = InputState.new({placeholder: "@name:matrix.org"});
    this.password = InputState.new({placeholder: "Account password"});
    this.key = InputState.new({placeholder: "Recovery key"});
    this.password.set_masked(true);
    this.key.set_masked(true);
    this.password.on("submit", (_, cx) => { if (!details().user) this.login(cx); });
  }
  login(cx) {
    this.run(cx, "login", this.server.value().trim() || "https://matrix.org", this.user.value(), this.password.value());
  }
  run(cx, action, ...args) {
    if (this.busy) return;
    this.error = ""; this.info = ""; this.busy = true; cx.notify();
    cx.spawn(async cx => {
      try {
        const result = await perform(action, ...args);
        if (action === "enableRecovery") this.recoveryKey = result;
        if (action === "recover") this.info = "Recovery complete.";
        if (action === "login") closeSettings();
      } catch (err) { this.error = String(err.message ?? err); }
      this.password.set_value(""); this.key.set_value(""); this.busy = false; cx.notify();
    });
  }
  render() {
    const s = details(), v = s.verification ?? {};
    const label = text => div().text_size(13).text_color("#adc2d7").child(text);
    const field = (title, input) => v_flex().gap(3).child(label(title)).child(
      Input.new(input).w_full().h(36).p(7).rounded(5).bg("#34465a").text_color("#ffffff"));
    const button = (id, title, action) => div().id(id).rounded(6).p(7).bg("#285e55").cursor_pointer()
      .on_click((_e, cx) => action(cx)).child(title);
    const content = v_flex().w(460).max_w_full().p(20).gap(8).text_color("#edf5fc")
      .child(div().text_size(23).font_semibold().child(s.user ? "Account settings" : "Sign in to Chatrix"));
    if (!s.ready) content.child(label("Restoring session…"));
    else if (!s.user) content.child(field("Homeserver", this.server)).child(field("Matrix ID", this.user))
      .child(field("Password", this.password)).child(button("login", "Sign in", cx => this.login(cx)));
    else {
      content.child(label(s.user + " · " + s.device + (s.verified ? " · Verified" : " · Unverified")))
        .child(button("back", "Back to chat", closeSettings))
        .child(div().font_semibold().child("Device pairing"))
        .child(button("devices", "Find my other devices", cx => this.run(cx, "devices")))
        .children(s.devices.map(id => button("pair-" + id, "Verify with " + id, cx => this.run(cx, "pair", id))));
      if (v.phase) content.child(label(`Verification: ${v.phase} · ${v.peer} ${v.device ?? ""}`));
      if (v.phase === "requested") content.child(button("accept", "Accept verification request", cx => this.run(cx, "accept", v.id)));
      if (v.phase === "compare") content.child(label("Compare on both devices:"))
        .child(div().text_size(19).child((v.emoji ?? []).join(" "))).child(div().child(v.numbers.join("   ")))
        .child(button("confirm", "They match", cx => this.run(cx, "confirm", v.id)));
      if (["requested","waiting","compare"].includes(v.phase)) content.child(button("cancel", "Cancel verification", cx => this.run(cx, "cancel", v.id)));
      content.child(div().font_semibold().child("Key backup and recovery"));
      if (this.recoveryKey) {
        content.child(label("Save this recovery key somewhere private."))
          .child(div().child(this.recoveryKey))
          .child(button("copy-key", "Copy recovery key", cx => { cx.write_to_clipboard(this.recoveryKey); }))
          .child(button("saved", "I saved my key", cx => { this.recoveryKey = ""; cx.notify(); }));
      } else content.child(field("Password to set up backup", this.password))
        .child(button("backup", "Enable recovery", cx => this.run(cx, "enableRecovery", this.password.value())));
      content.child(field("Recover from an existing backup", this.key))
        .child(button("recover", "Recover keys", cx => this.run(cx, "recover", this.key.value())))
        .child(button("logout", this.confirmLogout ? "Confirm sign out of this device" : "Sign out", cx => {
          if (this.confirmLogout) this.run(cx, "logout"); else { this.confirmLogout = true; cx.notify(); }
        }));
    }
    content.child(label(this.busy ? "Working…" : (this.error || this.info || s.notice || "")));
    return h_flex().id("account-frame").size_full().overflow_y_scrollbar().items_start().justify_center().bg("#202c39").child(content);
  }
}
