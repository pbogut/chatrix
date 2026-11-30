use anyhow::{Result, bail, ensure};
use matrix_sdk::ruma::api::client::push::{
    EmailPusherData, PusherIds, PusherInit, PusherKind, get_pushers,
};
use matrix_sdk::ruma::thirdparty::Medium;
use matrix_sdk::{
    Client,
    ruma::{
        RoomId,
        api::client::push::{
            delete_pushrule, get_pushrules_all, set_pushrule, set_pushrule_actions,
            set_pushrule_enabled,
        },
        push::{
            Action, AnyPushRuleRef, ConditionalPushRule, EventMatchConditionData,
            NewConditionalPushRule, NewPushRule, NewSimplePushRule, PushCondition, RuleKind,
            Ruleset, SoundTweakValue, Tweak,
        },
    },
};
use serde_json::{Value, json};

mod grouped;
pub(super) use grouped::edit_grouped;
pub(crate) use grouped::grouped_settings;
mod keywords;
pub(super) use keywords::edit_keywords;
pub(crate) use keywords::keyword_settings;

pub(super) async fn notification_targets(
    client: &Client,
    change: Option<(String, bool)>,
) -> Result<Value> {
    let account = client.account();
    let (identifiers, response) = tokio::join!(
        account.get_3pids(),
        client.send(get_pushers::v3::Request::new()).into_future()
    );
    let emails: Vec<_> = identifiers?
        .threepids
        .into_iter()
        .filter(|p| p.medium == Medium::Email)
        .map(|p| p.address)
        .collect();
    let mut pushers = response?.pushers;
    if let Some((address, enabled)) = change {
        ensure!(
            emails.contains(&address),
            "this email address is no longer on your account"
        );
        let existing: Vec<_> = pushers
            .iter()
            .filter(|p| matches!(p.kind, PusherKind::Email(_)) && p.ids.pushkey == address)
            .collect();
        if enabled && existing.is_empty() {
            let mut data = EmailPusherData::new();
            data.data.insert("brand".into(), "Chatrix".into());
            let pusher = PusherInit {
                ids: PusherIds::new(address.clone(), "m.email".into()),
                kind: PusherKind::Email(data),
                app_display_name: "Email Notifications".into(),
                device_display_name: address,
                profile_tag: None,
                lang: "en".into(),
            };
            client.pusher().set(pusher.into(), true).await?;
        } else if !enabled {
            for p in existing {
                client.pusher().delete(p.ids.clone()).await?;
            }
        }
        pushers = client.send(get_pushers::v3::Request::new()).await?.pushers;
    }
    let emails: Vec<_> = emails
        .into_iter()
        .map(|address| {
            let enabled = pushers
                .iter()
                .any(|p| matches!(p.kind, PusherKind::Email(_)) && p.ids.pushkey == address);
            json!({"address":address,"enabled":enabled})
        })
        .collect();
    let targets: Vec<_> = pushers
        .iter()
        .map(|p| json!({"app":p.app_display_name,"device":p.device_display_name}))
        .collect();
    Ok(json!({"emails":emails,"targets":targets}))
}

