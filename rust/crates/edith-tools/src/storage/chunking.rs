//! High-performance document chunking, markdown-aware chunking, and
//! near-duplicate chunk clustering (word n-gram inverted index + Jaccard + Union-Find).

use once_cell::sync::Lazy;
use regex::Regex;
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};

/// Parameters controlling document chunking.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChunkConfig {
    pub chunk_size: usize,
    pub chunk_overlap: usize,
    pub min_chunk_size: usize,
}

impl Default for ChunkConfig {
    fn default() -> Self {
        Self {
            chunk_size: 512,
            chunk_overlap: 64,
            min_chunk_size: 50,
        }
    }
}

/// A single fixed-window document chunk.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Chunk {
    pub content: String,
    pub source: String,
    pub offset: usize,
    pub index: usize,
}

/// Split `text` into overlapping token chunks respecting paragraph boundaries.
///
/// Mirrors `edith.tools.storage.chunking.chunk_text` including sub-floor
/// lead-in retention, tail rebalancing, and `overlap >= chunk_size` bounds.
pub fn chunk_text(text: &str, source: &str, config: &ChunkConfig) -> Result<Vec<Chunk>, String> {
    if config.chunk_size < 1 {
        return Err("chunk_size must be an integer >= 1".to_string());
    }
    if text.trim().is_empty() {
        return Ok(Vec::new());
    }

    let paragraphs: Vec<&str> = text
        .split("\n\n")
        .filter(|p| !p.trim().is_empty())
        .collect();

    let mut chunks: Vec<Chunk> = Vec::new();
    let mut current_tokens: Vec<&str> = Vec::new();
    let mut current_offset: usize = 0;
    let mut chunk_start_offset: usize = 0;
    let mut force_final_chunk = false;

    let emit_current = |consumed_offset: usize,
                        chunks: &mut Vec<Chunk>,
                        current_tokens: &mut Vec<&str>,
                        chunk_start_offset: &mut usize,
                        force_final_chunk: &mut bool| {
        chunks.push(Chunk {
            content: current_tokens.join(" "),
            source: source.to_string(),
            offset: *chunk_start_offset,
            index: chunks.len(),
        });
        let keep = config
            .chunk_overlap
            .min(current_tokens.len().saturating_sub(1));
        if keep > 0 {
            let start = current_tokens.len() - keep;
            current_tokens.drain(0..start);
        } else {
            current_tokens.clear();
        }
        *chunk_start_offset = consumed_offset - keep;
        *force_final_chunk = false;
    };

    for para in paragraphs {
        let para_tokens: Vec<&str> = para.split_whitespace().collect();
        let would_overflow = current_tokens.len() + para_tokens.len() > config.chunk_size;

        let mut preserve_sequence = force_final_chunk;
        if !current_tokens.is_empty() && would_overflow {
            if current_tokens.len() >= config.min_chunk_size {
                emit_current(
                    current_offset,
                    &mut chunks,
                    &mut current_tokens,
                    &mut chunk_start_offset,
                    &mut force_final_chunk,
                );
            } else {
                preserve_sequence = true;
            }
        }

        let mut para_index: usize = 0;
        while para_index < para_tokens.len() {
            let capacity = config.chunk_size.saturating_sub(current_tokens.len());
            let remaining = para_tokens.len() - para_index;

            if remaining <= capacity {
                current_tokens.extend_from_slice(&para_tokens[para_index..]);
                force_final_chunk = preserve_sequence;
                break;
            }

            let mut take = capacity;
            let remainder = remaining - take;
            let overlap = config
                .chunk_overlap
                .min(config.chunk_size.saturating_sub(1));

            let tail_size = overlap + remainder;
            if preserve_sequence && tail_size < config.min_chunk_size {
                let shift = config.min_chunk_size - tail_size;
                if current_tokens.len() + take >= config.min_chunk_size + shift {
                    take -= shift;
                }
            }

            current_tokens.extend_from_slice(&para_tokens[para_index..para_index + take]);
            para_index += take;
            emit_current(
                current_offset + para_index,
                &mut chunks,
                &mut current_tokens,
                &mut chunk_start_offset,
                &mut force_final_chunk,
            );
            force_final_chunk = preserve_sequence;
        }

        current_offset += para_tokens.len();
    }

    if !current_tokens.is_empty() {
        chunks.push(Chunk {
            content: current_tokens.join(" "),
            source: source.to_string(),
            offset: chunk_start_offset,
            index: chunks.len(),
        });
    }

    Ok(chunks)
}

// ---------------------------------------------------------------------------
// Markdown-aware chunking
// ---------------------------------------------------------------------------

