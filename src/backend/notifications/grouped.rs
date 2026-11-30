use std::collections::BTreeSet;

use matrix_sdk::ruma::push::{NewPatternedPushRule, PatternedPushRule};
use serde::Serialize;

use super::*;

const PEOPLE: &[&str] = &[
    ".m.rule.room_one_to_one",
    ".m.rule.encrypted_room_one_to_one",
];
const ROOMS: &[&str] = &[".m.rule.message", ".m.rule.encrypted"];
const USERS: &[&str] = &[
    ".m.rule.is_user_mention",
    ".m.rule.contains_user_name",
    ".m.rule.contains_display_name",
];
const AT_ROOM: &[&str] = &[".m.rule.is_room_mention", ".m.rule.roomnotif"];
const MEMBER: &str = ".m.rule.member_event";
const UPGRADE: &str = ".m.rule.tombstone";
const INVITE: &str = ".m.rule.invite_for_me";
const NOTICE: &str = ".m.rule.suppress_notices";
const CALL: &str = ".m.rule.call";
const MASTER: &str = ".m.rule.master";

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Settings {
    account: bool,
    rooms: bool,
    people: bool,
    people_sound: Option<String>,
    mention_sound: Option<String>,
    call_sound: Option<String>,
    invites: bool,
    activity: bool,
    notices: bool,
    user_mentions: bool,
    room_mentions: bool,
    keyword_mentions: bool,
    words: BTreeSet<String>,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            account: true,
            rooms: true,
            people: true,
            people_sound: Some("default".into()),
            mention_sound: Some("default".into()),
            call_sound: Some("ring".into()),
            invites: true,
            activity: false,
            notices: true,
            user_mentions: true,
            room_mentions: true,
            keyword_mentions: true,
            words: Default::default(),
        }
    }
}

fn keywords(rules: &Ruleset) -> impl Iterator<Item = &PatternedPushRule> {
    rules
        .content
        .iter()
        .filter(|r| !r.default && !r.rule_id.starts_with('.'))
}

fn active_rules<'a>(rules: &'a Ruleset, ids: &[&str]) -> Vec<AnyPushRuleRef<'a>> {
    ids.iter()
        .filter_map(|id| default_rule(rules, id).map(|(_, rule)| rule))
        .filter(|r| r.enabled() && r.triggers_notification())
        .collect()
}