fn silent(actions: &[Action]) -> bool {
    actions.is_empty()
        || matches!(actions, [action] if serde_json::to_value(action).ok().as_ref().and_then(|v| v.as_str()) == Some("dont_notify"))
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Delivery {
    Disabled,
    Suppress,
    Notify,
    Sound,
    Highlight,
    HighlightSound,
    Ring,
}

use Delivery::{Disabled, Highlight, HighlightSound, Notify, Ring, Sound, Suppress};

impl Delivery {
    fn from_actions(actions: &[Action]) -> Option<Self> {
        if silent(actions) {
            return Some(Suppress);
        }
        let mut notify = false;
        let mut sound = None;
        let mut highlight = false;
        for action in actions {
            match action {
                Action::Notify => notify = true,
                Action::SetTweak(Tweak::Sound(value)) => sound = Some(value.as_str()),
                Action::SetTweak(Tweak::Highlight(_)) => highlight = action.is_highlight(),
                _ => return None,
            }
        }
        match (notify, sound, highlight) {
            (true, None, false) => Some(Notify),
            (true, None, true) => Some(Highlight),
            (true, Some("default"), false) => Some(Sound),
            (true, Some("default"), true) => Some(HighlightSound),
            (true, Some("ring"), false) => Some(Ring),
            _ => None,
        }
    }

    fn actions(self) -> Vec<Action> {
        if matches!(self, Disabled | Suppress) {
            return vec![];
        }
        let mut actions = vec![Action::Notify];
        if matches!(self, Sound | HighlightSound | Ring) {
            let value = if self == Ring {
                "ring".into()
            } else {
                SoundTweakValue::Default
            };
            actions.push(Action::SetTweak(Tweak::Sound(value)));
        }
        if matches!(self, Highlight | HighlightSound) {
            actions.push(Action::SetTweak(Tweak::Highlight(true.into())));
        }
        actions
    }
}

const LEVELS: [&str; 3] = ["Off", "On", "Noisy"];
// Each row gives the server rule IDs that change together and the actions for each level.
const MESSAGE_RULES: &[(&[&str], [Delivery; 3])] = &[
    (
        &[
            ".m.rule.room_one_to_one",
            ".m.rule.poll_start_one_to_one",
            ".org.matrix.msc3930.rule.poll_start_one_to_one",
            ".m.rule.poll_end_one_to_one",
            ".org.matrix.msc3930.rule.poll_end_one_to_one",
        ],
        [Suppress, Notify, Sound],
    ),
    (
        &[".m.rule.encrypted_room_one_to_one"],
        [Suppress, Notify, Sound],
    ),
    (
        &[
            ".m.rule.message",
            ".m.rule.poll_start",
            ".org.matrix.msc3930.rule.poll_start",
            ".m.rule.poll_end",
            ".org.matrix.msc3930.rule.poll_end",
        ],
        [Suppress, Notify, Sound],
    ),
    (&[".m.rule.encrypted"], [Suppress, Notify, Sound]),
    (
        &[".m.rule.contains_user_name", ".m.rule.is_user_mention"],
        [Disabled, Notify, HighlightSound],
    ),
    (
        &[".m.rule.contains_display_name"],
        [Disabled, Notify, HighlightSound],
    ),
    (
        &[".m.rule.roomnotif", ".m.rule.is_room_mention"],
        [Disabled, Notify, Highlight],
    ),
    (&[".m.rule.invite_for_me"], [Disabled, Notify, Sound]),
    (&[".m.rule.call"], [Disabled, Notify, Ring]),
    (&[".m.rule.suppress_notices"], [Suppress, Disabled, Sound]),
    (&[".m.rule.tombstone"], [Disabled, Notify, Highlight]),
];

fn default_rule<'a>(rules: &'a Ruleset, id: &str) -> Option<(RuleKind, AnyPushRuleRef<'a>)> {
    [RuleKind::Override, RuleKind::Content, RuleKind::Underride]
        .into_iter()
        .find_map(|kind| {
            rules
                .get(kind.clone(), id)
                .filter(|rule| rule.is_server_default())
                .map(|rule| (kind, rule))
        })
}

pub(crate) fn message_notification_modes(
    rules: &Ruleset,
) -> std::collections::BTreeMap<&str, &str> {
    MESSAGE_RULES
        .iter()
        .filter_map(|(ids, levels)| {
            let mut found = ids
                .iter()
                .filter_map(|id| default_rule(rules, id).map(|(_, rule)| rule))
                .peekable();
            let main = *found.peek()?;
            let level = found
                .filter_map(|rule| {
                    let delivery = if rule.enabled() {
                        Delivery::from_actions(rule.actions())?
                    } else {
                        Disabled
                    };
                    levels.iter().position(|d| *d == delivery)
                })
                .max();
            let fallback = if main.enabled() { "Custom" } else { "Disabled" };
            Some((ids[0], level.map(|i| LEVELS[i]).unwrap_or(fallback)))
        })
        .collect()
}

pub(super) async fn set_message_mode(client: &Client, id: &str, mode: &str) -> Result<()> {
    let (ids, levels) = MESSAGE_RULES
        .iter()
        .find(|(ids, _)| ids[0] == id)
        .ok_or_else(|| anyhow::anyhow!("unknown message notification rule"))?;
    let index = LEVELS
        .iter()
        .position(|&name| name == mode)
        .ok_or_else(|| anyhow::anyhow!("unknown notification level"))?;
    let delivery = levels[index];
    let rules = client
        .send(get_pushrules_all::v3::Request::new())
        .await?
        .global;
    let mut changed = false;
    for &id in *ids {
        let Some((kind, rule)) = default_rule(&rules, id) else {
            continue;
        };
        changed = true;
        if delivery != Disabled {
            client
                .send(set_pushrule_actions::v3::Request::new(
                    kind.clone(),
                    id.into(),
                    delivery.actions(),
                ))
                .await?;
        }
        if rule.enabled() != (delivery != Disabled) {
            client
                .send(set_pushrule_enabled::v3::Request::new(
                    kind,
                    id.into(),
                    delivery != Disabled,
                ))
                .await?;
        }
    }
    ensure!(changed, "rule unavailable on this homeserver");
    Ok(())
}

