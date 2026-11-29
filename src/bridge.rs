use crate::backend::{Backend, Command};
use async_channel::Sender;
use herdr_shell::{HostArguments, HostError, HostModule, HostValue};
use serde_json::{Value, json};

fn host(value: Value) -> HostValue {
    match value {
        Value::Null => HostValue::Null,
        Value::Bool(b) => HostValue::Bool(b),
        Value::Number(n) => HostValue::Number(n.as_f64().unwrap()),
        Value::String(s) => HostValue::Str(s),
        Value::Array(a) => HostValue::Array(a.into_iter().map(host).collect()),
        Value::Object(o) => HostValue::Object(o.into_iter().map(|(k, v)| (k, host(v))).collect()),
    }
}

pub fn chat(backend: &Backend, frame: Sender<bool>) -> HostModule {
    let declarations = crate::config::API
        .trim()
        .strip_prefix("declare module \"chatrix\" {")
        .unwrap()
        .strip_suffix('}')
        .unwrap();
    let media = backend.media.clone();
    let mut module = HostModule::new("chatrix")
        .declarations(declarations)
        .function("thumbnail", move |args| {
            Ok(host(json!(media.thumbnail(args.string(0)?))))
        });
    for name in [
        "rooms",
        "members",
        "selectedRoom",
        "selectedSpace",
        "timelineLength",
        "timelineIndex",
        "timelineItem",
    ] {
        let state = backend.state.clone();
        module = module.function(name, move |args| {
            let s = state.read().unwrap();
            Ok(host(match name {
                "rooms" => json!(s.rooms),
                "members" => json!(s.members),
                "selectedRoom" => json!(s.selection.room),
                "selectedSpace" => json!(s.selection.space),
                "timelineLength" => json!(s.rows.len()),
                "timelineIndex" => {
                    let id = args.string(0)?;
                    json!(s.rows.iter().position(|row| row.id == id))
                }
                _ => json!(s.rows.get(args.integer(0)? as usize)),
            }))
        });
    }
    for (name, action) in [
        ("selectRoom", Command::SelectRoom as fn(String) -> Command),
        ("selectSpace", Command::SelectSpace),
        ("loadEarlier", Command::Earlier),
    ] {
        let backend = backend.clone();
        module = module.function(name, move |args| {
            backend.dispatch(action(args.string(0)?.to_owned()));
            Ok(HostValue::Null)
        });
    }
    let backend = backend.clone();
    module
        .async_function("sendText", move |args| {
            let request = Command::Send(args.string(0)?.into(), args.string(1)?.into());
            let backend = backend.clone();
            Ok(async move { execute(backend, request).await })
        })
        .function("openSettings", move |_| {
            let _ = frame.try_send(true);
            Ok(HostValue::Null)
        })
}

async fn execute(backend: Backend, command: Command) -> Result<HostValue, HostError> {
    backend
        .request(command)
        .await
        .map(host)
        .map_err(|e| HostError::new(format!("{e:#}")))
}

pub fn account(backend: &Backend, frame: Sender<bool>) -> HostModule {
    let state = backend.state.clone();
    let backend = backend.clone();
    HostModule::new("account")
        .function("details", move |_| {
            let s = state.read().unwrap();
            Ok(host(
                json!({"ready":s.ready, "user":s.user,"device":s.device, "devices":s.devices,
                "verified":s.verified,"verification":s.verification,"notice":s.notice}),
            ))
        })
        .function("closeSettings", move |_| {
            let _ = frame.try_send(false);
            Ok(HostValue::Null)
        })
        .async_function("perform", move |args: &HostArguments| {
            let arg = |i| args.string(i).map(str::to_owned);
            let cmd = match args.string(0)? {
                "login" => Command::Login(arg(1)?, arg(2)?, arg(3)?),
                "logout" => Command::Logout,
                "devices" => Command::Devices,
                "pair" => Command::Pair(arg(1)?),
                "accept" => Command::Accept(arg(1)?),
                "confirm" => Command::Confirm(arg(1)?),
                "cancel" => Command::Cancel(arg(1)?),
                "recover" => Command::Recover(arg(1)?),
                "enableRecovery" => Command::EnableRecovery(arg(1)?),
                _ => return Err(HostError::new("unknown account action")),
            };
            let backend = backend.clone();
            Ok(async move { execute(backend, cmd).await })
        })
}
