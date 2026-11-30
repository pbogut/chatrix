use anyhow::{Result, bail, ensure};
use matrix_sdk::{
    Client,
    ruma::{
        RoomId,
        api::client::push::{
            delete_pushrule, get_pushrules_all, set_pushrule, set_pushrule_enabled,
        },
        push::{
            Action, ConditionalPushRule, EventMatchConditionData, NewConditionalPushRule,
            NewPushRule, NewSimplePushRule, PushCondition, RuleKind, Ruleset, SoundTweakValue,
            Tweak,
        },
    },
};

fn silent(actions: &[Action]) -> bool {
    actions.is_empty()
        || matches!(actions, [action] if serde_json::to_value(action).ok().as_ref().and_then(|v| v.as_str()) == Some("dont_notify"))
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
