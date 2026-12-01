use chrono::{DateTime, Local, NaiveDateTime, Offset, Utc};
use chrono_tz::Tz;
use serde_json::{Value, json};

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
                super::format(time.timestamp_millis(), zone, false).unwrap()["clock"],
                clock
            );
        }
    }
}

pub fn format(millis: i64, zone: Option<Tz>, twelve_hour: bool) -> Option<Value> {
    let time = local_time(DateTime::from_timestamp_millis(millis)?, zone)?;
    let today = local_time(Utc::now(), zone)?.date();
    let date = time.date();
    let label = if date == today {
        "Today".into()
    } else if Some(date) == today.pred_opt() {
        "Yesterday".into()
    } else {
        date.to_string()
    };
    Some(json!({
        "date": date.to_string(), "dayLabel": label,
        "clock": time.format(if twelve_hour { "%-I:%M%P" } else { "%H:%M" }).to_string(),
    }))
}
