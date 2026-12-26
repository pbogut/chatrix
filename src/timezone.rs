use crate::desktop::Language;
use chrono::{DateTime, Datelike, Local, NaiveDateTime, Offset, Utc};
use chrono_tz::Tz;
use serde_json::{Value, json};

fn local_time(time: DateTime<Utc>, zone: Option<Tz>) -> Option<NaiveDateTime> {
    let offset = match zone {
        Some(zone) => time.with_timezone(&zone).offset().fix(),
        None => *time.with_timezone(&Local).offset(),
    };
    time.naive_utc().checked_add_offset(offset)
}

pub fn date(millis: u64, zone: Option<Tz>) -> Option<chrono::NaiveDate> {
    let time = DateTime::from_timestamp_millis(millis.try_into().ok()?)?;
    Some(local_time(time, zone)?.date())
}

const PL_WEEKDAYS: [&str; 7] = ["pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz."];
const PL_MONTHS: [&str; 12] = [
    "sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru",
];

// People uses the clock only for requests received today.
pub fn request_time(
    millis: i64,
    now: DateTime<Utc>,
    zone: Option<Tz>,
    language: Language,
) -> Option<String> {
    let time = local_time(DateTime::from_timestamp_millis(millis)?, zone)?;
    let today = local_time(now, zone)?.date();
    if time.date() == today {
        return Some(time.format("%H:%M").to_string());
    }
    let mut date = match language {
        Language::En => time.format("%b %-d").to_string(),
        Language::Pl => format!("{} {}", PL_MONTHS[time.month0() as usize], time.day()),
    };
    if time.year() != today.year() {
        date.push_str(&format!(", {}", time.year()));
    }
    Some(date)
}

// Element's Sessions tab uses a 24-hour clock even in 12-hour timelines.
pub fn session_activity(
    millis: i64,
    now: DateTime<Utc>,
    zone: Option<Tz>,
    language: Language,
) -> Option<Value> {
    let instant = DateTime::from_timestamp_millis(millis)?;
    let time = local_time(instant, zone)?;
    let today = local_time(now, zone)?.date();
    let clock = time.format("%H:%M");
    if time.date() == today {
        let text = clock.to_string();
        return Some(json!({"summary":text, "detail":text}));
    }
    let age = now - instant;
    let same_year = time.year() == today.year();
    let (recent, mut date, full) = match language {
        Language::En => {
            let pattern = if same_year {
                "%a %-d %b, %H:%M"
            } else {
                "%a, %-d %b %Y, %H:%M"
            };
            (
                time.format("%a %H:%M").to_string(),
                time.format("%b %-d").to_string(),
                time.format(pattern).to_string(),
            )
        }
        Language::Pl => {
            let day = PL_WEEKDAYS[time.weekday().num_days_from_monday() as usize];
            let month = PL_MONTHS[time.month0() as usize];
            let year = if same_year {
                String::new()
            } else {
                format!(" {}", time.year())
            };
            (
                format!("{day}, {clock}"),
                format!("{month} {}", time.day()),
                format!("{day}, {} {month}{year}, {clock}", time.day()),
            )
        }
    };
    if !same_year {
        date.push_str(&format!(", {}", time.year()));
    }
    let detail = if age < chrono::Duration::days(6) {
        recent
    } else {
        full
    };
    let summary = if age > chrono::Duration::days(6) {
        &date
    } else {
        &detail
    };
    Some(json!({"summary":summary, "detail":detail}))
}

#[cfg(test)]
mod tests {
    #[test]
    fn request_clock_ends_at_local_midnight() {
        let label = |stamp: &str| {
            super::request_time(
                stamp
                    .parse::<chrono::DateTime<chrono::Utc>>()
                    .unwrap()
                    .timestamp_millis(),
                "2026-01-03T23:15:00Z".parse().unwrap(),
                Some(chrono_tz::Europe::Berlin),
                super::Language::En,
            )
            .unwrap()
        };
        assert_eq!(label("2026-01-03T23:10:00Z"), "00:10");
        assert_eq!(label("2026-01-03T22:59:00Z"), "Jan 3");
        assert_eq!(label("2025-12-31T22:59:00Z"), "Dec 31, 2025");
    }

