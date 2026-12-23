//! Unified diff patch parsing and application.
//!
//! Mirrors `edith.tools.apply_patch` (`_parse_patch` + `_apply_hunks`),
//! preserving CRLF line endings, `/dev/null` creation detection, empty
//! old-range insertion boundaries, and multi-hunk cumulative offsets.

use once_cell::sync::Lazy;
use regex::Regex;
use serde::{Deserialize, Serialize};

static HUNK_HEADER_RE: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@").expect("valid regex"));

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PatchHunk {
    pub old_start: usize,
    pub old_count: usize,
    pub new_start: usize,
    pub new_count: usize,
    pub lines: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ParsedPatch {
    pub target_path: Option<String>,
    pub hunks: Vec<PatchHunk>,
    pub is_creation: bool,
}

fn split_lines_keepends(text: &str) -> Vec<&str> {
    if text.is_empty() {
        return Vec::new();
    }
    let mut out = Vec::new();
    let bytes = text.as_bytes();
    let mut start = 0;
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'\r' {
            if i + 1 < bytes.len() && bytes[i + 1] == b'\n' {
                out.push(&text[start..i + 2]);
                i += 2;
                start = i;
            } else {
                out.push(&text[start..i + 1]);
                i += 1;
                start = i;
            }
        } else if bytes[i] == b'\n' {
            out.push(&text[start..i + 1]);
            i += 1;
            start = i;
        } else {
            i += 1;
        }
    }
    if start < bytes.len() {
        out.push(&text[start..]);
    }
    out
}

fn strip_eol(line: &str) -> &str {
    line.trim_end_matches(['\r', '\n'])
}

/// Parse a unified diff string into target path, hunks, and creation flag.
pub fn parse_patch(patch_text: &str) -> Result<ParsedPatch, String> {
    let mut target_path: Option<String> = None;
    let mut hunks: Vec<PatchHunk> = Vec::new();
    let mut is_dev_null_source = false;

    for raw_line in split_lines_keepends(patch_text) {
        let line = strip_eol(raw_line);

        if let Some(rest) = line.strip_prefix("--- ") {
            let mut src = rest.trim().split('\t').next().unwrap_or("").trim();
            if let Some(stripped) = src.strip_prefix("a/").or_else(|| src.strip_prefix("b/")) {
                src = stripped;
            }
            if src == "/dev/null" || src == "dev/null" {
                is_dev_null_source = true;
            }
            continue;
        }

        if let Some(rest) = line.strip_prefix("+++ ") {
            let mut path_part = rest.trim().split('\t').next().unwrap_or("").trim();
            if let Some(stripped) = path_part
                .strip_prefix("b/")
                .or_else(|| path_part.strip_prefix("a/"))
            {
                path_part = stripped;
            }
            if path_part != "/dev/null" && path_part != "dev/null" {
                target_path = Some(path_part.to_string());
            }
            continue;
        }

        if let Some(caps) = HUNK_HEADER_RE.captures(line) {
            let old_start: usize = caps[1].parse().unwrap_or(0);
            let old_count: usize = caps
                .get(2)
                .map(|m| m.as_str().parse().unwrap_or(1))
                .unwrap_or(1);
            let new_start: usize = caps[3].parse().unwrap_or(0);
            let new_count: usize = caps
                .get(4)
                .map(|m| m.as_str().parse().unwrap_or(1))
                .unwrap_or(1);
            hunks.push(PatchHunk {
                old_start,
                old_count,
                new_start,
                new_count,
                lines: Vec::new(),
            });
            continue;
        }

        if let Some(hunk) = hunks.last_mut() {
            if line.starts_with(' ') || line.starts_with('+') || line.starts_with('-') {
                hunk.lines.push(line.to_string());
            } else if line == "\\ No newline at end of file" {
                continue;
            } else if line.is_empty() {
                hunk.lines.push(" ".to_string());
            }
        }
    }

    if hunks.is_empty() {
        return Err("No hunks found in patch".to_string());
    }

    Ok(ParsedPatch {
        target_path,
        hunks,
        is_creation: is_dev_null_source,
    })
}

