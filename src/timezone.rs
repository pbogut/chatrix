use chrono::{DateTime, Local, NaiveDateTime, Offset, Utc};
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
                super::format(time.timestamp_millis(), zone, false, true).unwrap()["clock"],
                clock
            );
        }
    }
}

pub fn format(millis: i64, zone: Option<Tz>, twelve_hour: bool, relative: bool) -> Option<Value> {
    let instant = DateTime::from_timestamp_millis(millis)?;
    let time = local_time(instant, zone)?;
    let now = Utc::now();
    let today = local_time(now, zone)?.date();
    let date = time.date();
    let label = if relative && date == today {
        "Today".into()
    } else if relative && Some(date) == today.pred_opt() {
        "Yesterday".into()
    } else if relative && date < today && now - instant < chrono::Duration::days(6) {
        date.format("%A").to_string()
    } else {
        date.format("%a, %b %-d, %Y").to_string()
    };
    Some(json!({
        "date": date.to_string(), "dayLabel": label,
        "clock": time.format(if twelve_hour { "%-I:%M%P" } else { "%H:%M" }).to_string(),
    }))
}
