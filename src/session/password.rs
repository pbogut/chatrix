use anyhow::{Result, ensure};
use matrix_sdk::ruma::{OwnedUserId, UserId};
use serde::Serialize;
use std::sync::Arc;
use zeroize::Zeroizing;

#[derive(Clone)]
pub(crate) struct PasswordPolicy {
    runtime: tokio::runtime::Handle,
    brand: Arc<str>,
    allow_weak: bool,
}

pub(crate) enum PasswordContext {
    Account(OwnedUserId),
    Reset,
    Registration(String),
}

impl PasswordContext {
    pub fn registration(name: &str) -> Self {
        let name = name.trim();
        let localpart = UserId::parse(name)
            .map(|id| id.localpart().to_owned())
            .unwrap_or_else(|_| name.to_owned());
        Self::Registration(localpart)
    }
}

#[derive(Serialize)]
pub(crate) struct Strength {
    score: u8,
    strong: bool,
    allowed: bool,
    hint: &'static str,
}

impl PasswordPolicy {
    pub fn new(runtime: &tokio::runtime::Handle, deployment: &crate::config::Deployment) -> Self {
        Self {
            runtime: runtime.clone(),
            brand: deployment.brand.as_deref().unwrap_or("chatrix").into(),
            allow_weak: deployment.dangerously_allow_unsafe_and_insecure_passwords,
        }
    }

    pub async fn validate(&self, context: PasswordContext, password: &str) -> Result<()> {
        ensure!(!password.is_empty(), "enter a new password");
        let result = self
            .check(context, Zeroizing::new(password.to_owned()))
            .await?;
        ensure!(result.allowed, "choose a stronger password");
        Ok(())
    }

    pub async fn check(
        &self,
        context: PasswordContext,
        password: Zeroizing<String>,
    ) -> Result<Strength> {
        let brand = self.brand.clone();
        let (score, hint) = self
            .runtime
            .spawn_blocking(move || assess(&password, &context, &brand))
            .await?;
        let strong = score >= 3;
        Ok(Strength {
            score,
            strong,
            hint,
            allowed: strong || self.allow_weak,
        })
    }
}

// The web matcher only checks whole candidates that fit its dictionary window.
fn resembles_account(value: &str, inputs: &[&str]) -> bool {
    if value.is_empty() || value.chars().take(101).count() > 100 {
        return false;
    }
    let entries: Vec<Vec<_>> = inputs
        .iter()
        .filter(|s| !s.is_empty())
        .map(|s| s.to_lowercase().encode_utf16().collect())
        .collect();
    let longest = entries.iter().map(Vec::len).max().unwrap_or(0);
    let matches = |units: &Vec<u16>| {
        units.len() <= longest
            && entries.iter().any(|entry| {
                let limit = if units.len() <= entry.len() || units.len() <= 2 {
                    units.len().div_ceil(4)
                } else {
                    2
                };
                units.len().abs_diff(entry.len()) <= limit
                    && strsim::generic_levenshtein(units, entry) <= limit
            })
    };
    let lower = Zeroizing::new(value.to_lowercase());
    let mut units = Zeroizing::new(lower.encode_utf16().collect::<Vec<_>>());
    if matches(&units) {
        return true;
    }
    units.reverse();
    if matches(&units) {
        return true;
    }
    // Only fully substituted variants participate in fuzzy matching. Bound
    // ambiguous substitutions to the same 100 candidates as zxcvbn-ts.
    substituted_match(&lower, matches)
}

fn substituted_match(value: &str, matches: impl Fn(&Vec<u16>) -> bool) -> bool {
    const SUBSTITUTIONS: &[(&str, &str)] = &[
        (r"/\\/\\", "m"),
        (r"\\/\\/", "w"),
        ("|-|", "h"),
        ("|_|", "u"),
        ("|)", "d"),
        ("|<", "k"),
        ("()", "o"),
        ("^^", "m"),
        ("nn", "m"),
        ("2n", "m"),
        ("//", "n"),
        ("><", "x"),
        ("^/", "w"),
        ("uu", "w"),
        ("vv", "w"),
        ("2u", "w"),
        ("2v", "w"),
        ("4", "a"),
        ("@", "a"),
        ("8", "b"),
        ("(", "c"),
        ("{", "c"),
        ("[", "c"),
        ("<", "ckv"),
        ("6", "dg"),
        ("3", "e"),
        ("#", "fh"),
        ("9", "gq"),
        ("&", "g"),
        ("1", "il"),
        ("!", "il"),
        ("|", "il"),
        ("7", "lt"),
        ("0", "o"),
        ("$", "s"),
        ("5", "s"),
        ("+", "t"),
        (">", "v"),
        ("/", "v"),
        ("%", "x"),
        ("2", "z"),
    ];
    let mut pending = vec![(value, Zeroizing::new(Vec::new()))];
    let mut checked = 0;
    while let Some((mut rest, mut prefix)) = pending.pop() {
        while let Some(c) = rest.chars().next() {
            // Try longer substitutions first, retaining shorter ones such as
            // "2" when "2n" also matches.
            let before = pending.len();
            for &(token, letters) in SUBSTITUTIONS.iter().rev() {
                if let Some(tail) = rest.strip_prefix(token) {
                    for letter in letters.bytes().rev() {
                        let mut next = prefix.clone();
                        next.push(letter as u16);
                        pending.push((tail, next));
                    }
                }
            }
            if pending.len() != before {
                break;
            }
            prefix.extend_from_slice(c.encode_utf16(&mut [0; 2]));
            rest = &rest[c.len_utf8()..];
        }
        if rest.is_empty() {
            if matches(&prefix) {
                return true;
            }
            checked += 1;
            if checked == 100 {
                break;
            }
        }
    }
    false
}

