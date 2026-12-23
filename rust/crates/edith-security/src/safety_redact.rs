//! Fast regex + Luhn redaction guard mirroring `edith.server.edith_safety.redact`.

use once_cell::sync::Lazy;
use regex::{Captures, Regex};

pub const HIDDEN: &str = "[hidden]";

static SECRET_PATTERNS: Lazy<Vec<Regex>> = Lazy::new(|| {
    vec![
        Regex::new(r"(?s)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)")
            .unwrap(),
        Regex::new(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}").unwrap(),
        Regex::new(r"\bnvapi-[A-Za-z0-9_-]{20,}").unwrap(),
        Regex::new(r"\brm-[A-Za-z0-9_-]{16,}").unwrap(),
        Regex::new(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}").unwrap(),
        Regex::new(r"\bAKIA[0-9A-Z]{16}\b").unwrap(),
        Regex::new(r"\bAIza[0-9A-Za-z_-]{35}\b").unwrap(),
        Regex::new(r"\bxox[abpr]-[A-Za-z0-9-]{10,}").unwrap(),
        Regex::new(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}").unwrap(),
        Regex::new(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")
            .unwrap(),
    ]
});

static LABELLED_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)\b(password|passcode|passwd|pwd|pin|cvv|cvc|secret|api[ _-]?key|access[ _-]?token|auth[ _-]?token)(\s*(?:is|:|=|-)\s*)(\S+)",
    )
    .unwrap()
});

static OTP_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)\b(otp|one[- ]time|verification|security|login|sign[- ]?in|auth\w*|confirmation)\b([^.\n\d]{0,40}?)\b(\d{4,8})\b",
    )
    .unwrap()
});

static CARD_RE: Lazy<Regex> = Lazy::new(|| Regex::new(r"\b(?:\d[ -]?){12,18}\d\b").unwrap());

fn luhn(digits: &str) -> bool {
    let mut total: u32 = 0;
    let mut alt = false;
    for ch in digits.chars().rev() {
        let Some(mut d) = ch.to_digit(10) else {
            return false;
        };
        if alt {
            d = if d > 4 { d * 2 - 9 } else { d * 2 };
        }
        total += d;
        alt = !alt;
    }
    total % 10 == 0
}

/// Redact secret literals, tokens, private keys, labelled credentials, OTPs, and Luhn cards.
pub fn safety_redact(text: &str, env_secrets: &[String]) -> String {
    if text.is_empty() {
        return String::new();
    }
    let mut out = text.to_string();
    for secret in env_secrets {
        if !secret.is_empty() {
            out = out.replace(secret.as_str(), HIDDEN);
        }
    }
    for pat in SECRET_PATTERNS.iter() {
        out = pat.replace_all(&out, HIDDEN).into_owned();
    }
    out = LABELLED_RE
        .replace_all(&out, |caps: &Captures<'_>| {
            format!("{}{}{HIDDEN}", &caps[1], &caps[2])
        })
        .into_owned();
    out = OTP_RE
        .replace_all(&out, |caps: &Captures<'_>| {
            format!("{}{}{HIDDEN}", &caps[1], &caps[2])
        })
        .into_owned();
    out = CARD_RE
        .replace_all(&out, |caps: &Captures<'_>| {
            let m = &caps[0];
            let digits: String = m.chars().filter(|c| c.is_ascii_digit()).collect();
            if (13..=19).contains(&digits.len()) && luhn(&digits) {
                HIDDEN.to_string()
            } else {
                m.to_string()
            }
        })
        .into_owned();
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_safety_redact_all_categories() {
        let env = vec!["zzzz-my-own-key-value-123".to_string()];
        let cases = [
            ("key sk-or-v1-abcdefghijklmnopqrstuvwx end", "sk-or"),
            ("nvapi-AbCdEfGhIjKlMnOpQrStUvWx12", "nvapi"),
            ("bot 1234567890:AAHabcdefghijklmnopqrstuvwxyz0123456", "AAH"),
            ("Your OTP is 482913, valid 10 minutes", "482913"),
            ("verification code: 5521", "5521"),
            ("my password: hunter2!", "hunter2"),
            ("card 4111 1111 1111 1111 exp", "4111"),
            ("env zzzz-my-own-key-value-123 here", "zzzz"),
        ];
        for (raw, gone) in cases {
            let out = safety_redact(raw, &env);
            assert!(!out.contains(gone) && out.contains(HIDDEN), "{raw} -> {out}");
        }
        for safe in [
            "Meeting at 10:30 on 12 March 2026",
            "Order 1234567812345678 shipped",
            "It's 24 degrees in Pune",
        ] {
            assert_eq!(safety_redact(safe, &env), safe);
        }
    }
}