    #[test]
    fn session_activity_uses_local_days_and_elapsed_time() {
        let activity = |stamp: &str| {
            super::session_activity(
                stamp
                    .parse::<chrono::DateTime<chrono::Utc>>()
                    .unwrap()
                    .timestamp_millis(),
                "2025-01-08T23:15:00Z".parse().unwrap(),
                Some(chrono_tz::Europe::Berlin),
                super::Language::En,
            )
            .unwrap()
        };
        assert_eq!(activity("2025-01-08T23:05:00Z")["summary"], "00:05");
        assert_eq!(activity("2025-01-08T22:55:00Z")["summary"], "Wed 23:55");
        assert_eq!(activity("2025-01-02T23:14:59Z")["summary"], "Jan 3");
        let old = activity("2024-07-14T20:00:00Z");
        assert_eq!(old["summary"], "Jul 14, 2024");
        assert_eq!(old["detail"], "Sun, 14 Jul 2024, 22:00");
        let pl = super::session_activity(
            1720987200000,
            "2025-01-08T23:15:00Z".parse().unwrap(),
            Some(chrono_tz::Europe::Warsaw),
            super::Language::Pl,
        )
        .unwrap();
        assert_eq!(pl["summary"], "lip 14, 2024");
        assert_eq!(pl["detail"], "niedz., 14 lip 2024, 22:00");
    }

    #[test]
    fn clock_uses_the_offset_at_the_event() {
        let zone = Some(chrono_tz::Europe::Berlin);
        for (utc, clock) in [
            ("2024-03-31T00:59:00Z", "01:59"),
            ("2024-03-31T01:00:00Z", "03:00"),
            ("2024-10-27T00:30:00Z", "02:30"),
            ("2024-10-27T01:30:00Z", "02:30"),
        ] {
            let time = chrono::DateTime::parse_from_rfc3339(utc).unwrap();
            assert_eq!(
                super::format(
                    time.timestamp_millis(),
                    zone,
                    false,
                    true,
                    super::Language::En
                )
                .unwrap()["clock"],
                clock
            );
        }
    }

    #[test]
    fn polish_label_leaves_iso_date_and_clock_intact() {
        let time = chrono::DateTime::parse_from_rfc3339("2024-12-31T23:15:00Z").unwrap();
        let formatted = super::format(
            time.timestamp_millis(),
            Some(chrono_tz::Europe::Warsaw),
            false,
            false,
            super::Language::Pl,
        )
        .unwrap();
        assert_eq!(formatted["date"], "2025-01-01");
        assert_eq!(formatted["dayLabel"], "śr., 1 sty 2025");
        assert_eq!(formatted["clock"], "00:15");
    }
}

impl crate::backend::State {
    pub fn format_timestamp(&self, millis: i64, zone: Option<Tz>) -> Option<Value> {
        format(
            millis,
            zone,
            self.appearance
                .twelve_hour(&self.preferences, &self.setting_defaults),
            self.setting_defaults.relative_dates.unwrap_or(true),
            self.window_settings.language(self.configured_language()),
        )
    }
}

fn format(
    millis: i64,
    zone: Option<Tz>,
    twelve_hour: bool,
    relative: bool,
    language: Language,
) -> Option<Value> {
    let instant = DateTime::from_timestamp_millis(millis)?;
    let time = local_time(instant, zone)?;
    let now = Utc::now();
    let today = local_time(now, zone)?.date();
    let date = time.date();
    let polish = matches!(language, Language::Pl);
    let weekday = date.weekday().num_days_from_monday() as usize;
    let label = if relative && date == today {
        if polish { "Dzisiaj" } else { "Today" }.into()
    } else if relative && Some(date) == today.pred_opt() {
        if polish { "Wczoraj" } else { "Yesterday" }.into()
    } else if relative && date < today && now - instant < chrono::Duration::days(6) {
        if polish {
            [
                "poniedziałek",
                "wtorek",
                "środa",
                "czwartek",
                "piątek",
                "sobota",
                "niedziela",
            ][weekday]
                .into()
        } else {
            date.format("%A").to_string()
        }
    } else if polish {
        let day = PL_WEEKDAYS[weekday];
        let month = PL_MONTHS[date.month0() as usize];
        format!("{day}, {} {month} {}", date.day(), date.year())
    } else {
        date.format("%a, %b %-d, %Y").to_string()
    };
    Some(json!({
        "date": date.to_string(), "dayLabel": label,
        "clock": time.format(if twelve_hour { "%-I:%M%P" } else { "%H:%M" }).to_string(),
    }))
}