fn estimate(value: &str, inputs: &[&str]) -> (u8, &'static str) {
    use zxcvbn::feedback::Warning::*;
    if resembles_account(value, inputs) {
        return (0, "Avoid words related to your account or app");
    }
    let result = zxcvbn::zxcvbn(value, inputs);
    // Never return the matched text to the view.
    let hint = match result.feedback().and_then(|f| f.warning()) {
        Some(
            ThisIsATop10Password
            | ThisIsATop100Password
            | ThisIsACommonPassword
            | ThisIsSimilarToACommonlyUsedPassword,
        ) => "Avoid common passwords",
        Some(ShortKeyboardPatternsAreEasyToGuess | StraightRowsOfKeysAreEasyToGuess) => {
            "Avoid keyboard patterns"
        }
        Some(RepeatsLikeAaaAreEasyToGuess | RepeatsLikeAbcAbcAreOnlySlightlyHarderToGuess) => {
            "Avoid repeated words or characters"
        }
        Some(SequencesLikeAbcAreEasyToGuess) => "Avoid predictable sequences",
        Some(DatesAreOftenEasyToGuess | RecentYearsAreEasyToGuess) => "Avoid dates and years",
        Some(CommonNamesAndSurnamesAreEasyToGuess | NamesAndSurnamesByThemselvesAreEasyToGuess) => {
            "Avoid common names"
        }
        Some(AWordByItselfIsEasyToGuess) | None => "Try more unrelated words",
    };
    (result.score().into(), hint)
}

// Element scores the passphrase with and without spaces. A spaced-out
// common password shouldn't count as several unrelated words.
fn assess(password: &str, context: &PasswordContext, brand: &str) -> (u8, &'static str) {
    let mut inputs = vec!["riot", "matrix", "element", brand];
    match context {
        PasswordContext::Account(user) => {
            inputs.extend([user.localpart(), user.server_name().as_str()])
        }
        PasswordContext::Registration(name) if !name.is_empty() => inputs.push(name),
        _ => (),
    }
    let original = estimate(password, &inputs);
    if password.contains(' ') {
        let compact = estimate(&Zeroizing::new(password.replace(' ', "")), &inputs);
        if compact.0 < original.0 {
            return compact;
        }
    }
    original
}

#[test]
fn common_and_account_words_are_weak_even_with_spaces() {
    let user = PasswordContext::Account(UserId::parse("@amaranthgarden:chatrix.test").unwrap());
    for password in [
        "password",
        "p a s s w o r d",
        "amaranthgarden",
        "amaranqhgarden",
        "nedraghqnarama",
        "4m4r4nqhg4rd3n",
        "chatrix.test",
        "lilacgarden",
        "lilac gxrden",
    ] {
        assert!(assess(password, &user, "lilacgarden").0 < 3);
    }
    assert!(!resembles_account("amaranthgardenx", &["amaranthgarden"]));
    assert!(resembles_account("nedraghqnarama", &["amaranthgarden"]));
    assert!(resembles_account("4m4r4nqhg4rd3n", &["amaranthgarden"]));
    assert!(resembles_account("kv2n37x0v4", &["kuznetsova"]));
    assert_eq!(
        assess("p a s s w o r d", &user, "lilacgarden").1,
        "Avoid common passwords"
    );
    assert!(assess("Lavender-Solstice-58", &user, "lilacgarden").0 >= 3);
    let registration = PasswordContext::registration(" @amaranthgarden:chatrix.test ");
    assert_eq!(
        assess("amaranthgarden", &registration, "chatrix").1,
        "Avoid words related to your account or app"
    );
    assert_ne!(
        assess("amaranthgarden", &PasswordContext::Reset, "chatrix").1,
        "Avoid words related to your account or app"
    );
}
