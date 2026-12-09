//! Document annotations for atomic inline objects. Coordinates are always source bytes.
use std::ops::Range;

use gpui::{Context, EntityInputHandler as _, SharedString, Window};
use unicode_segmentation::UnicodeSegmentation as _;

use super::{InputBaseState, InputModeKind, undo_manager::EditIntent};

/// An application-defined reference rendered as one inline editing unit. The
/// ID names the referenced resource; the same ID may occur more than once.
#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct InlineToken {
    id: SharedString,
    text: SharedString,
    label: SharedString,
}

impl InlineToken {
    pub fn new(id: impl Into<SharedString>, text: impl Into<SharedString>) -> Self {
        let text = text.into();
        Self {
            id: id.into(),
            label: text.clone(),
            text,
        }
    }
    pub fn with_label(mut self, label: impl Into<SharedString>) -> Self {
        self.label = label.into();
        self
    }
    pub fn id(&self) -> &SharedString {
        &self.id
    }
    pub fn text(&self) -> &SharedString {
        &self.text
    }
    pub fn label(&self) -> &SharedString {
        &self.label
    }

    fn validate(&self) -> Result<(), InlineTokenError> {
        if self.id.trim().is_empty()
            || [&self.text, &self.label].iter().any(|s| {
                s.is_empty()
                    || s.chars()
                        .any(|c| c.is_control() || matches!(c, '\u{2028}' | '\u{2029}'))
            })
        {
            return Err(InlineTokenError::InvalidToken);
        }
        Ok(())
    }
}

/// A token and its current half-open UTF-8 byte range.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct InlineTokenSpan {
    range: Range<usize>,
    token: InlineToken,
}
impl InlineTokenSpan {
    pub fn range(&self) -> Range<usize> {
        self.range.clone()
    }
    pub fn token(&self) -> &InlineToken {
        &self.token
    }
    fn shifted(&self, delta: isize) -> Self {
        Self {
            range: self
                .range
                .start
                .checked_add_signed(delta)
                .expect("valid token start")
                ..self
                    .range
                    .end
                    .checked_add_signed(delta)
                    .expect("valid token end"),
            token: self.token.clone(),
        }
    }
}

/// An owned, coherent text-and-token snapshot: what `content()` returns and
/// what `set_value` accepts. Plain text converts into content without tokens,
/// and every token is validated against the text as it is attached, so a
/// content value is always consistent.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct InputContent {
    text: SharedString,
    tokens: Vec<InlineTokenSpan>,
}
impl InputContent {
    pub fn new(text: impl Into<SharedString>) -> Self {
        Self {
            text: text.into(),
            tokens: vec![],
        }
    }
    /// Attach a token to a half-open UTF-8 byte range of the text. The range
    /// must be nonempty, sit on grapheme boundaries, contain exactly the
    /// token's text and not overlap another token.
    pub fn with_token(
        mut self,
        range: Range<usize>,
        token: InlineToken,
    ) -> Result<Self, InlineTokenError> {
        token.validate()?;
        validate_range(&self.text, &range)?;
        if range.is_empty() {
            return Err(InlineTokenError::InvalidRange);
        }
        if &self.text[range.clone()] != token.text.as_ref() {
            return Err(InlineTokenError::TextMismatch);
        }
        let ix = self
            .tokens
            .partition_point(|span| span.range.end <= range.start);
        if self
            .tokens
            .get(ix)
            .is_some_and(|span| span.range.start < range.end)
        {
            return Err(InlineTokenError::OverlappingTokens);
        }
        self.tokens.insert(ix, InlineTokenSpan { range, token });
        Ok(self)
    }
    pub fn text(&self) -> &SharedString {
        &self.text
    }
    pub fn tokens(&self) -> &[InlineTokenSpan] {
        &self.tokens
    }
}

