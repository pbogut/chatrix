//! Local dictionaries. No draft text leaves this process.
use anyhow::{ensure, Result};
use serde::Serialize;
use unicode_segmentation::UnicodeSegmentation;

#[derive(Debug, Serialize)]
pub struct Misspelling {
    pub start: usize,
    pub end: usize,
    pub word: String,
}

pub fn languages() -> &'static Vec<String> {
    static LANGUAGES: std::sync::OnceLock<Vec<String>> = std::sync::OnceLock::new();
    LANGUAGES.get_or_init(|| {
        #[cfg(target_os = "linux")]
        {
            let mut languages: Vec<_> = enchant::Broker::new()
                .list_dicts()
                .into_iter()
                .map(|d| d.lang)
                .collect();
            languages.sort();
            languages.dedup();
            languages
        }
        #[cfg(not(target_os = "linux"))]
        Vec::new()
    })
}

pub fn default_languages() -> Vec<String> {
    let languages = languages();
    let locale = ["LC_ALL", "LC_MESSAGES", "LANG"]
        .into_iter()
        .filter_map(|key| std::env::var(key).ok())
        .find(|value| !value.is_empty())
        .unwrap_or_default();
    let locale = locale
        .split(['.', '@'])
        .next()
        .unwrap_or("")
        .replace('-', "_");
    languages
        .iter()
        .find(|lang| **lang == locale)
        .or_else(|| {
            languages.iter().find(|lang| {
                lang.starts_with(&format!("{}_", locale.split('_').next().unwrap_or("")))
            })
        })
        .or_else(|| languages.iter().find(|lang| lang.as_str() == "en_US"))
        .or_else(|| languages.first())
        .cloned()
        .into_iter()
        .collect()
}

#[cfg(target_os = "linux")]
fn dictionaries<T>(
    languages: &[String],
    run: impl FnOnce(&[enchant::Dict]) -> Result<T>,
) -> Result<T> {
    // Enchant dictionaries are thread-bound and retain their broker.
    thread_local! {
        static CACHE: std::cell::RefCell<(Vec<String>, Vec<enchant::Dict>)> = const { std::cell::RefCell::new((Vec::new(), Vec::new())) };
    }
    CACHE.with_borrow_mut(|cache| {
        if cache.0 != languages {
            let mut broker = enchant::Broker::new();
            let mut dictionaries = Vec::new();
            for language in languages {
                ensure!(!language.contains('\0'), "invalid dictionary language");
                dictionaries.push(broker.request_dict(language).map_err(anyhow::Error::msg)?);
            }
            *cache = (languages.to_vec(), dictionaries);
        }
        run(&cache.1)
    })
}

pub fn check(text: &str, languages: &[String]) -> Result<Vec<Misspelling>> {
    ensure!(
        text.len() <= 65536,
        "Spellcheck supports drafts up to 64 KiB"
    );
    #[cfg(target_os = "linux")]
    return dictionaries(languages, |dicts| {
        let links: Vec<_> = linkify::LinkFinder::new()
            .links(text)
            .map(|link| link.start()..link.end())
            .collect();
        let mut result = Vec::new();
        let (mut previous, mut offset) = (0, 0);
        for (start, word) in text.unicode_word_indices() {
            offset += text[previous..start].encode_utf16().count();
            previous = start;
            if dicts.is_empty()
                || word.len() > 128
                || !word
                    .chars()
                    .all(|c| c.is_alphabetic() || c == '\'' || c == '’')
                || links.iter().any(|range| range.contains(&start))
            {
                continue;
            }
            let mut accepted = false;
            for dict in dicts {
                if dict.check(word).map_err(anyhow::Error::msg)? {
                    accepted = true;
                    break;
                }
            }
            if !accepted {
                result.push(Misspelling {
                    start: offset,
                    end: offset + word.encode_utf16().count(),
                    word: word.into(),
                });
            }
        }
        Ok(result)
    });
    #[cfg(not(target_os = "linux"))]
    Ok(Vec::new())
}

pub fn suggest(word: &str, languages: &[String]) -> Result<Vec<String>> {
    ensure!(
        !word.is_empty() && word.len() <= 128 && !word.contains('\0'),
        "invalid spelling word"
    );
    #[cfg(target_os = "linux")]
    return dictionaries(languages, |dicts| {
        let mut result = Vec::new();
        for suggestion in dicts.iter().flat_map(|dict| dict.suggest(word)) {
            if !result.contains(&suggestion) {
                result.push(suggestion);
            }
            if result.len() == 8 {
                break;
            }
        }
        Ok(result)
    });
    #[cfg(not(target_os = "linux"))]
    Ok(Vec::new())
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;

    #[test]
    #[ignore = "requires installed en_US and pl_PL Enchant dictionaries"]
    fn installed_dictionaries_keep_utf16_offsets_and_accept_either_language() {
        let english = vec!["en_US".into()];
        let text = "🌻 hello wrld https://wrld.invalid/teh żółw";
        let errors = check(text, &english).unwrap();
        assert_eq!(errors[0].word, "wrld");
        assert_eq!((errors[0].start, errors[0].end), (9, 13));
        assert!(suggest("wrld", &english)
            .unwrap()
            .iter()
            .any(|s| s == "world"));
        assert_eq!(
            check(text, &["en_US".into(), "pl_PL".into()])
                .unwrap()
                .len(),
            1
        );
        assert!(check("hello", &[]).unwrap().is_empty());
        assert!(suggest("bad\0word", &english).is_err());
        assert!(check("hello", &["missing_dictionary".into()]).is_err());
        assert!(check("hello", &english).unwrap().is_empty());
    }
}