static HEADER_RE: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"^(#{1,6})\s+(.+?)\s*$").expect("valid header regex"));
static NORM_NONALPHA_RE: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"[^a-z0-9\s]+").expect("valid nonalpha regex"));
static NORM_WS_RE: Lazy<Regex> = Lazy::new(|| Regex::new(r"\s+").expect("valid ws regex"));

/// A markdown chunk annotated with its header breadcrumb.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MdChunk {
    pub content: String,
    pub source: String,
    pub breadcrumb: String,
    pub start_line: usize,
}

/// Split markdown into header-annotated chunks respecting fenced code blocks,
/// whitespace-token caps, and raw char caps.
pub fn chunk_markdown(
    text: &str,
    source: &str,
    max_section_tokens: usize,
    paragraph_overlap_tokens: usize,
    max_section_chars: usize,
) -> Vec<MdChunk> {
    if text.trim().is_empty() {
        return Vec::new();
    }

    let mut h1: Option<String> = None;
    let mut h2: Option<String> = None;
    let mut h3: Option<String> = None;
    let mut buffered: Vec<&str> = Vec::new();
    let mut sections: Vec<(String, String, usize)> = Vec::new();
    let mut section_start_line: usize = 0;

    let make_breadcrumb = |h1: &Option<String>, h2: &Option<String>, h3: &Option<String>| {
        let mut parts: Vec<&str> = Vec::with_capacity(3);
        if let Some(ref s) = h1 {
            if !s.is_empty() {
                parts.push(s.as_str());
            }
        }
        if let Some(ref s) = h2 {
            if !s.is_empty() {
                parts.push(s.as_str());
            }
        }
        if let Some(ref s) = h3 {
            if !s.is_empty() {
                parts.push(s.as_str());
            }
        }
        if parts.is_empty() {
            if source.is_empty() {
                "(unnamed)".to_string()
            } else {
                source.to_string()
            }
        } else {
            parts.join(" > ")
        }
    };

    let flush = |start_line: usize,
                 buffered: &mut Vec<&str>,
                 sections: &mut Vec<(String, String, usize)>,
                 h1: &Option<String>,
                 h2: &Option<String>,
                 h3: &Option<String>| {
        if buffered.is_empty() {
            return;
        }
        let body = buffered.join("\n").trim().to_string();
        buffered.clear();
        if body.is_empty() {
            return;
        }
        sections.push((make_breadcrumb(h1, h2, h3), body, start_line));
    };

    let mut in_code = false;
    for (lineno, line) in text.lines().enumerate() {
        let stripped = line.trim();
        if stripped.starts_with("```") {
            in_code = !in_code;
            buffered.push(line);
            continue;
        }
        if in_code {
            buffered.push(line);
            continue;
        }
        if let Some(caps) = HEADER_RE.captures(stripped) {
            let level = caps[1].len();
            let title = caps[2].trim().to_string();
            match level {
                1 => {
                    flush(section_start_line, &mut buffered, &mut sections, &h1, &h2, &h3);
                    h1 = Some(title);
                    h2 = None;
                    h3 = None;
                    section_start_line = lineno;
                }
                2 => {
                    flush(section_start_line, &mut buffered, &mut sections, &h1, &h2, &h3);
                    h2 = Some(title);
                    h3 = None;
                    section_start_line = lineno;
                }
                3 => {
                    flush(section_start_line, &mut buffered, &mut sections, &h1, &h2, &h3);
                    h3 = Some(title);
                    section_start_line = lineno;
                }
                _ => buffered.push(line),
            }
        } else {
            buffered.push(line);
        }
    }
    flush(section_start_line, &mut buffered, &mut sections, &h1, &h2, &h3);

    if sections.is_empty() {
        let empty: Option<String> = None;
        let bc = make_breadcrumb(&h1, &empty, &empty);
        sections.push((bc, text.trim().to_string(), 0));
    }

    let over_limit = |tok_count: usize, char_count: usize| {
        tok_count > max_section_tokens || char_count > max_section_chars
    };

    let mut chunks: Vec<MdChunk> = Vec::new();
    for (breadcrumb, body, start_line) in sections {
        let body_tok_count = body.split_whitespace().count();
        let body_char_count = body.chars().count();
        if !over_limit(body_tok_count, body_char_count) {
            chunks.push(MdChunk {
                content: format!("{breadcrumb}\n\n{body}"),
                source: source.to_string(),
                breadcrumb,
                start_line,
            });
            continue;
        }

        let paragraphs: Vec<&str> = body
            .split("\n\n")
            .filter(|p| !p.trim().is_empty())
            .collect();
        let mut window_paragraphs: Vec<String> = Vec::new();
        let mut window_tokens: usize = 0;
        let mut window_chars: usize = 0;

        let emit_window = |window_paragraphs: &mut Vec<String>,
                           window_tokens: &mut usize,
                           window_chars: &mut usize,
                           chunks: &mut Vec<MdChunk>| {
            if window_paragraphs.is_empty() {
                return;
            }
            let chunk_body = window_paragraphs.join("\n\n").trim().to_string();
            chunks.push(MdChunk {
                content: format!("{breadcrumb}\n\n{chunk_body}"),
                source: source.to_string(),
                breadcrumb: breadcrumb.clone(),
                start_line,
            });
            let tail = if paragraph_overlap_tokens > 0 {
                let words: Vec<&str> = chunk_body.split_whitespace().collect();
                let start = words.len().saturating_sub(paragraph_overlap_tokens);
                words[start..].join(" ")
            } else {
                String::new()
            };
            if tail.is_empty() {
                window_paragraphs.clear();
                *window_tokens = 0;
                *window_chars = 0;
            } else {
                *window_tokens = tail.split_whitespace().count();
                *window_chars = tail.chars().count();
                window_paragraphs.clear();
                window_paragraphs.push(tail);
            }
        };

        for para in paragraphs {
            let p_tokens: Vec<&str> = para.split_whitespace().collect();
            let p_chars = para.chars().count();

            if over_limit(p_tokens.len(), p_chars) {
                emit_window(
                    &mut window_paragraphs,
                    &mut window_tokens,
                    &mut window_chars,
                    &mut chunks,
                );
                let char_bound = p_chars > max_section_chars && p_tokens.len() <= max_section_tokens;
                if char_bound {
                    let step_chars = max_section_chars
                        .saturating_sub(paragraph_overlap_tokens * 8)
                        .max(1);
                    let chars: Vec<char> = para.chars().collect();
                    let mut i = 0;
                    while i < chars.len() {
                        let end = (i + max_section_chars).min(chars.len());
                        let piece: String = chars[i..end].iter().collect();
                        chunks.push(MdChunk {
                            content: format!("{breadcrumb}\n\n{piece}"),
                            source: source.to_string(),
                            breadcrumb: breadcrumb.clone(),
                            start_line,
                        });
                        if end >= chars.len() {
                            break;
                        }
                        i += step_chars;
                    }
                } else {
                    let step = max_section_tokens
                        .saturating_sub(paragraph_overlap_tokens)
                        .max(1);
                    let mut i = 0;
                    while i < p_tokens.len() {
                        let end = (i + max_section_tokens).min(p_tokens.len());
                        let mut window_content = p_tokens[i..end].join(" ");
                        if window_content.chars().count() > max_section_chars {
                            window_content = window_content.chars().take(max_section_chars).collect();
                        }
                        chunks.push(MdChunk {
                            content: format!("{breadcrumb}\n\n{window_content}"),
                            source: source.to_string(),
                            breadcrumb: breadcrumb.clone(),
                            start_line,
                        });
                        if end >= p_tokens.len() {
                            break;
                        }
                        i += step;
                    }
                }
                window_paragraphs.clear();
                window_tokens = 0;
                window_chars = 0;
                continue;
            }

            let sep = if window_paragraphs.is_empty() { 0 } else { 2 };
            if !window_paragraphs.is_empty()
                && over_limit(window_tokens + p_tokens.len(), window_chars + p_chars + sep)
            {
                emit_window(
                    &mut window_paragraphs,
                    &mut window_tokens,
                    &mut window_chars,
                    &mut chunks,
                );
            }
            let added_sep = if window_paragraphs.is_empty() { 0 } else { 2 };
            window_paragraphs.push(para.to_string());
            window_tokens += p_tokens.len();
            window_chars += p_chars + added_sep;
        }

        emit_window(
            &mut window_paragraphs,
            &mut window_tokens,
            &mut window_chars,
            &mut chunks,
        );
    }

    chunks
}

