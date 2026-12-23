//! Query complexity analyzer — scores queries (0.0..=1.0) and suggests token budgets.
//!
//! Mirrors `edith.learning.routing.complexity` using compiled `Lazy<Regex>` patterns.

use once_cell::sync::Lazy;
use regex::Regex;
use serde::{Deserialize, Serialize};

static CODE_PATTERNS: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)```|`[^`]+`|\bdef\s|\bclass\s|\bimport\s|\bfunction\s|\bconst\s|\bvar\s|\blet\s|\bif\s*\(|->|=>|\{\s*\}|\bfor\s+\w+\s+in\s|#include|System\.out",
    )
    .expect("valid code regex")
});
static MATH_PATTERNS: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)\bsolve\b|\bintegral\b|\bequation\b|\bproof\b|\bderivative\b|\bmatrix\b|\btheorem\b|\bcalculate\b|\bcompute\b|\bsigma\b|\bsum\b|\blimit\b|\bprobability\b",
    )
    .expect("valid math regex")
});
static REASONING_PATTERNS: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)\bexplain\b|\banalyze\b|\bcompare\b|\bwhy\b|\bstep[- ]by[- ]step\b|\breason\b|\bthink\b|\bpros\s+and\s+cons\b|\btrade-?\s*offs?\b|\bevaluate\b",
    )
    .expect("valid reasoning regex")
});
static MULTI_STEP_PATTERNS: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?is)\bstep\s*\d|\b(?:and\s+also|additionally|furthermore)\b|\b\d+\.\s")
        .expect("valid multi-step regex")
});
static CREATIVE_PATTERNS: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?i)\bcreate\b|\bdesign\b|\bdraft\b|\bcompose\b").expect("valid creative regex")
});
static THINKING_MODEL_PATTERNS: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?i)qwen3\.5|qwq|deepseek-r1|o1-|o3-|o4-").expect("valid thinking model regex")
});

static RE_THEN: Lazy<Regex> = Lazy::new(|| Regex::new(r"(?i)\bthen\b").expect("valid regex"));
static RE_FIRST: Lazy<Regex> = Lazy::new(|| Regex::new(r"(?i)\bfirst\b").expect("valid regex"));
static RE_NEXT: Lazy<Regex> = Lazy::new(|| Regex::new(r"(?i)\bnext\b").expect("valid regex"));
static RE_WRITE: Lazy<Regex> = Lazy::new(|| Regex::new(r"(?i)\bwrite\b").expect("valid regex"));
static RE_CREATIVE_NOUN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?i)\b(?:essay|story|article|report|poem)\b").expect("valid regex")
});
static RE_GENERATE: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"(?i)\bgenerate\b").expect("valid regex"));
static RE_CODE_NOUN: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"(?i)\b(?:code|script|program)\b").expect("valid regex"));

static RE_NUMBERED_ITEM: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"(?m)^\s*\d+[.)]\s").expect("valid regex"));
static RE_BULLETED_ITEM: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"(?m)^\s*[-*]\s").expect("valid regex"));

