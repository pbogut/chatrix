import { View, div, svg } from "gpui-kit";
import { Button, Scrollbar, ScrollHandle, TextView, h_flex, v_flex } from "gpui-base";
import { closeMessageEdits, formatTimestamp, messageEdits, messageEditsTarget, presentation,
  openMessageSource, removeMessageEdit } from "chatrix";
import { translator } from "./language.js";
import { dateDivider } from "./timestamp.js";
import { changedText } from "./diff.js";

export default class EditHistory extends View {
  init(_, cx) {
    this.closeFocus = cx.focus_handle();
    this.moreFocus = cx.focus_handle();
    this.cancelFocus = cx.focus_handle();
    this.removeFocus = cx.focus_handle();
    this.scroll = ScrollHandle.new();
    cx.bind_keys(["escape", "tab", "shift-tab", "home", "end"].map(key =>
      ({keystroke:key, action:"edits-" + key, context:"MessageEdits"})));
  }
  load(cx) {
    const page = this.page;
    if (!page || page.loading) return;
    page.loading = true;
    page.error = "";
    cx.notify();
    cx.spawn(async cx => {
      try {
        const {versions, next} = await messageEdits(page.room, page.row, page.next);
        if (this.page !== page) return;
        const start = page.versions.length;
        const seen = new Set(page.versions.map(v => v.eventId));
        for (const version of versions) {
          if (seen.has(version.eventId)) continue;
          seen.add(version.eventId);
          if (!version.original) version.remove = cx.focus_handle();
          if (page.developerMode) version.source = cx.focus_handle();
          page.versions.push(version);
        }
        // Relations arrive in stream order. An earlier page can contain
        // a more recent edit, so merge before comparing adjacent versions.
        page.versions.sort((a, b) => Number(a.original) - Number(b.original)
          || b.timestamp - a.timestamp || (a.eventId < b.eventId ? 1 : a.eventId > b.eventId ? -1 : 0));
        for (let i = 1; i < page.versions.length; i++) {
          const newer = page.versions[i - 1], older = page.versions[i];
          if (newer.previous !== older.eventId) {
            newer.diff = changedText(older, newer);
            newer.previous = older.eventId;
          }
        }
        page.next = next;
        if (this.page === page && page.versions.length > start) {
          this.scroll.scroll_to_item(start && !next ? page.versions.length - 1 : start);
        }
      } catch (error) {
        page.error = String(error);
      }
      page.loading = false;
      if (this.page === page) cx.notify();
    });
  }
  confirm(page, colors, t) {
    const version = page.confirm;
    const cancel = cx => {
      if (page.removing) return;
      page.confirm = null;
      page.removeError = "";
      version.remove.focus();
      this.scroll.scroll_to_item(page.versions.indexOf(version));
      cx.notify();
    };
    const cycle = () => (this.cancelFocus.is_focused() ? this.removeFocus : this.cancelFocus).focus();
    const remove = cx => {
      if (page.removing) return;
      page.removing = true;
      cx.notify();
      cx.spawn(async cx => {
        try {
          await removeMessageEdit(page.room, page.row, version.eventId);
          if (this.page !== page) return;
          this.page = null;
        } catch (error) {
          if (this.page !== page) return;
          page.removing = false;
          if (page.confirm === version) {
            page.removeError = String(error);
            this.cancelFocus.focus();
          }
        }
        cx.notify();
      });
    };
    const action = (id, label, focus, callback) => Button.new(id).accessibility_label(t(label)).track_focus(focus)
      .px(12).py(6).rounded(6).bg(colors.field).cursor_pointer().disabled(!!page.removing)
      .hover(el => el.bg(colors.selected)).focus(el => el.border(1).border_color(colors.accent))
      .on_click((_, cx) => callback(cx)).child(t(label));
    return v_flex().key_context("MessageEdits").gap(16).bg(colors.background).text_color(colors.text)
      .w(440).max_w_full().p(24).rounded(20).on_mouse_down_out((_, cx) => cancel(cx))
      .on_action("edits-escape", (_, cx) => cancel(cx))
      .on_action("edits-tab", cycle).on_action("edits-shift-tab", cycle)
      .child(div().font_semibold().child(t("Remove this edit?")))
      .child(div().truncate().child(version.body))
      .when(!!page.removeError, el => el.child(div().role("status").accessibility_label(page.removeError)
        .text_color(colors.critical).child(page.removeError)))
      .child(h_flex().gap(8).justify_end()
        .child(action("cancel-remove", "Cancel", this.cancelFocus, cancel))
        .child(action("confirm-remove", "Remove", this.removeFocus, remove).text_color(colors.critical)));
  }
  inspect(page, version, cx) {
    if (page.inspecting) return;
    version.source.focus();
    page.inspected = version;
    page.inspecting = true;
    page.sourceError = "";
    cx.spawn(async cx => {
      try {
        await openMessageSource(page.room, page.row, version.eventId);
      } catch (error) {
        page.sourceError = String(error);
      }
      page.inspecting = false;
      if (this.page === page) cx.notify();
    });
  }
  render() {
    const target = messageEditsTarget();
    if (!target) return div();
    const {colors, fontDelta, language, developerMode} = presentation(), t = translator(language);
    // A change in removal rights leaves the versions and source request valid.
    const {canRemove, ...identity} = target;
    const key = JSON.stringify([identity, developerMode]);
    if (this.page?.key !== key) {
      this.page = {...identity, developerMode, key, versions:[], next:null};
    }
    const page = this.page, more = !page.loading && !!(page.error || page.next);
    if (!canRemove && (page.confirm || page.versions.some(v => v.remove?.is_focused()))) {
      page.confirm = null;
      page.removeError = "";
      this.closeFocus.focus();
    }
    const jump = (index, cx) => { this.scroll.scroll_to_item(index); cx.notify(); };
    const overlay = v_flex().size_full().items_center().justify_center().px(8)
      .on_action("focus-inspected-version", (_, cx) => {
        const version = page.inspected;
        if (!version || page.confirm || version.source.is_focused()) return;
        version.source.focus();
        jump(page.versions.indexOf(version), cx);
      })
      .on_action("focus-overlay", () => (page.confirm ? this.cancelFocus : this.closeFocus).focus());
    if (page.confirm) return overlay.child(this.confirm(page, colors, t));
    const showRemove = canRemove && !page.removing;
    const cycle = (direction, cx) => {
      const stops = [this.closeFocus];
      if (more) stops.push(this.moreFocus);
      for (const v of page.versions) {
        if (showRemove && v.remove) stops.push(v.remove);
        if (v.source) stops.push(v.source);
      }
      const i = stops.findIndex(f => f.is_focused());
      const focus = stops[(i + direction + stops.length) % stops.length];
      focus.focus();
      const index = page.versions.findIndex(v => v.remove === focus || v.source === focus);
      if (index >= 0) jump(index, cx);
    };
    const width = window.viewport_size().width, inset = width < 600 ? 12 : 40;
    const close = t("Close message edits");
    let day;
    const card = v_flex().id("history-" + key).relative().rounded(24).bg(colors.background)
      .text_color(colors.text).text_size(15 + fontDelta).px(inset).pt(32).pb(48)
      .on_size_change((_, cx) => {
        if (this.page !== page || page.started) return;
        page.started = true;
        this.closeFocus.focus();
        this.load(cx);
      })
      .key_context("MessageEdits")
      .on_action("edits-escape", () => closeMessageEdits())
      .on_action("edits-tab", (_, cx) => cycle(1, cx)).on_action("edits-shift-tab", (_, cx) => cycle(-1, cx))
      .on_action("edits-home", (_, cx) => jump(0, cx))
      .on_action("edits-end", (_, cx) => jump(Math.max(0, page.versions.length - 1), cx))
      .child(h_flex().items_center().pr(38).mb(24)
        .child(div().flex_1().text_size(24 + fontDelta).line_height(`${30 + fontDelta}px`).font_semibold().child(t("Message edits")))
        .when(more, el => {
          const label = t(page.error ? "Retry" : "Earlier edits");
          return el.child(Button.new("earlier-edits").track_focus(this.moreFocus).accessibility_label(label)
            .cursor_pointer().p(5).rounded(4).bg(colors.field).focus(el => el.bg(colors.selected))
            .on_click((_, cx) => { this.closeFocus.focus(); this.load(cx); }).child(label));
        }))
      .child(Button.new("close-edits").absolute().right(16).top(16).w(28).h(28).rounded(14)
        .track_focus(this.closeFocus).accessibility_label(close).tooltip(close).cursor_pointer()
        .items_center().justify_center().text_color(colors.muted).bg(colors.eventCard)
        .hover(el => el.bg(colors.selected)).focus(el => el.border(2).border_color(colors.text))
        .on_click(() => closeMessageEdits()).child(svg("shipped/icons/close.svg").w(20).h(20)))
      .child(div().relative().mx(8).child(v_flex().id("versions")
        .max_h(Math.max(64, window.viewport_size().height * 0.6 - 134)).overflow_y_scroll().track_scroll(this.scroll)
        .children(page.versions.map((version, index) => {
          const time = formatTimestamp(version.timestamp);
          const newDay = time && day !== time.date;
          day = time?.date;
          const action = (id, label, title, focus, run) => Button.new(id + version.eventId)
            .track_focus(focus).accessibility_label(label).cursor_pointer().px(6)
            .text_size(13 + fontDelta).line_height(`${22 + fontDelta}px`)
            .focus(b => b.text_color(colors.text).underline()).hover(b => b.underline())
            .on_click((_, cx) => run(cx)).child(t(title));
          return v_flex().flex_none()
            .when(newDay, el => el.child(dateDivider("version-day-" + version.eventId, time.dayLabel, colors, fontDelta).mx(10).pb(0)))
            .child(h_flex().items_start().gap(16).pl(10).py(2).rounded(4).text_color("#00000000")
              .hover(el => el.bg(colors.eventCard).text_color(colors.text))
              .child(div().flex_none().w(48).text_center().text_color(colors.muted)
                .text_size(11 + fontDelta).line_height(`${22 + fontDelta}px`).child(time?.clock || ""))
              .child(div().flex_1().min_w(0).text_color(colors.text).text_size(15 + fontDelta)
                .child(version.diff || version.formattedBody
                  ? TextView.html("version-" + version.eventId, version.diff || version.formattedBody).scrollable(false)
                    .text_size(15 + fontDelta).text_color(colors.text)
                  : div().line_height(`${22 + fontDelta}px`).child(version.body)))
              .when(version.original, el => el.child(div().text_size(12 + fontDelta).text_color(colors.muted).child(t("Original"))))
              .when(showRemove && !!version.remove, el => el.child(action("remove-", t("Remove edit at {time}", {time:time?.clock || ""}),
                "Remove", version.remove, cx => {
                  page.confirm = version;
                  this.cancelFocus.focus();
                  cx.notify();
                })))
              .when(!!version.source, el => el.child(action("source-", version.original
                ? t("View source of original message") : t("View source of edit {number}", {number:index + 1}),
                "View source", version.source, cx => this.inspect(page, version, cx)))));
        }))
        .when(page.loading, el => el.child(t("Loading edits…")))
        .when(!!page.error, el => el.child(div().text_color(colors.critical).child(page.error))))
        .child(Scrollbar.vertical("versions").absolute().inset_0()))
      .when(!!page.sourceError, el => el.child(div().text_color(colors.critical).child(page.sourceError)));
    return overlay
      .child(div().w(776).max_w_full().rounded(36).border(1).border_color(colors.border).p(11)
        .bg("#80808033").on_mouse_down_out(() => closeMessageEdits()).child(card));
  }
}
