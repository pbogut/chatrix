import { div, svg } from "gpui-kit";
import { Button, h_flex, v_flex } from "gpui-base";

export function pollStatus(poll, t) {
  const count = poll.voteCount;
  if (poll.ended) return t(count === 1 ? "Final result based on 1 vote" : "Final result based on {count} votes", {count});
  if (count == null) return t("Results will be visible when the poll is ended");
  if (!count) return t("No votes cast");
  if (poll.answers.some(a => a.selected)) return t(count === 1 ? "Based on 1 vote" : "Based on {count} votes", {count});
  return t(count === 1 ? "1 vote cast. Vote to see the results" : "{count} votes cast. Vote to see the results", {count});
}

export function pollCard(row, canVote, {colors, fontDelta}, t, {winnersOnly = false} = {}) {
  const poll = row.poll;
  const status = pollStatus(poll, t);
  const highest = Math.max(...poll.answers.map(a => a.votes ?? 0));
  const icon = poll.ended ? "poll-ended" : "poll";
  const answers = v_flex().gap(winnersOnly ? 8 : 16).max_w(550);
  for (const [i, answer] of poll.answers.entries()) {
    const winner = poll.ended && highest > 0 && answer.votes === highest;
    if (winnersOnly && !winner) continue;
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
    answers.child(option.flex_col().w_full().px(12).py(6).gap(8).rounded(8).border(1).border_color(colors.selected)
      .child(h_flex().w_full().pl(2).items_center().gap(8).min_h(24)
        .child(h_flex().flex_none().w(16).h(16).rounded(8).border(1).border_color(checked ? color : colors.muted)
          .when(checked, el => el.bg(color).text_color(colors.background).items_center().justify_center()
            .child(div().text_size(12).line_height("14px").child("✓"))))
        .child(div().min_w(0).flex_1().child(answer.text))
        .when(!!votes, el => el.child(h_flex().flex_none().gap(4).items_center().text_color(colors.muted).text_size(12 + fontDelta)
          .when(winner, el => el.child(svg("shipped/icons/trophy.svg").w(12).h(12).text_color(color)))
          .child(votes))))
      .child(div().w_full().h(8).rounded(8).bg(colors.eventCard)
        .when(percent > 0, el => el.child(div().w(percent + "%").h(8).rounded(8).bg(color)))));
  }
  return v_flex().mt(winnersOnly ? 0 : 8).gap(8).text_size(15 + fontDelta).min_w(0)
    .child(h_flex().gap(12).items_center().font_semibold().line_height(`${24 + fontDelta}px`)
      .child(svg(`shipped/icons/${icon}.svg`).w(20).h(20).flex_none())
      .child(div().min_w(0).child(row.body))
      .when(row.edited, el => el.child(div().text_size(12 + fontDelta).text_color(colors.muted).child(t("(edited)")))))
    .when(!winnersOnly || highest > 0, el => el.child(answers))
    .child(div().role("status").accessibility_label(status).text_color(colors.muted).text_size(12 + fontDelta).child(status));
}