const THINKING_TOKEN_MULTIPLIER: usize = 2;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ComplexitySignals {
    pub length: f64,
    pub domain: f64,
    pub has_code: bool,
    pub has_math: bool,
    pub reasoning: f64,
    pub has_reasoning: bool,
    pub has_multi_step: bool,
    pub multi_part: f64,
    pub n_questions: usize,
    pub n_subtasks: usize,
    pub creative: f64,
    pub has_creative: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ComplexityResult {
    pub score: f64,
    pub tier: String,
    pub suggested_max_tokens: usize,
    pub signals: ComplexitySignals,
}

fn ordered_words(text: &str, first: &Regex, second: &Regex) -> bool {
    if let Some(m) = first.find(text) {
        return second.is_match(&text[m.end()..]);
    }
    false
}

/// Score a query's complexity from 0.0 (trivial) to 1.0 (very complex).
pub fn score_complexity(query: &str) -> ComplexityResult {
    let mut score = 0.0_f64;

    // Length signal (0..0.20)
    let length = query.chars().count();
    let length_score = if length < 20 {
        0.0
    } else if length < 100 {
        0.3
    } else if length < 300 {
        0.6
    } else if length < 800 {
        0.8
    } else {
        1.0
    };
    score += 0.20 * length_score;

    // Domain signals (0..0.25)
    let has_code = CODE_PATTERNS.is_match(query);
    let has_math = MATH_PATTERNS.is_match(query);
    let mut domain_score = 0.0_f64;
    if has_code {
        domain_score = domain_score.max(0.7);
    }
    if has_math {
        domain_score = domain_score.max(0.8);
    }
    if has_code && has_math {
        domain_score = 1.0;
    }
    score += 0.25 * domain_score;

    // Reasoning signal (0..0.25)
    let has_reasoning = REASONING_PATTERNS.is_match(query);
    let has_multi_step = MULTI_STEP_PATTERNS.is_match(query)
        || ordered_words(query, &RE_THEN, &RE_THEN)
        || ordered_words(query, &RE_FIRST, &RE_NEXT);
    let mut reasoning_score = 0.0_f64;
    if has_reasoning {
        reasoning_score = 0.6;
    }
    if has_multi_step {
        reasoning_score = reasoning_score.max(0.8);
    }
    if has_reasoning && has_multi_step {
        reasoning_score = 1.0;
    }
    score += 0.25 * reasoning_score;

    // Question / sub-task count (0..0.15)
    let n_questions = query.chars().filter(|&c| c == '?').count();
    let n_subtasks =
        RE_NUMBERED_ITEM.find_iter(query).count() + RE_BULLETED_ITEM.find_iter(query).count();
    let multi_part = n_questions + n_subtasks;
    let multi_score = if multi_part <= 1 {
        0.0
    } else if multi_part <= 3 {
        0.5
    } else {
        1.0
    };
    score += 0.15 * multi_score;

    // Creative / generative signal (0..0.15)
    let has_creative = CREATIVE_PATTERNS.is_match(query)
        || query.split('\n').any(|line| {
            ordered_words(line, &RE_WRITE, &RE_CREATIVE_NOUN)
                || ordered_words(line, &RE_GENERATE, &RE_CODE_NOUN)
        });
    let creative_score = if has_creative { 0.7 } else { 0.0 };
    score += 0.15 * creative_score;

    let clamped = score.clamp(0.0, 1.0);
    let (tier, suggested_max_tokens) = if clamped < 0.15 {
        ("trivial", 1024)
    } else if clamped < 0.30 {
        ("simple", 2048)
    } else if clamped < 0.55 {
        ("moderate", 4096)
    } else if clamped < 0.80 {
        ("complex", 8192)
    } else {
        ("very_complex", 16384)
    };

    ComplexityResult {
        score: (clamped * 1000.0).round() / 1000.0,
        tier: tier.to_string(),
        suggested_max_tokens,
        signals: ComplexitySignals {
            length: length_score,
            domain: domain_score,
            has_code,
            has_math,
            reasoning: reasoning_score,
            has_reasoning,
            has_multi_step,
            multi_part: multi_score,
            n_questions,
            n_subtasks,
            creative: creative_score,
            has_creative,
        },
    }
}

/// Return `true` if the model is known to use internal chain-of-thought.
pub fn is_thinking_model(model_name: &str) -> bool {
    THINKING_MODEL_PATTERNS.is_match(model_name)
}

/// Multiply the suggested token budget when targeting a thinking model.
pub fn adjust_tokens_for_model(suggested: usize, model_name: Option<&str>) -> usize {
    if let Some(name) = model_name {
        if !name.is_empty() && is_thinking_model(name) {
            return suggested * THINKING_TOKEN_MULTIPLIER;
        }
    }
    suggested
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_trivial_query() {
        let res = score_complexity("hi");
        assert_eq!(res.tier, "trivial");
        assert_eq!(res.suggested_max_tokens, 1024);
    }

    #[test]
    fn test_code_and_math_query() {
        let res = score_complexity(
            "def solve(x): explain step by step how to compute the derivative and prove convergence?",
        );
        assert!(res.signals.has_code);
        assert!(res.signals.has_math);
        assert!(res.signals.has_reasoning);
        // length=86 (0.06) + code&math (0.25) + reasoning (0.15) = 0.46 (moderate)
        assert!((res.score - 0.46).abs() < 1e-6);
        assert_eq!(res.tier, "moderate");
    }

    #[test]
    fn test_ordered_words_creative() {
        let res = score_complexity("Please generate a Python script for me");
        assert!(res.signals.has_creative);
    }

    #[test]
    fn test_thinking_model_multiplier() {
        assert!(is_thinking_model("deepseek-r1:14b"));
        assert!(is_thinking_model("qwen3.5:9b"));
        assert!(!is_thinking_model("llama3.1:8b"));
        assert_eq!(adjust_tokens_for_model(4096, Some("deepseek-r1")), 8192);
        assert_eq!(adjust_tokens_for_model(4096, Some("llama3.1:8b")), 4096);
    }
}
