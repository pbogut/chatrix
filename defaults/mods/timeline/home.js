import { div, svg } from "gpui-kit";
import { Button, Input, InputState, h_flex, v_flex } from "gpui-base";
import { myProfile, openProfile, searchPeople, startDM, createRoom, roomCreationPolicy, showRoomListPage, isGuest, openSettings } from "chatrix";
import { avatar } from "./avatar.js";

export class Home {
  initForm(page, cx) {
    if (isGuest()) { openSettings("register"); return; }
    this.page = page; this.error = ""; this.results = [];
    this.input = InputState.new({placeholder: page === "people" ? "Name or Matrix ID" : "Room name"});
    this.input.on("change", (_, cx) => { this.results = []; this.error = ""; cx.notify(); });
    this.input.on("submit", (_, cx) => this.submit(cx));
    this.input.focus();
    cx.notify();
  }
  submit(cx, person) {
    if (this.busy) return;
    const query = this.input.value().trim();
    if (!query && !person) return;
    const page = this.page;
    this.busy = true; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        if (page === "create") await createRoom(query, false, roomCreationPolicy().private.enabled);
        else if (person || query.startsWith("@") && query.includes(":")) await startDM(person || query);
        else {
          const results = await searchPeople(query);
          if (this.input.value().trim() === query) {
            this.results = results;
            if (!results.length) this.error = "No matching people";
          }
        }
      } catch (e) { this.error = String(e); }
      this.busy = false; cx.notify();
    });
  }
  render(colors, delta, t) {
    const me = myProfile();
    const root = v_flex().id("welcome").size_full().overflow_y_scrollbar().bg(colors.background)
      .on_size_change(({width}, cx) => {
        const stacked = width < 610;
        if (this.stacked !== stacked) { this.stacked = stacked; cx.notify(); }
      })
      .text_color(colors.text).text_size(16 + delta).items_center();
    const action = (id, label, click) => Button.new(id).cursor_pointer().accessibility_label(label)
      .rounded(8).focus(el => el.border(2).border_color(colors.accent)).on_click((_, cx) => click(cx));
    if (this.page) {
      const create = this.page === "create";
      return root.child(v_flex().w(400).max_w_full().p(16).gap(8)
        .child(div().font_semibold().child(create ? "Create a private group chat" : "Send a direct message"))
        .when(create, el => el.child((roomCreationPolicy().private.enabled ? "The room will be encrypted." :
          "The room will be unencrypted.") + " Invite people after creating it."))
        .child(Input.new(this.input).h(40).px(8).rounded(6).bg(colors.field))
        .child(action("submit", create ? "Create room" : "Find or message", cx => this.submit(cx))
          .bg(colors.button).text_color(colors.buttonText).child(create ? "Create room" : "Find or message"))
        .children(this.results.map(p => action(p.id, "Message " + p.id, cx => this.submit(cx, p.id))
          .bg(colors.field).child((p.name ? p.name + " · " : "") + p.id)))
        .when(!!this.error, el => el.child(this.error))
        .child(action("back", "Back to Home", cx => { if (!this.busy) { this.page = null; cx.notify(); } }).child("Back to Home")));
    }
    const tile = (id, label, click) => action(id, label, click)
      .when(this.stacked, el => el.w_full().min_h(56)).when(!this.stacked, el => el.w(160).min_h(132))
      .px(15).py(8).bg(colors.brand).text_color("#ffffff").hover(el => el.opacity(0.88))
      .child((this.stacked ? h_flex() : v_flex()).w_full().items_center().justify_center().gap(13)
        .child(svg("shipped/icons/" + id + ".svg").flex_none().w(this.stacked ? 24 : 40).h(this.stacked ? 24 : 40))
        .child(div().max_w_full().text_center().text_size(15 + delta).font_semibold().child(label)));
    const label = t(me?.avatar ? "My profile" : "Add a photo so people know it's you.");
    return root.child(div().flex_1()).child(v_flex().w_full().px(25).py(20).items_center().gap(4)
      .when(!!me && !isGuest(), el => el.child(action("my-profile", label, cx =>
        me.avatar ? cx.spawn(async () => openProfile(me.id)) : openSettings("avatar"))
        .relative().tooltip(label).w(52).h(52).rounded(26)
        .child(avatar(me.avatar, me.name, me.id, 52))
        .when(!me.avatar, button => button.child(div().absolute().bottom(-6).right(-6).rounded(13).p(5)
          .bg(colors.background).text_color(colors.muted).child(svg("shipped/icons/camera.svg").w(16).h(16))))))
      .child(div().pt(18).text_center().font_semibold().text_size(32 + delta).child(me ? "Welcome " + (me.name || me.id) : "Welcome"))
      .child(div().text_center().font_semibold().text_size(18 + delta).text_color(colors.muted).child("Now, let's help you get started"))
      .child((this.stacked ? v_flex() : h_flex()).w_full().max_w(this.stacked ? 260 + Math.max(delta, 0) * 12 : 560)
        .pt(72).pb(20).justify_center().gap(this.stacked ? 5 : 40)
        .child(tile("chat", "Send a Direct Message", cx => this.initForm("people", cx)))
        .child(tile("explore", "Explore Public Rooms", () => showRoomListPage("directory")))
        .child(tile("group", "Create a Group Chat", cx => this.initForm("create", cx)))))
      .child(div().flex_1());
  }
}
