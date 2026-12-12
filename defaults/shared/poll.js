import { div, svg } from "gpui-kit";
import { Button, h_flex, v_flex, InputState, Input, Popover } from "gpui-base";
import { createPoll, isGuest, openSettings, voteInPoll } from "chatrix";

function pollStatus(poll, t) {
  const count = poll.voteCount;
  if (poll.ended) return t(count === 1 ? "Final result based on 1 vote" : "Final result based on {count} votes", {count});
  if (count == null) return t("Results will be visible when the poll is ended");
  if (!count) return t("No votes cast");
  if (poll.answers.some(a => a.selected)) return t(count === 1 ? "Based on 1 vote" : "Based on {count} votes", {count});
  return t(count === 1 ? "1 vote cast. Vote to see the results" : "{count} votes cast. Vote to see the results", {count});
}

export function pollCard(row, canVote, {colors, fontDelta}, t) {
  const poll = row.poll;
  const status = pollStatus(poll, t);
  const highest = Math.max(...poll.answers.map(a => a.votes ?? 0));
  const icon = poll.ended ? "poll-ended" : "poll";
  return v_flex().mt(8).gap(8).text_size(15 + fontDelta).min_w(0)
    .child(h_flex().gap(12).items_center().font_semibold().line_height(`${24 + fontDelta}px`)
      .child(svg(`shipped/icons/${icon}.svg`).w(20).h(20).flex_none())
      .child(div().min_w(0).child(row.body))
      .when(row.edited, el => el.child(div().text_size(12 + fontDelta).text_color(colors.muted).child(t("(edited)")))))
    .child(v_flex().gap(16).max_w(550).children(poll.answers.map((answer, i) => {
      const winner = poll.ended && highest > 0 && answer.votes === highest;
      const checked = poll.ended ? winner : answer.selected;
      const color = winner ? colors.accent : colors.activityDot;
      const votes = answer.votes == null ? "" : t(answer.votes === 1 ? "1 vote" : "{count} votes", {count:answer.votes});
      const percent = poll.voteCount ? Math.round((answer.votes ?? 0) * 100 / poll.voteCount) : 0;
      const label = t("Option {number}, {answer}", {number:i+1, answer:answer.text})
        + (winner ? ", " + t("winning option") : checked ? ", " + t("selected") : "") + (votes ? ", " + votes : "");
      const option = canVote && !poll.ended
        ? Button.new("answer-" + i).item_action("vote:" + JSON.stringify([row.id, answer.id]))
          .accessibility_label(label).disabled(checked)
          .when(!checked, b => b.cursor_pointer().hover(el => el.bg(colors.field)).focus(el => el.border_color(colors.accent)))
        : div().flex().role("status").accessibility_label(label);
      return option.flex_col().w_full().px(12).py(6).gap(8).rounded(8).border(1).border_color(colors.selected)
        .child(h_flex().w_full().pl(2).items_center().gap(8).min_h(24)
          .child(h_flex().flex_none().w(16).h(16).rounded(8).border(1).border_color(checked ? color : colors.muted)
            .when(checked, el => el.bg(color).text_color(colors.background).items_center().justify_center()
              .child(div().text_size(12).line_height("14px").child("✓"))))
          .child(div().min_w(0).flex_1().child(answer.text))
          .when(!!votes, el => el.child(h_flex().flex_none().gap(4).items_center().text_color(colors.muted).text_size(12 + fontDelta)
            .when(winner, el => el.child(svg("shipped/icons/trophy.svg").w(12).h(12).text_color(color)))
            .child(votes))))
        .child(div().w_full().h(8).rounded(8).bg(colors.eventCard)
          .when(percent > 0, el => el.child(div().w(percent + "%").h(8).rounded(8).bg(color))));
    })))
    .child(div().role("status").accessibility_label(status).text_color(colors.muted).text_size(12 + fontDelta).child(status));
}

export function activatePollVote(room, key, findRow) {
  if (isGuest()) return openSettings("register");
  const [id, answer] = JSON.parse(key.slice("vote:".length));
  const poll = findRow(id)?.poll;
  if (!room?.canVote || !poll || poll.ended || !poll.answers.some(a => a.id === answer && !a.selected)) return;
  return voteInPoll(room.id, id, [answer]);
}

export function voteChoices(poll, selected, button, submit) {
  if (poll.ended) return div().child("Poll ended");
  return h_flex().gap(5).flex_wrap().children(poll.answers.map(a =>
    button((selected.has(a.id) ? "✓ " : "") + a.text, cx => {
      if (selected.has(a.id)) selected.delete(a.id);
      else {
        if (poll.maxSelections === 1) selected.clear();
        if (selected.size < poll.maxSelections) selected.add(a.id);
      }
      cx.notify();
    })))
    .when(!!selected.size, el => el.child(button("Submit vote", submit)));
}

export class PollEditor {
  render(room, thread, colors) {
    if (this.poll && (this.poll.room !== room || this.poll.thread !== thread)) this.poll = null;
    const poll = this.poll, input = placeholder => InputState.new({placeholder});
    const button = (id, label, action) => Button.new(id).accessibility_label(label).p(5).cursor_pointer().rounded(5)
      .bg(colors.button).text_color(colors.buttonText).on_click((_, cx) => action(cx)).child(label);
    const field = state => Input.new(state).h(34).px(6).rounded(4).bg(colors.field);
    const form = v_flex().w(320).max_w_full().p(10).gap(6).bg(colors.panel).text_color(colors.text);
    if (poll) {
      form.child(div().font_semibold().child("Create poll"))
        .child(field(poll.question).w_full())
        .child(v_flex().id("poll-options").max_h(220).overflow_y_scrollbar().gap(4)
          .children(poll.answers.map((answer, i) => h_flex().items_center().gap(4)
            .child(field(answer).flex_1()).when(poll.answers.length > 2, el =>
              el.child(button("remove-" + i, "Remove", cx => { poll.answers.splice(i, 1); cx.notify(); }))))))
        .when(poll.answers.length < 20, el => el.child(button("add-answer", "Add option", cx => {
          poll.answers.push(input("Option")); cx.notify();
        })))
        .child(button("disclosure", poll.hidden ? "Poll type: hidden" : "Poll type: open", cx => {
          poll.hidden = !poll.hidden; cx.notify();
        }))
        .child(poll.hidden ? "Results appear when the poll ends." : "Voters see the results after voting.")
        .when(!!poll.error, el => el.child(poll.error))
        .child(h_flex().gap(6)
          .child(button("discard-poll", "Cancel", cx => { this.poll = null; cx.notify(); }))
          .child(button("post-poll", poll.sending ? "Posting…" : "Post poll", cx => {
            if (poll.sending) return;
            poll.sending = true; poll.error = ""; cx.notify();
            cx.spawn(async cx => {
              try {
                const answers = poll.answers.map(answer => answer.value());
                if (thread) await createPoll(room, poll.question.value(), answers, poll.hidden, thread);
                else await createPoll(room, poll.question.value(), answers, poll.hidden);
                if (this.poll === poll) this.poll = null;
              } catch (e) { poll.error = String(e); }
              poll.sending = false; cx.notify();
            });
          })));
    }
    return Popover.new("compose-poll").anchor("bottom_left").open(!!poll)
      .on_open_change((open, cx) => {
        this.poll = open ? {room, thread, question: input("Question"), answers: [input("First option"), input("Second option")], hidden: false} : null;
        cx.notify();
      })
      .trigger(Button.new("poll").cursor_pointer().p(5).accessibility_label(thread ? "Create thread poll" : "Create poll").child("Poll"))
      .content(form);
  }
}