// ---------------------------------------------------------------------------
// Cross-file near-duplicate deduplication
// ---------------------------------------------------------------------------

/// A cluster of chunks judged to be near-duplicates of each other.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DuplicateGroup {
    pub kept_index: usize,
    pub kept_source: String,
    pub dropped_indices: Vec<usize>,
    pub dropped_sources: Vec<String>,
    pub distinct_files: usize,
    pub sample_text: String,
}

/// Audit trail for a deduplication pass.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct DedupeReport {
    pub input_count: usize,
    pub output_count: usize,
    pub groups: Vec<DuplicateGroup>,
}

fn strip_breadcrumb(content: &str) -> &str {
    match content.split_once("\n\n") {
        Some((_, body)) => body,
        None => content,
    }
}

fn normalize_text(text: &str) -> String {
    let lower = text.to_lowercase();
    let no_punct = NORM_NONALPHA_RE.replace_all(&lower, " ");
    NORM_WS_RE.replace_all(&no_punct, " ").trim().to_string()
}

fn word_ngrams(text: &str, n: usize) -> HashSet<String> {
    let tokens: Vec<&str> = text.split_whitespace().collect();
    if tokens.is_empty() {
        return HashSet::new();
    }
    if tokens.len() < n {
        let mut set = HashSet::with_capacity(1);
        set.insert(tokens.join("\x1f"));
        return set;
    }
    let mut set = HashSet::with_capacity(tokens.len() - n + 1);
    for window in tokens.windows(n) {
        set.insert(window.join("\x1f"));
    }
    set
}