fn mutes_room(rule: &ConditionalPushRule, room: &str) -> bool {
    silent(&rule.actions)
        && matches!(&rule.conditions[..], [PushCondition::EventMatch(c)] if c.key == "room_id" && c.pattern == room)
}

pub(crate) fn room_notification_mode(rules: &Ruleset, room: &str) -> &'static str {
    if rules
        .override_
        .iter()
        .any(|r| r.enabled && mutes_room(r, room))
    {
        return "mute";
    }
    match rules.room.get(room).filter(|r| r.enabled) {
        None => "default",
        Some(r) if silent(&r.actions) => "mentions",
        Some(r) if r.actions.iter().any(|a| a.sound().is_some()) => "all",
        Some(_) => "custom",
    }
}

pub(super) async fn account_enabled(client: &Client, choice: &str) -> Result<bool> {
    let id = ".m.rule.master";
    // The master rule suppresses every notification when it is enabled.
    match choice {
        "read" => {
            let rules = client
                .send(get_pushrules_all::v3::Request::new())
                .await?
                .global;
            let rule = rules
                .override_
                .get(id)
                .ok_or_else(|| anyhow::anyhow!("the homeserver has no master notification rule"))?;
            Ok(!rule.enabled)
        }
        "on" | "off" => {
            client
                .send(set_pushrule_enabled::v3::Request::new(
                    RuleKind::Override,
                    id.into(),
                    choice == "off",
                ))
                .await?;
            Ok(choice == "on")
        }
        _ => bail!("unknown account notification setting"),
    }
}

pub(super) async fn room_mode(
    client: &Client,
    room: &RoomId,
    choice: &str,
) -> Result<&'static str> {
    let rules = client
        .send(get_pushrules_all::v3::Request::new())
        .await?
        .global;
    if choice == "read" {
        return Ok(room_notification_mode(&rules, room.as_str()));
    }
    let mute_rules: Vec<_> = rules
        .override_
        .iter()
        .filter(|r| mutes_room(r, room.as_str()))
        .collect();
    let room_rule = rules.room.get(room.as_str());

    let (kind, replacement, mode) = match choice {
        "default" => (RuleKind::Room, None, "default"),
        "all" | "mentions" => {
            let (mode, actions) = if choice == "all" {
                (
                    "all",
                    vec![
                        Action::Notify,
                        Action::SetTweak(Tweak::Sound(SoundTweakValue::Default)),
                    ],
                )
            } else {
                ("mentions", vec![])
            };
            (
                RuleKind::Room,
                Some(NewPushRule::Room(NewSimplePushRule::new(
                    room.to_owned(),
                    actions,
                ))),
                mode,
            )
        }
        "mute" => {
            let existing = rules.override_.get(room.as_str());
            ensure!(
                existing.is_none() || mute_rules.iter().any(|r| r.rule_id == room.as_str()),
                "a custom notification rule already uses this room ID"
            );
            let condition = PushCondition::EventMatch(EventMatchConditionData::new(
                "room_id".into(),
                room.to_string(),
            ));
            (
                RuleKind::Override,
                Some(NewPushRule::Override(NewConditionalPushRule::new(
                    room.to_string(),
                    vec![condition],
                    vec![],
                ))),
                "mute",
            )
        }
        _ => bail!("unknown room notification setting"),
    };
    // Install the new rule before removing a previous one. A retry can finish
    // either operation without dropping unrelated conditional or keyword rules.
    if let Some(rule) = replacement {
        client.send(set_pushrule::v3::Request::new(rule)).await?;
        if rules
            .get(kind.clone(), room.as_str())
            .is_some_and(|r| !r.enabled())
        {
            client
                .send(set_pushrule_enabled::v3::Request::enable(
                    kind,
                    room.to_string(),
                ))
                .await?;
        }
    }
    for rule in mute_rules {
        if choice != "mute" || rule.rule_id != room.as_str() {
            client
                .send(delete_pushrule::v3::Request::new(
                    RuleKind::Override,
                    rule.rule_id.clone(),
                ))
                .await?;
        }
    }
    if room_rule.is_some() && matches!(choice, "mute" | "default") {
        client
            .send(delete_pushrule::v3::Request::new(
                RuleKind::Room,
                room.to_string(),
            ))
            .await?;
    }
    Ok(mode)
}
