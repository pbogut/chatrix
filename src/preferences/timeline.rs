use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

/// Element stores event visibility as "hide" flags, and chat effects as "show".
/// An absent value inherits the next level.
#[derive(Clone, Copy, Default, Deserialize, PartialEq, Serialize)]
#[serde(default, rename_all = "camelCase")]
pub struct TimelineVisibility {
    pub show_chat_effects: Option<bool>,
    pub hide_redactions: Option<bool>,
    pub hide_join_leaves: Option<bool>,
    pub hide_displayname_changes: Option<bool>,
    pub hide_avatar_changes: Option<bool>,
    pub hide_read_receipts: Option<bool>,
}

impl TimelineVisibility {
    pub fn set(&mut self, key: &str, value: Option<bool>) -> anyhow::Result<()> {
        let field = match key {
            "showChatEffects" => &mut self.show_chat_effects,
            "hideRedactions" => &mut self.hide_redactions,
            "hideJoinLeaves" => &mut self.hide_join_leaves,
            "hideDisplaynameChanges" => &mut self.hide_displayname_changes,
            "hideAvatarChanges" => &mut self.hide_avatar_changes,
            "hideReadReceipts" => &mut self.hide_read_receipts,
            _ => anyhow::bail!("unknown timeline setting"),
        };
        *field = value;
        Ok(())
    }

    pub fn from_content(content: &Map<String, Value>) -> Self {
        let boolean = |key| content.get(key).and_then(Value::as_bool);
        Self {
            show_chat_effects: boolean("showChatEffects"),
            hide_redactions: boolean("hideRedactions"),
            hide_join_leaves: boolean("hideJoinLeaves"),
            hide_displayname_changes: boolean("hideDisplaynameChanges"),
            hide_avatar_changes: boolean("hideAvatarChanges"),
            hide_read_receipts: boolean("hideReadReceipts"),
        }
    }

    pub fn or(self, lower: Self) -> Self {
        Self {
            show_chat_effects: self.show_chat_effects.or(lower.show_chat_effects),
            hide_redactions: self.hide_redactions.or(lower.hide_redactions),
            hide_join_leaves: self.hide_join_leaves.or(lower.hide_join_leaves),
            hide_displayname_changes: self
                .hide_displayname_changes
                .or(lower.hide_displayname_changes),
            hide_avatar_changes: self.hide_avatar_changes.or(lower.hide_avatar_changes),
            hide_read_receipts: self.hide_read_receipts.or(lower.hide_read_receipts),
        }
    }
}
