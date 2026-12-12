use crate::desktop::Language;
use chrono::{DateTime, Datelike, Local, NaiveDateTime, Offset, Utc};
use chrono_tz::Tz;
use serde_json::{json, Value};

fn local_time(time: DateTime<Utc>, zone: Option<Tz>) -> Option<NaiveDateTime> {
    let offset = match zone {
        Some(zone) => time.with_timezone(&zone).offset().fix(),
        None => *time.with_timezone(&Local).offset(),
    };
    time.naive_utc().checked_add_offset(offset)
}

pub fn date(millis: u64, zone: Tz) -> Option<chrono::NaiveDate> {
    let time = DateTime::from_timestamp_millis(millis.try_into().ok()?)?;
    Some(local_time(time, Some(zone))?.date())
}

#[cfg(test)]
mod tests {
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
        let day = ["pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz."][weekday];
        let month = [
            "sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru",
        ][date.month0() as usize];
        format!("{day}, {} {month} {}", date.day(), date.year())
    } else {
        date.format("%a, %b %-d, %Y").to_string()
    };
    Some(json!({
        "date": date.to_string(), "dayLabel": label,
        "clock": time.format(if twelve_hour { "%-I:%M%P" } else { "%H:%M" }).to_string(),
    }))
}