/// Apply parsed hunks to `original` using the specified line ending `eol`.
pub fn apply_hunks(original: &str, hunks: &[PatchHunk], eol: Option<&str>) -> Result<String, String> {
    let eol = eol.unwrap_or(if original.contains("\r\n") {
        "\r\n"
    } else {
        "\n"
    });
    let mut orig_lines: Vec<String> = split_lines_keepends(original)
        .into_iter()
        .map(str::to_string)
        .collect();
    let mut offset: isize = 0;

    for (hunk_idx, hunk) in hunks.iter().enumerate() {
        let base = if hunk.old_count == 0 {
            hunk.old_start as isize
        } else {
            hunk.old_start as isize - 1
        };
        let pos_signed = base + offset;
        if pos_signed < 0 {
            return Err(format!("Hunk {}: negative start line", hunk_idx + 1));
        }
        let pos = pos_signed as usize;
        let mut new_lines: Vec<String> = Vec::new();
        let mut check_pos = pos;

        for diff_line in &hunk.lines {
            let mut chars = diff_line.chars();
            let tag = chars.next().unwrap_or(' ');
            let content = chars.as_str();

            match tag {
                ' ' => {
                    if check_pos >= orig_lines.len() {
                        return Err(format!(
                            "Hunk {}: context line beyond end of file (line {})",
                            hunk_idx + 1,
                            check_pos + 1
                        ));
                    }
                    let orig_content = strip_eol(&orig_lines[check_pos]);
                    if orig_content != content {
                        return Err(format!(
                            "Hunk {}: context mismatch at line {}: expected {content:?}, got {orig_content:?}",
                            hunk_idx + 1,
                            check_pos + 1
                        ));
                    }
                    new_lines.push(orig_lines[check_pos].clone());
                    check_pos += 1;
                }
                '-' => {
                    if check_pos >= orig_lines.len() {
                        return Err(format!(
                            "Hunk {}: removal line beyond end of file (line {})",
                            hunk_idx + 1,
                            check_pos + 1
                        ));
                    }
                    let orig_content = strip_eol(&orig_lines[check_pos]);
                    if orig_content != content {
                        return Err(format!(
                            "Hunk {}: removal mismatch at line {}: expected {content:?}, got {orig_content:?}",
                            hunk_idx + 1,
                            check_pos + 1
                        ));
                    }
                    check_pos += 1;
                }
                '+' => {
                    new_lines.push(format!("{content}{eol}"));
                }
                _ => {}
            }
        }

        let consumed = check_pos - pos;
        let delta = new_lines.len() as isize - consumed as isize;
        orig_lines.splice(pos..pos + consumed, new_lines);
        offset += delta;
    }

    Ok(orig_lines.concat())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_parse_and_apply_single_hunk() {
        let patch = "--- a/hello.txt\n+++ b/hello.txt\n@@ -1,3 +1,3 @@\n line1\n-line2\n+line2_mod\n line3\n";
        let parsed = parse_patch(patch).unwrap();
        assert_eq!(parsed.target_path.as_deref(), Some("hello.txt"));
        assert!(!parsed.is_creation);
        let out = apply_hunks("line1\nline2\nline3\n", &parsed.hunks, None).unwrap();
        assert_eq!(out, "line1\nline2_mod\nline3\n");
    }

    #[test]
    fn test_crlf_preservation_and_multiple_insertions() {
        let patch = "@@ -1,2 +1,2 @@\n one\n-two\n+three\n";
        let parsed = parse_patch(patch).unwrap();
        let out = apply_hunks("one\r\ntwo\r\n", &parsed.hunks, Some("\r\n")).unwrap();
        assert_eq!(out, "one\r\nthree\r\n");

        let multi = "--- a/m.txt\n+++ b/m.txt\n@@ -0,0 +1 @@\n+head\n@@ -2,0 +4 @@\n+tail\n";
        let p2 = parse_patch(multi).unwrap();
        let out2 = apply_hunks("one\ntwo\n", &p2.hunks, Some("\n")).unwrap();
        assert_eq!(out2, "head\none\ntwo\ntail\n");
    }

    #[test]
    fn test_dev_null_creation_and_mismatch() {
        let create = "--- /dev/null\n+++ b/new.txt\n@@ -0,0 +1 @@\n+hi\n";
        let p = parse_patch(create).unwrap();
        assert!(p.is_creation);
        assert_eq!(apply_hunks("", &p.hunks, Some("\n")).unwrap(), "hi\n");

        let bad = "@@ -1,1 +1,1 @@\n-WRONG\n+RIGHT\n";
        let pb = parse_patch(bad).unwrap();
        assert!(apply_hunks("actual\n", &pb.hunks, None)
            .unwrap_err()
            .contains("mismatch"));
    }
}
