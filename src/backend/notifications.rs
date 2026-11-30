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
            Action, ConditionalPushRule, EventMatchConditionData, NewConditionalPushRule,
            NewPushRule, NewSimplePushRule, PushCondition, RuleKind, Ruleset, SoundTweakValue,
            Tweak,
        },
    },
};
use serde_json::{Value, json};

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

// Element's plaintext message levels also apply to any poll rules the server offers.
const MESSAGE_RULES: &[&[&str]] = &[
    &[
        ".m.rule.room_one_to_one",
        ".m.rule.poll_start_one_to_one",
        ".org.matrix.msc3930.rule.poll_start_one_to_one",
        ".m.rule.poll_end_one_to_one",
        ".org.matrix.msc3930.rule.poll_end_one_to_one",
    ],
    &[".m.rule.encrypted_room_one_to_one"],
    &[
        ".m.rule.message",
        ".m.rule.poll_start",
        ".org.matrix.msc3930.rule.poll_start",
        ".m.rule.poll_end",
        ".org.matrix.msc3930.rule.poll_end",
    ],
    &[".m.rule.encrypted"],
];

fn message_level(rule: &ConditionalPushRule) -> Option<usize> {
    if !rule.enabled {
        return None;
    }
    if silent(&rule.actions) {
        return Some(0);
    }
    let mut notify = false;
    let mut sound = false;
    for action in &rule.actions {
        match action {
            Action::Notify => notify = true,
            Action::SetTweak(Tweak::Sound(SoundTweakValue::Default)) => sound = true,
            Action::SetTweak(Tweak::Highlight(matrix_sdk::ruma::push::HighlightTweakValue::No)) => {
                ()
            }
            _ => return None,
        }
    }
    notify.then_some(if sound { 2 } else { 1 })
}

pub(crate) fn message_notification_modes(
    rules: &Ruleset,
) -> std::collections::BTreeMap<&str, &str> {
    MESSAGE_RULES
        .iter()
        .filter_map(|group| {
            let main = rules.underride.get(group[0])?;
            let level = group
                .iter()
                .filter_map(|id| rules.underride.get(*id))
                .filter_map(message_level)
                .max();
            let mode = level
                .map(|i| ["Off", "On", "Noisy"][i])
                .unwrap_or(if main.enabled { "Custom" } else { "Disabled" });
            Some((group[0], mode))
        })
        .collect()
}

pub(super) async fn set_message_mode(client: &Client, id: &str, mode: &str) -> Result<()> {
    let group = MESSAGE_RULES
        .iter()
        .find(|g| g[0] == id)
        .ok_or_else(|| anyhow::anyhow!("unknown message notification rule"))?;
    let actions = match mode {
        "Off" => vec![],
        "On" => vec![Action::Notify],
        "Noisy" => vec![
            Action::Notify,
            Action::SetTweak(Tweak::Sound(SoundTweakValue::Default)),
        ],
        _ => bail!("unknown message notification level"),
    };
    let rules = client
        .send(get_pushrules_all::v3::Request::new())
        .await?
        .global;
    ensure!(
        rules.underride.contains(id),
        "rule unavailable on this homeserver"
    );
    for &id in *group {
        let Some(rule) = rules.underride.get(id) else {
            continue;
        };
        client
            .send(set_pushrule_actions::v3::Request::new(
                RuleKind::Underride,
                id.into(),
                actions.clone(),
            ))
            .await?;
        if !rule.enabled {
            client
                .send(set_pushrule_enabled::v3::Request::enable(
                    RuleKind::Underride,
                    id.into(),
                ))
                .await?;
        }
    }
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