fn jaccard(a: &HashSet<String>, b: &HashSet<String>) -> f64 {
    if a.is_empty() || b.is_empty() {
        return 0.0;
    }
    let (small, large) = if a.len() <= b.len() { (a, b) } else { (b, a) };
    let inter = small.iter().filter(|x| large.contains(*x)).count();
    if inter == 0 {
        return 0.0;
    }
    let union = a.len() + b.len() - inter;
    inter as f64 / union as f64
}

struct UnionFind {
    parent: Vec<usize>,
}

impl UnionFind {
    fn new(n: usize) -> Self {
        Self {
            parent: (0..n).collect(),
        }
    }

    fn find(&mut self, mut x: usize) -> usize {
        while self.parent[x] != x {
            let grand = self.parent[self.parent[x]];
            self.parent[x] = grand;
            x = grand;
        }
        x
    }

    fn union(&mut self, a: usize, b: usize) {
        let ra = self.find(a);
        let rb = self.find(b);
        if ra != rb {
            self.parent[ra] = rb;
        }
    }
}

fn path_specificity(source: &str) -> (isize, usize, &str) {
    if source.is_empty() {
        return (-1, 0, "");
    }
    let depth = source.matches('/').count() as isize;
    let basename = source.rsplit('/').next().unwrap_or(source);
    (depth, basename.len(), source)
}

