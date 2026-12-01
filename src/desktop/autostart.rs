use anyhow::{Context, Result, bail};
use serde::Serialize;
use std::{env, fs, io::ErrorKind, path::PathBuf};

#[derive(Clone, Copy, Serialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum Startup {
    Disabled,
    Enabled,
    Minimised,
}

fn entry() -> Result<PathBuf> {
    let config = env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .or_else(|| env::home_dir().map(|home| home.join(".config")))
        .context("no desktop configuration directory")?;
    Ok(config.join("autostart/org.chatrix.Chatrix.desktop"))
}

impl Startup {
    pub fn read() -> Result<Self> {
        let contents = match fs::read_to_string(entry()?) {
            Ok(contents) => contents,
            Err(error) if error.kind() == ErrorKind::NotFound => return Ok(Self::Disabled),
            Err(error) => return Err(error.into()),
        };
        let mut group = false;
        let mut mode = Self::Disabled;
        for line in contents.lines().map(str::trim) {
            if line.starts_with('[') {
                group = line == "[Desktop Entry]";
            } else if group {
                if matches!(line, "Hidden=true" | "X-GNOME-Autostart-enabled=false") {
                    return Ok(Self::Disabled);
                }
                if let Some(command) = line.strip_prefix("Exec=") {
                    mode = if command.ends_with(" --minimised") {
                        Self::Minimised
                    } else {
                        Self::Enabled
                    };
                }
            }
        }
        Ok(mode)
    }

    pub fn set(choice: &str) -> Result<Self> {
        let path = entry()?;
        let argument = match choice {
            "disabled" => {
                match fs::remove_file(path) {
                    Err(error) if error.kind() == ErrorKind::NotFound => (),
                    result => result?,
                }
                return Ok(Self::Disabled);
            }
            "enabled" => "",
            "minimised" => " --minimised",
            _ => bail!("unknown startup choice"),
        };
        let exe = env::current_exe()?;
        let name = exe
            .to_str()
            .context("the desktop launcher needs a UTF-8 executable path")?;
        // Exec uses desktop-entry escaping around a quoted argument. It isn't
        // a shell command. Percent is reserved for desktop field codes.
        let mut quoted = String::new();
        for ch in name.chars() {
            match ch {
                '\\' => quoted.push_str(r"\\\\"),
                '"' | '`' | '$' => {
                    quoted.push_str(r"\\");
                    quoted.push(ch);
                }
                '%' => quoted.push_str("%%"),
                '\n' => quoted.push_str(r"\n"),
                '\r' => quoted.push_str(r"\r"),
                '\t' => quoted.push_str(r"\t"),
                _ => quoted.push(ch),
            }
        }
        let contents = format!(
            "[Desktop Entry]\nType=Application\nName=Chatrix\nExec=\"{quoted}\"{argument}\nTerminal=false\n"
        );
        crate::config::write_file(&path, contents.as_bytes())?;
        Self::read()
    }
}
