//! Single-pass PII redaction and cohort hashing for analytics properties.
//!
//! Mirrors `edith.analytics.redaction` using a compiled `RegexSet` so all
//! patterns are evaluated in a single linear pass with zero Python overhead.

use once_cell::sync::Lazy;
use regex::RegexSet;
use sha2::{Digest, Sha256};

/// Default maximum allowed string length for analytics property values.
pub const MAX_STR_LEN: usize = 200;

static PII_REGEX_SET: Lazy<RegexSet> = Lazy::new(|| {
    RegexSet::new([
        // Email
        r"[\w.+-]+@[\w-]+\.[\w.-]+",
        // IPv4 (any 4-octet decimal pattern)
        r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
        // IPv6 (loose — any colon-separated hex)
        r"\b(?:[0-9A-Fa-f]{1,4}:){2,}[0-9A-Fa-f]{0,4}\b",
        // MAC address
        r"\b[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}\b",
        // Home paths
        r"/Users/[^/\s]+",
        r"/home/[^/\s]+",
        r"\$HOME|~/",
        // File URLs
        r"file://",
        // Common API key prefixes
        r"\bsk-[A-Za-z0-9_-]{8,}",
        r"\bxoxb-[A-Za-z0-9-]{8,}",
        r"\bxoxp-[A-Za-z0-9-]{8,}",
        r"\bghp_[A-Za-z0-9]{20,}",
        r"\bgho_[A-Za-z0-9]{20,}",
        r"\bAKIA[0-9A-Z]{16}\b",
        r"\bAIza[0-9A-Za-z_-]{20,}",
        r"\bya29\.[0-9A-Za-z_-]+",
        // JWT
        r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",
        // Bearer authorization headers
        r"(?i)\bbearer\s+[A-Za-z0-9._-]+",
        // Password / secret assignment patterns
        r"(?i)\b(password|secret|api_key|token)\s*[:=]\s*\S+",
        // Personal .local hostnames
        r"\b[A-Za-z0-9-]+\.local\b",
    ])
    .expect("valid PII regex set")
});

/// Return `true` if any PII pattern matches anywhere in `s`.
pub fn looks_like_pii(s: &str) -> bool {
    PII_REGEX_SET.is_match(s)
}

/// Return `true` if a string property value should be dropped (empty, oversized, or PII).
pub fn should_drop_string(s: &str, max_len: usize) -> bool {
    if s.is_empty() {
        return true;
    }
    if s.chars().count() > max_len {
        return true;
    }
    looks_like_pii(s)
}

/// Return a 16-char lowercase SHA-256 hex prefix of `s` (empty string for empty input).
pub fn hash_id(s: &str) -> String {
    if s.is_empty() {
        return String::new();
    }
    let digest = Sha256::digest(s.as_bytes());
    let mut out = String::with_capacity(16);
    for byte in &digest[..8] {
        use std::fmt::Write;
        let _ = write!(out, "{byte:02x}");
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_looks_like_pii_positive_cases() {
        assert!(looks_like_pii("contact alice@example.com"));
        assert!(looks_like_pii("ip 192.168.1.1"));
        assert!(looks_like_pii("/Users/alice/secret"));
        assert!(looks_like_pii("sk-1234567890abcdef"));
        assert!(looks_like_pii("Bearer abc.def.ghi"));
        assert!(looks_like_pii("api_key=supersecret"));
        assert!(looks_like_pii("johns-macbook.local"));
    }

    #[test]
    fn test_looks_like_pii_clean_strings() {
        assert!(!looks_like_pii("qwen3:8b"));
        assert!(!looks_like_pii("ollama"));
        assert!(!looks_like_pii("chat_session_ended"));
    }

    #[test]
    fn test_should_drop_string() {
        assert!(should_drop_string("", MAX_STR_LEN));
        assert!(should_drop_string(&"a".repeat(201), MAX_STR_LEN));
        assert!(should_drop_string("alice@example.com", MAX_STR_LEN));
        assert!(!should_drop_string("safe-value", MAX_STR_LEN));
    }

    #[test]
    fn test_hash_id_matches_sha256_prefix() {
        assert_eq!(hash_id(""), "");
        // sha256("hello") starts with "2cf24dba5fb0a30e"
        assert_eq!(hash_id("hello"), "2cf24dba5fb0a30e");
    }
}