/// Drop near-duplicate chunks that recur across at least `min_files_for_dup` distinct files.
pub fn dedupe_chunks(
    chunks: &[MdChunk],
    ngram_n: usize,
    similarity_threshold: f64,
    min_files_for_dup: usize,
) -> (Vec<MdChunk>, DedupeReport) {
    let n = chunks.len();
    if n == 0 {
        return (Vec::new(), DedupeReport::default());
    }

    let chunk_ngrams: Vec<HashSet<String>> = chunks
        .iter()
        .map(|c| word_ngrams(&normalize_text(strip_breadcrumb(&c.content)), ngram_n))
        .collect();

    let mut inverted: HashMap<&str, Vec<usize>> = HashMap::new();
    for (i, ngs) in chunk_ngrams.iter().enumerate() {
        for ng in ngs {
            inverted.entry(ng.as_str()).or_default().push(i);
        }
    }

    const CAP: usize = 200;
    let mut candidate_pairs: HashSet<(usize, usize)> = HashSet::new();
    for ids in inverted.values() {
        if ids.len() < 2 {
            continue;
        }
        let slice = if ids.len() > CAP { &ids[..CAP] } else { ids.as_slice() };
        for i in 0..slice.len() {
            for j in (i + 1)..slice.len() {
                let (mut a, mut b) = (slice[i], slice[j]);
                if a > b {
                    std::mem::swap(&mut a, &mut b);
                }
                candidate_pairs.insert((a, b));
            }
        }
    }

    let mut uf = UnionFind::new(n);
    for (a, b) in candidate_pairs {
        if jaccard(&chunk_ngrams[a], &chunk_ngrams[b]) >= similarity_threshold {
            uf.union(a, b);
        }
    }

    let mut clusters: HashMap<usize, Vec<usize>> = HashMap::new();
    for i in 0..n {
        clusters.entry(uf.find(i)).or_default().push(i);
    }

    let mut keep_mask = vec![true; n];
    let mut report = DedupeReport {
        input_count: n,
        output_count: 0,
        groups: Vec::new(),
    };

    for mut members in clusters.into_values() {
        if members.len() < 2 {
            continue;
        }
        let distinct_files: HashSet<&str> =
            members.iter().map(|&i| chunks[i].source.as_str()).collect();
        if distinct_files.len() < min_files_for_dup {
            continue;
        }

        members.sort_by(|&a, &b| {
            path_specificity(&chunks[b].source).cmp(&path_specificity(&chunks[a].source))
        });
        let kept_idx = members[0];
        let dropped_idxs: Vec<usize> = members[1..].to_vec();
        for &d in &dropped_idxs {
            keep_mask[d] = false;
        }

        let raw_sample = strip_breadcrumb(&chunks[kept_idx].content)
            .trim()
            .replace('\n', " ");
        let sample_text = if raw_sample.chars().count() > 120 {
            let prefix: String = raw_sample.chars().take(120).collect();
            format!("{prefix}...")
        } else {
            raw_sample
        };

        report.groups.push(DuplicateGroup {
            kept_index: kept_idx,
            kept_source: chunks[kept_idx].source.clone(),
            dropped_sources: dropped_idxs
                .iter()
                .map(|&i| chunks[i].source.clone())
                .collect(),
            dropped_indices: dropped_idxs,
            distinct_files: distinct_files.len(),
            sample_text,
        });
    }

    let survivors: Vec<MdChunk> = chunks
        .iter()
        .enumerate()
        .filter_map(|(i, c)| if keep_mask[i] { Some(c.clone()) } else { None })
        .collect();
    report.output_count = survivors.len();
    (survivors, report)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_chunk_text_empty_and_validation() {
        let cfg = ChunkConfig::default();
        assert!(chunk_text("", "a.txt", &cfg).unwrap().is_empty());
        assert!(chunk_text("   \n\n  ", "a.txt", &cfg).unwrap().is_empty());
        let bad = ChunkConfig {
            chunk_size: 0,
            ..Default::default()
        };
        assert!(chunk_text("hello", "a.txt", &bad).is_err());
    }

    #[test]
    fn test_chunk_text_overlap_and_bounds() {
        let words: Vec<String> = (0..25).map(|i| format!("w{i}")).collect();
        let text = words.join(" ");
        let cfg = ChunkConfig {
            chunk_size: 10,
            chunk_overlap: 2,
            min_chunk_size: 3,
        };
        let chunks = chunk_text(&text, "doc", &cfg).unwrap();
        assert_eq!(chunks.len(), 3);
        assert_eq!(chunks[0].offset, 0);
        assert_eq!(chunks[1].offset, 8);
        assert_eq!(chunks[2].offset, 16);
        assert_eq!(chunks[0].index, 0);
        assert_eq!(chunks[2].index, 2);
    }

    #[test]
    fn test_chunk_text_malformed_overlap_makes_progress() {
        let text = "one two three four five six";
        let cfg = ChunkConfig {
            chunk_size: 3,
            chunk_overlap: 10,
            min_chunk_size: 1,
        };
        let chunks = chunk_text(text, "doc", &cfg).unwrap();
        assert!(!chunks.is_empty());
        assert!(chunks.last().unwrap().content.contains("six"));
    }

    #[test]
    fn test_chunk_markdown_ignores_fenced_headers() {
        let md = "# Title\n\n## Setup\n\n```bash\n# comment\necho hi\n```\n\nDone.";
        let chunks = chunk_markdown(md, "guide.md", 500, 50, 4000);
        assert_eq!(chunks.len(), 1);
        assert_eq!(chunks[0].breadcrumb, "Title > Setup");
        assert!(chunks[0].content.contains("# comment"));
    }

    #[test]
    fn test_dedupe_chunks_three_files() {
        let boiler = "Install the package from the official release page and verify checksums before running.";
        let chunks = vec![
            MdChunk {
                content: format!("A\n\n{boiler}"),
                source: "a.md".into(),
                breadcrumb: "A".into(),
                start_line: 0,
            },
            MdChunk {
                content: format!("B\n\n{boiler}"),
                source: "docs/nested/long_guide.md".into(),
                breadcrumb: "B".into(),
                start_line: 0,
            },
            MdChunk {
                content: format!("C\n\n{boiler}"),
                source: "c.md".into(),
                breadcrumb: "C".into(),
                start_line: 0,
            },
            MdChunk {
                content: "Unique\n\nCompletely unique content here about widgets.".into(),
                source: "u.md".into(),
                breadcrumb: "Unique".into(),
                start_line: 0,
            },
        ];
        let (survivors, report) = dedupe_chunks(&chunks, 5, 0.7, 3);
        assert_eq!(report.input_count, 4);
        assert_eq!(report.output_count, 2);
        assert_eq!(report.groups.len(), 1);
        assert_eq!(report.groups[0].kept_source, "docs/nested/long_guide.md");
        assert_eq!(survivors.len(), 2);
    }
}
