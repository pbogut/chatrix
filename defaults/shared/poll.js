import { div } from "gpui-kit";
import { Button, h_flex, v_flex, InputState, Input, Popover } from "gpui-base";
import { createPoll } from "chatrix";

export function pinnedPoll(row, canVote, {colors, fontDelta}, t) {
  const poll = row.poll;
  const total = poll.total == null ? t("Results hidden until the poll ends") :
    poll.total === 1 ? t("1 vote") : t("{count} votes", {count:poll.total});
  const status = poll.ended ? t("Poll ended") + " · " + total : total;
  return v_flex().gap(6).text_size(14 + fontDelta)
    .children(poll.answers.map((answer, i) => {
      const label = (answer.selected ? "✓ " : "") + answer.text + (answer.votes == null ? "" : ` · ${answer.votes}`);
      const option = canVote && !poll.ended
        ? Button.new("answer-" + i).item_action("vote:" + JSON.stringify([row.id, answer.id]))
          .accessibility_label(label).cursor_pointer().justify_start()
          .hover(b => b.bg(colors.field)).focus(b => b.border_color(colors.accent))
        : div();
      return option.w_full().min_h(34).px(8).py(6).rounded(8).border(1)
        .border_color(answer.selected ? colors.accent : colors.border)
        .child(div().min_w(0).child(label));
    }))
    .child(div().role("status").accessibility_label(status).text_color(colors.muted).text_size(12 + fontDelta).child(status));
}

export function pollResults(poll, colors, fontDelta) {
  const voters = poll.total == null ? "Results hidden until the poll ends" :
    `${poll.total} ${poll.total === 1 ? "voter" : "voters"}`;
  return v_flex().children(poll.answers.map(a =>
    div().text_size(14 + fontDelta).child((a.selected ? "✓ " : "") + a.text + (a.votes == null ? "" : ` · ${a.votes}`))))
    .child(div().text_color(colors.muted).text_size(12 + fontDelta)
      .child(`${poll.ended ? "Poll ended" : "Choose an answer"} · ${voters}`));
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