macro_rules! content_from_text {
    ($($text:ty),* $(,)?) => {
        $(impl From<$text> for InputContent {
            fn from(text: $text) -> Self {
                Self::new(text)
            }
        })*
    };
}
// Every text type `set_value` accepted before it took content.
content_from_text!(
    &str,
    &mut str,
    &String,
    String,
    char,
    Box<str>,
    std::sync::Arc<str>,
    &std::sync::Arc<str>,
    std::borrow::Cow<'_, str>,
    &SharedString,
    SharedString,
);

/// A rejected token operation never partially changes the document.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum InlineTokenError {
    InvalidRange,
    InvalidBoundary,
    InvalidToken,
    OverlappingTokens,
    OverlappingEdits,
    TextMismatch,
    UnsupportedMode,
    ValidationRejected,
    CompositionActive,
}

impl std::error::Error for InlineTokenError {}
impl std::fmt::Display for InlineTokenError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Self::InvalidRange => "token range is outside the document or empty",
            Self::InvalidBoundary => "token range splits a Unicode grapheme",
            Self::InvalidToken => {
                "token requires a nonempty ID, text and label without control characters"
            }
            Self::OverlappingTokens => "token ranges overlap",
            Self::OverlappingEdits => "input edits must be disjoint",
            Self::TextMismatch => "token text does not match its range or input normalization",
            Self::UnsupportedMode => "tokens are not supported by this input mode",
            Self::ValidationRejected => "input validation rejected the content",
            Self::CompositionActive => "finish the active IME composition before editing tokens",
        })
    }
}

fn validate_range(text: &str, range: &Range<usize>) -> Result<(), InlineTokenError> {
    if range.start > range.end || range.end > text.len() {
        return Err(InlineTokenError::InvalidRange);
    }
    let boundary =
        |offset| offset == text.len() || text.grapheme_indices(true).any(|(ix, _)| ix == offset);
    if !boundary(range.start) || !boundary(range.end) {
        return Err(InlineTokenError::InvalidBoundary);
    }
    Ok(())
}

#[derive(Default)]
pub(super) struct InlineTokenStore {
    spans: Vec<InlineTokenSpan>,
}

/// Only affected records are retained in history. Ranges are relative to the edit start.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct TokenDelta {
    removed: Vec<InlineTokenSpan>,
    inserted: Vec<InlineTokenSpan>,
}

impl InlineTokenStore {
    fn replace(
        &mut self,
        range: &Range<usize>,
        new_len: usize,
        inserted: &[InlineTokenSpan],
    ) -> Option<Box<TokenDelta>> {
        let mut removed = Vec::new();
        let shift = new_len as isize - range.len() as isize;
        self.spans.retain_mut(|span| {
            if span.range.start < range.end && range.start < span.range.end {
                removed.push(span.shifted(-(range.start as isize)));
                false
            } else {
                if span.range.start >= range.end {
                    *span = span.shifted(shift);
                }
                true
            }
        });
        self.spans
            .extend(inserted.iter().map(|s| s.shifted(range.start as isize)));
        if !inserted.is_empty() {
            self.spans.sort_by_key(|s| s.range.start);
        }
        (!removed.is_empty() || !inserted.is_empty()).then(|| {
            Box::new(TokenDelta {
                removed,
                inserted: inserted.to_vec(),
            })
        })
    }
}

