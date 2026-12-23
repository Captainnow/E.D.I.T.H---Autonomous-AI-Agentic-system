//! Strict frontmatter validation and tolerant field mapping for `SKILL.md`.
//!
//! Mirrors `edith.skills.parser.SkillParser`.

use serde::Serialize;
use serde_json::{Map, Value};

pub const MAX_NAME_LENGTH: usize = 64;
pub const MAX_DESCRIPTION_LENGTH: usize = 1024;
pub const MAX_COMPATIBILITY_LENGTH: usize = 500;

const SPEC_FIELDS: &[&str] = &[
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
];

const DIRECT_FIELDS: &[&str] = &[
    "version",
    "author",
    "tags",
    "depends",
    "required_capabilities",
    "user_invocable",
    "disable_model_invocation",
];

const OJ_META_FIELDS: &[&str] = &["platforms", "prerequisites"];

#[derive(Debug, Clone, Serialize)]
pub struct ParsedSkillFrontmatter {
    pub name: String,
    pub description: String,
    pub fields: Map<String, Value>,
    pub metadata: Map<String, Value>,
    pub unmapped_keys: Vec<String>,
}

fn validate_name(name: &str) -> Result<(), String> {
    if name != name.to_lowercase() {
        return Err(format!("Skill name '{name}' must be lowercase"));
    }
    if name.starts_with('-') || name.ends_with('-') {
        return Err(format!(
            "Skill name '{name}' must not start or end with a hyphen"
        ));
    }
    if name.contains("--") {
        return Err(format!(
            "Skill name '{name}' must not contain consecutive hyphens"
        ));
    }
    for ch in name.chars() {
        if !(ch.is_alphanumeric() || ch == '-') {
            return Err(format!(
                "Skill name '{name}' contains invalid character '{ch}'; only lowercase alphanumeric and hyphens are allowed"
            ));
        }
    }
    Ok(())
}

/// Validate and normalize a SKILL.md frontmatter JSON object.
pub fn parse_skill_frontmatter(frontmatter: &Map<String, Value>) -> Result<ParsedSkillFrontmatter, String> {
    let name_val = frontmatter
        .get("name")
        .ok_or_else(|| "Missing required field in frontmatter: name".to_string())?;
    let desc_val = frontmatter
        .get("description")
        .ok_or_else(|| "Missing required field in frontmatter: description".to_string())?;

    let name = name_val
        .as_str()
        .ok_or_else(|| "Field 'name' must be a string".to_string())?;
    let description = desc_val
        .as_str()
        .ok_or_else(|| "Field 'description' must be a string".to_string())?;

    let name_len = name.chars().count();
    if name_len == 0 || name_len > MAX_NAME_LENGTH {
        return Err(format!(
            "Field 'name' must be 1-{MAX_NAME_LENGTH} chars, got {name_len}"
        ));
    }
    let desc_len = description.chars().count();
    if desc_len == 0 || desc_len > MAX_DESCRIPTION_LENGTH {
        return Err(format!(
            "Field 'description' must be 1-{MAX_DESCRIPTION_LENGTH} chars, got {desc_len}"
        ));
    }

    validate_name(name)?;

    if let Some(compat) = frontmatter.get("compatibility") {
        if !compat.is_null() {
            let s = compat
                .as_str()
                .ok_or_else(|| "Field 'compatibility' must be a string".to_string())?;
            if s.chars().count() > MAX_COMPATIBILITY_LENGTH {
                return Err(format!(
                    "Field 'compatibility' exceeds {MAX_COMPATIBILITY_LENGTH} chars"
                ));
            }
        }
    }

    let raw_metadata = frontmatter
        .get("metadata")
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();

    let mut oj_meta = raw_metadata
        .get("openjarvis")
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();

    let mut fields = Map::new();
    let mut unmapped = Map::new();
    let mut unmapped_keys = Vec::new();

    for (key, value) in frontmatter {
        if SPEC_FIELDS.contains(&key.as_str()) {
            continue;
        }
        if DIRECT_FIELDS.contains(&key.as_str()) {
            fields.insert(key.clone(), value.clone());
        } else if OJ_META_FIELDS.contains(&key.as_str()) {
            oj_meta.insert(key.clone(), value.clone());
        } else {
            unmapped_keys.push(key.clone());
            unmapped.insert(key.clone(), value.clone());
        }
    }

    // Explicit metadata.openjarvis.* overrides top-level mappings.
    for key in DIRECT_FIELDS {
        if let Some(val) = oj_meta.get(*key) {
            fields.insert((*key).to_string(), val.clone());
        }
    }

    if !unmapped.is_empty() {
        oj_meta.insert("original_frontmatter".to_string(), Value::Object(unmapped));
    }

    let mut metadata = raw_metadata;
    if !oj_meta.is_empty() {
        metadata.insert("openjarvis".to_string(), Value::Object(oj_meta));
    }

    Ok(ParsedSkillFrontmatter {
        name: name.to_string(),
        description: description.to_string(),
        fields,
        metadata,
        unmapped_keys,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn test_missing_required() {
        let map: Map<String, Value> = serde_json::from_value(json!({"description": "x"})).unwrap();
        assert!(parse_skill_frontmatter(&map).unwrap_err().contains("name"));
    }

    #[test]
    fn test_naming_rules() {
        for bad in ["MySkill", "my_skill", "-skill", "skill-", "my--skill"] {
            let map: Map<String, Value> =
                serde_json::from_value(json!({"name": bad, "description": "x"})).unwrap();
            assert!(parse_skill_frontmatter(&map).is_err(), "{bad} should fail");
        }
        let ok: Map<String, Value> =
            serde_json::from_value(json!({"name": "my-skill-123", "description": "x"})).unwrap();
        assert!(parse_skill_frontmatter(&ok).is_ok());
    }

    #[test]
    fn test_tolerant_mapping_and_override() {
        let map: Map<String, Value> = serde_json::from_value(json!({
            "name": "test",
            "description": "x",
            "version": "1.0.0",
            "platforms": ["linux"],
            "weird_field": "abc",
            "metadata": {"openjarvis": {"version": "2.0.0"}}
        }))
        .unwrap();
        let parsed = parse_skill_frontmatter(&map).unwrap();
        assert_eq!(parsed.fields["version"], json!("2.0.0"));
        assert_eq!(parsed.unmapped_keys, vec!["weird_field"]);
        assert_eq!(
            parsed.metadata["openjarvis"]["original_frontmatter"]["weird_field"],
            json!("abc")
        );
        assert_eq!(parsed.metadata["openjarvis"]["platforms"], json!(["linux"]));
    }
}