fn first_sound(rules: &[AnyPushRuleRef<'_>]) -> Option<String> {
    rules
        .iter()
        .find_map(|r| r.triggers_sound().map(ToString::to_string))
}

impl Settings {
    fn read(rules: &Ruleset) -> Self {
        let people = active_rules(rules, PEOPLE);
        let users = active_rules(rules, USERS);
        let words: BTreeSet<_> = keywords(rules).map(|r| r.pattern.clone()).collect();
        let keyword_rules: Vec<_> = keywords(rules)
            .map(AnyPushRuleRef::Content)
            .filter(|r| r.enabled() && r.triggers_notification())
            .collect();
        Self {
            account: !rules.override_.get(MASTER).is_some_and(|r| r.enabled),
            rooms: !active_rules(rules, ROOMS).is_empty(),
            people: !people.is_empty(),
            people_sound: first_sound(&people),
            mention_sound: first_sound(&users).or_else(|| first_sound(&keyword_rules)),
            call_sound: first_sound(&active_rules(rules, &[CALL])),
            invites: !active_rules(rules, &[INVITE]).is_empty(),
            activity: !active_rules(rules, &[MEMBER, UPGRADE]).is_empty(),
            notices: !rules
                .override_
                .get(NOTICE)
                .is_some_and(|r| r.enabled && silent(&r.actions)),
            user_mentions: !users.is_empty(),
            room_mentions: !active_rules(rules, AT_ROOM).is_empty(),
            keyword_mentions: words.is_empty() || !keyword_rules.is_empty(),
            words,
        }
    }

    fn edit(&mut self, key: &str, value: &str) -> Result<()> {
        match key {
            "proceed" => (),
            "reset" => *self = Self::default(),
            "level" => {
                ensure!(
                    matches!(value, "all" | "people" | "mentions"),
                    "unknown default notification level"
                );
                self.rooms = value == "all";
                self.people = value != "mentions";
                if !self.people {
                    self.people_sound = None;
                }
            }
            "account" => self.account = value.parse()?,
            "peopleSound" => self.people_sound = value.parse::<bool>()?.then(|| "default".into()),
            "mentionSound" => self.mention_sound = value.parse::<bool>()?.then(|| "default".into()),
            "callSound" => self.call_sound = value.parse::<bool>()?.then(|| "ring".into()),
            "invites" => self.invites = value.parse()?,
            "activity" => self.activity = value.parse()?,
            "notices" => self.notices = value.parse()?,
            "roomMentions" => self.room_mentions = value.parse()?,
            "userMentions" => self.user_mentions = value.parse()?,
            "keywordMentions" => self.keyword_mentions = value.parse()?,
            "add" => {
                ensure!(!value.trim().is_empty(), "enter a keyword");
                self.words.insert(value.trim().into());
            }
            "remove" => {
                self.words.remove(value);
            }
            _ => bail!("unknown grouped notification setting"),
        }
        Ok(())
    }

    fn changes(&self, rules: &Ruleset) -> Vec<Change> {
        let mut changes = vec![];
        let ordinary = |notify: bool, sound: &Option<String>, highlight: bool| {
            if !notify {
                return vec![];
            }
            let mut actions = vec![Action::Notify];
            if let Some(name) = sound {
                actions.push(Action::SetTweak(Tweak::Sound(name.as_str().into())));
            }
            if highlight {
                actions.push(Action::SetTweak(Tweak::Highlight(true.into())));
            }
            actions
        };
        let mention_actions = ordinary(true, &self.mention_sound, true);
        let groups: &[(&[&str], bool, Option<Vec<Action>>)] = &[
            (&[MASTER], !self.account, None),
            (
                PEOPLE,
                true,
                Some(ordinary(self.people, &self.people_sound, false)),
            ),
            (ROOMS, true, Some(ordinary(self.rooms, &None, false))),
            (
                &[INVITE],
                self.invites,
                Some(ordinary(true, &self.people_sound, false)),
            ),
            (&[NOTICE], !self.notices, Some(vec![])),
            (&[MEMBER], true, Some(ordinary(self.activity, &None, false))),
            (&[UPGRADE], self.activity, Some(Highlight.actions())),
            (&[CALL], true, Some(ordinary(true, &self.call_sound, false))),
            (
                USERS,
                true,
                Some(ordinary(self.user_mentions, &self.mention_sound, true)),
            ),
            (
                AT_ROOM,
                true,
                Some(ordinary(self.room_mentions, &None, false)),
            ),
        ];
        for (ids, enabled, actions) in groups {
            for id in *ids {
                if let Some((kind, rule)) = default_rule(rules, id) {
                    update(&mut changes, kind, rule, *enabled, actions.as_deref());
                }
            }
        }
        let mut additions = self.words.clone();
        for rule in keywords(rules) {
            if self.words.contains(&rule.pattern) {
                additions.remove(&rule.pattern);
                update(
                    &mut changes,
                    RuleKind::Content,
                    AnyPushRuleRef::Content(rule),
                    self.keyword_mentions,
                    Some(&mention_actions),
                );
            } else {
                changes.push(Change::Remove(rule.rule_id.clone()));
            }
        }
        for word in additions {
            changes.push(Change::Add(
                word,
                self.keyword_mentions,
                mention_actions.clone(),
            ));
        }
        changes
    }
}

enum Change {
    Enable(RuleKind, String, bool),
    Actions(RuleKind, String, Vec<Action>),
    Add(String, bool, Vec<Action>),
    Remove(String),
}

// Ignore representation differences: Synapse may omit highlight:false, or
// return [] instead of the legacy dont_notify action.
fn equivalent(left: &[Action], right: &[Action]) -> bool {
    if silent(left) && silent(right) {
        return true;
    }
    let normalize = |actions: &[Action]| {
        let mut values: Vec<_> = actions
            .iter()
            .filter(|a| !matches!(a, Action::SetTweak(Tweak::Highlight(_))) || a.is_highlight())
            .map(|a| {
                if a.is_highlight() {
                    "highlight".to_owned()
                } else {
                    serde_json::to_string(a).expect("valid push action")
                }
            })
            .collect();
        values.sort();
        values
    };
    normalize(left) == normalize(right)
}

fn update(
    changes: &mut Vec<Change>,
    kind: RuleKind,
    rule: AnyPushRuleRef<'_>,
    enabled: bool,
    actions: Option<&[Action]>,
) {
    let id = rule.rule_id();
    if rule.enabled() && !enabled {
        changes.push(Change::Enable(kind.clone(), id.into(), false));
    }
    if let Some(actions) = actions.filter(|a| !equivalent(rule.actions(), a)) {
        changes.push(Change::Actions(kind.clone(), id.into(), actions.to_vec()));
    }
    if !rule.enabled() && enabled {
        changes.push(Change::Enable(kind, id.into(), true));
    }
}

pub(crate) fn grouped_settings(rules: &Ruleset) -> Value {
    let model = Settings::read(rules);
    json!({"settings":model,"pending":!model.changes(rules).is_empty()})
}

pub(in crate::backend) async fn edit_grouped(
    client: &Client,
    key: &str,
    value: &str,
) -> Result<()> {
    let rules = client
        .send(get_pushrules_all::v3::Request::new())
        .await?
        .global;
    let mut model = Settings::read(&rules);
    ensure!(
        matches!(key, "reset" | "proceed") || model.changes(&rules).is_empty(),
        "the account rules changed; review them before proceeding"
    );
    model.edit(key, value)?;
    for change in model.changes(&rules) {
        match change {
            Change::Enable(kind, id, enabled) => {
                client
                    .send(set_pushrule_enabled::v3::Request::new(kind, id, enabled))
                    .await?;
            }
            Change::Actions(kind, id, actions) => {
                client
                    .send(set_pushrule_actions::v3::Request::new(kind, id, actions))
                    .await?;
            }
            Change::Remove(id) => {
                client
                    .send(delete_pushrule::v3::Request::new(RuleKind::Content, id))
                    .await?;
            }
            Change::Add(word, enabled, actions) => {
                let id = if word.starts_with('.')
                    || word.contains(['/', '\\'])
                    || rules.content.contains(word.as_str())
                {
                    matrix_sdk::ruma::TransactionId::new().to_string()
                } else {
                    word.clone()
                };
                client
                    .send(set_pushrule::v3::Request::new(NewPushRule::Content(
                        NewPatternedPushRule::new(id.clone(), word, actions),
                    )))
                    .await?;
                if !enabled {
                    client
                        .send(set_pushrule_enabled::v3::Request::disable(
                            RuleKind::Content,
                            id,
                        ))
                        .await?;
                }
            }
        }
    }
    Ok(())
}