impl<M: InputModeKind> InputBaseState<M> {
    pub(super) fn token_spans(&self) -> &[InlineTokenSpan] {
        self.inline_tokens
            .as_ref()
            .map_or(&[], |store| &store.spans)
    }
    pub(super) fn token_boundary(&self, offset: usize, bias: sum_tree::Bias) -> usize {
        let spans = self.token_spans();
        let ix = spans.partition_point(|s| s.range.end <= offset);
        if let Some(span) = spans.get(ix).filter(|s| s.range.start < offset) {
            if bias == sum_tree::Bias::Left {
                span.range.start
            } else {
                span.range.end
            }
        } else {
            offset
        }
    }
    pub(super) fn normalize_token_range(&self, range: Range<usize>) -> Range<usize> {
        if self.replaying_history {
            return range;
        }
        if range.is_empty() {
            let offset = self.token_boundary(range.start, sum_tree::Bias::Right);
            offset..offset
        } else {
            self.token_boundary(range.start, sum_tree::Bias::Left)
                ..self.token_boundary(range.end, sum_tree::Bias::Right)
        }
    }
    pub(super) fn edit_tokens(
        &mut self,
        range: &Range<usize>,
        new_len: usize,
    ) -> Option<Box<TokenDelta>> {
        if self.replaying_history {
            return None;
        }
        let inserted = self.pending_token.take().map(|token| InlineTokenSpan {
            range: 0..new_len,
            token,
        });
        if inserted.is_some() && self.inline_tokens.is_none() {
            self.inline_tokens = Some(Box::default());
        }
        self.inline_tokens
            .as_mut()?
            .replace(range, new_len, inserted.as_slice())
    }
    pub(super) fn replay_tokens(
        &mut self,
        range: &Range<usize>,
        new_len: usize,
        delta: Option<&TokenDelta>,
        undo: bool,
    ) {
        let inserted = delta
            .map(|d| {
                if undo {
                    &d.removed[..]
                } else {
                    &d.inserted[..]
                }
            })
            .unwrap_or_default();
        if !inserted.is_empty() && self.inline_tokens.is_none() {
            self.inline_tokens = Some(Box::default());
        }
        if let Some(store) = self.inline_tokens.as_mut() {
            store.replace(range, new_len, inserted);
        }
    }
    fn check_token_mode(&self) -> Result<(), InlineTokenError> {
        if self.ime_marked_range.is_some() {
            return Err(InlineTokenError::CompositionActive);
        }
        if M::CODE_EDITOR || self.masked || self.token_is_secret() || !self.mask_pattern.is_none() {
            return Err(InlineTokenError::UnsupportedMode);
        }
        Ok(())
    }
    fn replace_token(
        &mut self,
        range: Range<usize>,
        token: InlineToken,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Result<(), InlineTokenError> {
        self.check_token_mode()?;
        token.validate()?;
        let text = self.text.to_string();
        validate_range(&text, &range)?;
        let range = self.normalize_token_range(range);
        let mut next = text;
        next.replace_range(range.clone(), &token.text);
        validate_range(&next, &(range.start..range.start + token.text.len()))?;
        if self.normalize_input(&next) != next {
            return Err(InlineTokenError::TextMismatch);
        }
        if !self.is_valid_input(&next, cx) {
            return Err(InlineTokenError::ValidationRejected);
        }
        if self
            .token_spans()
            .iter()
            .any(|s| s.range == range && s.token == token)
        {
            return Ok(());
        }
        let new_text = token.text.clone();
        self.pending_token = Some(token);
        self.undo_manager.break_transaction_coalescing();
        self.undo_manager.set_pending_intent(EditIntent::Atomic);
        let range_utf16 = self.range_to_utf16(&range);
        self.validated_token_edit = true;
        self.with_edits_allowed(|state| {
            state.replace_text_in_range(Some(range_utf16), &new_text, window, cx)
        });
        self.validated_token_edit = false;
        self.pending_token = None;
        Ok(())
    }
    /// Adopt the tokens of content whose text was just installed by
    /// `set_value`. Tokens are dropped when this mode cannot show them or when
    /// normalization changed the text, since their ranges would no longer
    /// describe it.
    pub(super) fn install_tokens(&mut self, content: InputContent) {
        let supported = !M::CODE_EDITOR && self.mask_pattern.is_none();
        let text_kept = self.text == content.text.as_ref();
        self.inline_tokens = (supported && text_kept && !content.tokens.is_empty()).then(|| {
            Box::new(InlineTokenStore {
                spans: content.tokens,
            })
        });
    }
}

macro_rules! token_api {
    ($mode:ty) => {
        impl InputBaseState<$mode> {
            /// Apply disjoint source edits as one undo step. Coordinates refer
            /// to the original text; the final selection refers to the result.
            /// Edits may replace whole tokens but must not split them.
            pub fn apply_edits(
                &mut self,
                edits: &[(Range<usize>, String)],
                selection: Range<usize>,
                window: &mut Window,
                cx: &mut Context<Self>,
            ) -> Result<(), InlineTokenError> {
                self.check_token_mode()?;
                if !self.is_editable() || edits.is_empty() {
                    return Ok(());
                }
                let mut edits = edits.to_vec();
                edits.sort_by_key(|(range, _)| range.start);
                let mut next = self.text.to_string();
                for (range, _) in &edits {
                    validate_range(&next, range)?;
                    if self.normalize_token_range(range.clone()) != *range {
                        return Err(InlineTokenError::InvalidBoundary);
                    }
                }
                if edits.windows(2).any(|pair| {
                    pair[0].0.end > pair[1].0.start || pair[0].0.start == pair[1].0.start
                }) {
                    return Err(InlineTokenError::OverlappingEdits);
                }
                for (range, text) in edits.iter().rev() {
                    next.replace_range(range.clone(), text);
                }
                validate_range(&next, &selection)?;
                if self.normalize_input(&next) != next {
                    return Err(InlineTokenError::TextMismatch);
                }
                if !self.is_valid_input(&next, cx) {
                    return Err(InlineTokenError::ValidationRejected);
                }
                let before = self.selections.iter().copied().collect();
                self.undo_manager.break_transaction_coalescing();
                self.undo_manager.begin_transaction();
                self.replace_text_in_ranges(&edits, window, cx);
                self.selections.remove_all_but_active();
                let selection = self.normalize_token_range(selection);
                self.set_selection(selection.start, selection.end);
                let after = self.selections.iter().copied().collect();
                self.undo_manager.record_selections(before, after);
                self.undo_manager.commit_transaction();
                self.scroll_to(self.cursor(), None, cx);
                cx.notify();
                Ok(())
            }
            /// Add delimiters around the selection without replacing its tokens.
            /// With `toggle`, matching surrounding delimiters are removed instead.
            /// Keeps the inner text selected and records one undo transaction.
            /// An expanded range retains the original selection for undo and,
            /// with equal delimiters, preserves an empty caret within the word.
            pub fn surround_selection(
                &mut self,
                prefix: &str,
                suffix: &str,
                toggle: bool,
                expanded: Option<Range<usize>>,
                window: &mut Window,
                cx: &mut Context<Self>,
            ) -> Result<(), InlineTokenError> {
                self.check_token_mode()?;
                if !self.is_editable() || (prefix.is_empty() && suffix.is_empty()) {
                    return Ok(());
                }
                let original_range = self.selected_range();
                let restore_caret =
                    expanded.is_some() && original_range.is_empty() && prefix == suffix;
                let range = expanded.unwrap_or_else(|| original_range.clone());
                validate_range(&self.text.to_string(), &range)?;
                let range = self.normalize_token_range(range);
                let mut next = self.text.to_string();
                let remove = toggle
                    && !prefix.is_empty()
                    && !suffix.is_empty()
                    && next[..range.start].ends_with(prefix)
                    && next[range.end..].starts_with(suffix);
                let mut selected = if remove {
                    next.replace_range(range.end..range.end + suffix.len(), "");
                    next.replace_range(range.start - prefix.len()..range.start, "");
                    range.start - prefix.len()..range.end - prefix.len()
                } else {
                    next.insert_str(range.end, suffix);
                    next.insert_str(range.start, prefix);
                    range.start + prefix.len()..range.end + prefix.len()
                };
                if restore_caret {
                    let caret = selected.start
                        + original_range
                            .start
                            .saturating_sub(range.start)
                            .min(range.len());
                    selected = caret..caret;
                }
                if self.normalize_input(&next) != next {
                    return Err(InlineTokenError::TextMismatch);
                }
                if !self.is_valid_input(&next, cx) {
                    return Err(InlineTokenError::ValidationRejected);
                }
                let edits = if remove {
                    vec![
                        (range.end..range.end + suffix.len(), String::new()),
                        (range.start - prefix.len()..range.start, String::new()),
                    ]
                } else if range.is_empty() {
                    vec![(range.clone(), format!("{prefix}{suffix}"))]
                } else {
                    vec![
                        (range.end..range.end, suffix.into()),
                        (range.start..range.start, prefix.into()),
                    ]
                };
                let before = self.selections.iter().copied().collect();
                self.undo_manager.break_transaction_coalescing();
                self.undo_manager.begin_transaction();
                self.replace_text_in_ranges(&edits, window, cx);
                self.selections.remove_all_but_active();
                self.set_selection(selected.start, selected.end);
                let after = self.selections.iter().copied().collect();
                self.undo_manager.record_selections(before, after);
                self.undo_manager.commit_transaction();
                self.scroll_to(self.cursor(), None, cx);
                cx.notify();
                Ok(())
            }
            /// Prefix each line in the selection, with optional text before and after.
            /// Keeps the resulting block selected and preserves existing tokens.
            pub fn prefix_selected_lines(
                &mut self,
                prefix: &str,
                before: &str,
                after: &str,
                window: &mut Window,
                cx: &mut Context<Self>,
            ) -> Result<(), InlineTokenError> {
                self.check_token_mode()?;
                if !self.is_editable() {
                    return Ok(());
                }
                let range = self.normalize_token_range(self.selected_range());
                let text = self.text.to_string();
                let mut edits = vec![(range.start..range.start, format!("{before}{prefix}"))];
                for (offset, _) in text[range.clone()].match_indices('\n') {
                    let at = range.start + offset + 1;
                    edits.push((at..at, prefix.to_owned()));
                }
                if edits.last().unwrap().0.start == range.end {
                    edits.last_mut().unwrap().1.push_str(after);
                } else {
                    edits.push((range.end..range.end, after.to_owned()));
                }
                let added: usize = edits.iter().map(|(_, text)| text.len()).sum();
                if added == 0 {
                    return Ok(());
                }
                let mut next = text;
                for (range, text) in edits.iter().rev() {
                    next.insert_str(range.start, text);
                }
                if self.normalize_input(&next) != next {
                    return Err(InlineTokenError::TextMismatch);
                }
                if !self.is_valid_input(&next, cx) {
                    return Err(InlineTokenError::ValidationRejected);
                }
                let original = self.selections.iter().copied().collect();
                self.undo_manager.break_transaction_coalescing();
                self.undo_manager.begin_transaction();
                self.replace_text_in_ranges(&edits, window, cx);
                self.selections.remove_all_but_active();
                self.set_selection(range.start, range.end + added);
                let selected = self.selections.iter().copied().collect();
                self.undo_manager.record_selections(original, selected);
                self.undo_manager.commit_transaction();
                self.scroll_to(self.cursor(), None, cx);
                cx.notify();
                Ok(())
            }
            /// Replace the selection with an atomic token; no delimiter is added.
            pub fn replace_with_token(
                &mut self,
                token: InlineToken,
                window: &mut Window,
                cx: &mut Context<Self>,
            ) -> Result<(), InlineTokenError> {
                self.replace_token(self.selected_range(), token, window, cx)
            }
            /// Replace a UTF-8 byte range, expanding overlaps to whole tokens.
            pub fn replace_range_with_token(
                &mut self,
                range: Range<usize>,
                token: InlineToken,
                window: &mut Window,
                cx: &mut Context<Self>,
            ) -> Result<(), InlineTokenError> {
                self.replace_token(range, token, window, cx)
            }
            pub fn tokens(&self) -> &[InlineTokenSpan] {
                self.token_spans()
            }
            /// The text with its tokens, as `set_value` accepts it.
            pub fn content(&self) -> InputContent {
                InputContent {
                    text: self.value(),
                    tokens: self.token_spans().to_vec(),
                }
            }
        }
    };
}
token_api!(super::InputMode);
token_api!(super::TextareaMode);
