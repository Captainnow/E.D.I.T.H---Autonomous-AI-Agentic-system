//! Fast compiled regex credential stripper for tool outputs.
//!
//! Mirrors `edith.security.credential_stripper`.

use once_cell::sync::Lazy;
use regex::Regex;
use std::borrow::Cow;

static PATTERNS: Lazy<Vec<(&'static str, Regex)>> = Lazy::new(|| {
    vec![
        (
            "[REDACTED:api_key]",
            Regex::new(r"sk-[a-zA-Z0-9_-]{20,}").expect("valid regex"),
        ),
        (
            "[REDACTED:aws_key]",
            Regex::new(r"AKIA[0-9A-Z]{16}").expect("valid regex"),
        ),
        (
            "[REDACTED:github_token]",
            Regex::new(r"ghp_[a-zA-Z0-9]{36}").expect("valid regex"),
        ),
        (
            "[REDACTED:github_token]",
            Regex::new(r"gho_[a-zA-Z0-9]{36}").expect("valid regex"),
        ),
        (
            "[REDACTED:slack_token]",
            Regex::new(r"xoxb-[0-9A-Za-z\-]+").expect("valid regex"),
        ),
        (
            "[REDACTED:bearer_token]",
            Regex::new(r"Bearer\s+[a-zA-Z0-9_\-.]{20,}").expect("valid regex"),
        ),
    ]
});

/// Redact known credential token shapes from `text`.
pub fn strip_credentials(text: &str) -> String {
    let mut current: Cow<'_, str> = Cow::Borrowed(text);
    for (replacement, re) in PATTERNS.iter() {
        if let Cow::Owned(replaced) = re.replace_all(&current, *replacement) {
            current = Cow::Owned(replaced);
        }
    }
    current.into_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_strip_credentials() {
        let s = "key=sk-1234567890abcdefghij aws=AKIAIOSFODNN7EXAMPLE";
        let out = strip_credentials(s);
        assert!(out.contains("[REDACTED:api_key]"));
        assert!(out.contains("[REDACTED:aws_key]"));
        assert!(!out.contains("sk-1234567890"));
        assert!(!out.contains("AKIAIOSFODNN7EXAMPLE"));
    }

    #[test]
    fn test_strip_credentials_clean() {
        assert_eq!(strip_credentials("hello world"), "hello world");
    }
}
