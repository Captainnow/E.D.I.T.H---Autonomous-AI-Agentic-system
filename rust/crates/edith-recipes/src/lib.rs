//! EDITH Recipes — composable TOML configs that wire all five primitives.

use serde::{Deserialize, Serialize};
use std::collections::HashMap;

/// A composable recipe that configures the full EDITH stack.
///
/// Mirrors the Python `Recipe` dataclass — every field beyond `name` is optional
/// so that a recipe can specify only the axes it cares about.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Recipe {
    pub name: String,
    #[serde(default)]
    pub description: Option<String>,
    #[serde(default)]
    pub version: Option<String>,
    #[serde(default)]
    pub kind: Option<String>,

    // Intelligence
    #[serde(default)]
    pub model: Option<String>,
    #[serde(default)]
    pub quantization: Option<String>,
    #[serde(default)]
    pub provider: Option<String>,

    // Engine
    #[serde(default)]
    pub engine_key: Option<String>,

    // Agent
    #[serde(default)]
    pub agent_type: Option<String>,
    #[serde(default)]
    pub max_turns: Option<usize>,
    #[serde(default)]
    pub temperature: Option<f64>,
    #[serde(default)]
    pub max_tokens: Option<usize>,
    #[serde(default)]
    pub tools: Option<Vec<String>>,
    #[serde(default)]
    pub system_prompt: Option<String>,

    // Learning / routing
    #[serde(default)]
    pub routing_policy: Option<String>,
    #[serde(default)]
    pub agent_policy: Option<String>,

    // Eval
    #[serde(default)]
    pub eval_suites: Option<Vec<String>>,
    #[serde(default)]
    pub eval_benchmarks: Option<Vec<String>>,

    // Scheduling / operator
    #[serde(default)]
    pub schedule_type: Option<String>,
    #[serde(default)]
    pub schedule_value: Option<String>,
    #[serde(default)]
    pub channels: Option<Vec<String>>,

    // Security
    #[serde(default)]
    pub required_capabilities: Option<Vec<String>>,

    /// Raw TOML table preserved for forward-compat / custom keys.
    #[serde(flatten)]
    pub raw: HashMap<String, serde_json::Value>,
}

impl Recipe {
    /// Convert the recipe into builder kwargs (non-None fields only).
    pub fn to_builder_kwargs(&self) -> HashMap<String, serde_json::Value> {
        let mut map = HashMap::new();

        map.insert("name".into(), serde_json::Value::String(self.name.clone()));

        macro_rules! insert_opt {
            ($field:ident) => {
                if let Some(ref v) = self.$field {
                    if let Ok(val) = serde_json::to_value(v) {
                        map.insert(stringify!($field).to_string(), val);
                    }
                }
            };
        }

        insert_opt!(description);
        insert_opt!(version);
        insert_opt!(kind);
        insert_opt!(model);
        insert_opt!(quantization);
        insert_opt!(provider);
        insert_opt!(engine_key);
        insert_opt!(agent_type);
        insert_opt!(max_turns);
        insert_opt!(temperature);
        insert_opt!(max_tokens);
        insert_opt!(tools);
        insert_opt!(system_prompt);
        insert_opt!(routing_policy);
        insert_opt!(agent_policy);
        insert_opt!(eval_suites);
        insert_opt!(eval_benchmarks);
        insert_opt!(schedule_type);
        insert_opt!(schedule_value);
        insert_opt!(channels);
        insert_opt!(required_capabilities);

        for (k, v) in &self.raw {
            map.entry(k.clone()).or_insert_with(|| v.clone());
        }

        map
    }
}

/// Parse a TOML string into a `Recipe`.
///
/// Supports sectioned recipe files (`[recipe]`, `[intelligence]`, `[engine]`,
/// `[agent]`, `[learning]`, `[eval]`, `[schedule]`, `[channels]`), legacy
/// `[operator]` manifests, and flat recipe tables.
pub fn load_recipe(toml_str: &str) -> Result<Recipe, String> {
    let val: toml::Value =
        toml::from_str(toml_str).map_err(|e| format!("Failed to parse recipe TOML: {e}"))?;
    let json_val =
        serde_json::to_value(&val).map_err(|e| format!("Failed to convert recipe TOML: {e}"))?;

    if let Some(table) = json_val.as_object() {
        let has_sectioned = table.contains_key("recipe")
            || table.contains_key("intelligence")
            || table.contains_key("engine")
            || table.contains_key("agent")
            || table.contains_key("learning")
            || table.contains_key("eval")
            || table.contains_key("schedule")
            || table.contains_key("channels");

        // Legacy [operator] manifest
        if table.contains_key("operator") && !table.contains_key("recipe") {
            let op = table.get("operator").and_then(|v| v.as_object());
            let agent = op
                .and_then(|o| o.get("agent"))
                .and_then(|v| v.as_object());
            let sched = op
                .and_then(|o| o.get("schedule"))
                .and_then(|v| v.as_object());
            let get_str = |m: Option<&serde_json::Map<String, serde_json::Value>>, k: &str| {
                m.and_then(|x| x.get(k))
                    .and_then(|v| v.as_str())
                    .map(|s| s.to_string())
            };
            let sched_val = sched
                .and_then(|s| s.get("value"))
                .or_else(|| op.and_then(|o| o.get("schedule_value")))
                .map(|v| match v {
                    serde_json::Value::String(s) => s.clone(),
                    other => other.to_string(),
                })
                .or_else(|| Some("300".to_string()));
            let raw: HashMap<String, serde_json::Value> =
                table.iter().map(|(k, v)| (k.clone(), v.clone())).collect();
            return Ok(Recipe {
                name: get_str(op, "name").unwrap_or_default(),
                description: get_str(op, "description").or_else(|| Some(String::new())),
                version: get_str(op, "version").or_else(|| Some("0.1.0".to_string())),
                kind: Some("operator".to_string()),
                model: None,
                quantization: None,
                provider: None,
                engine_key: None,
                agent_type: None,
                max_turns: agent
                    .and_then(|a| a.get("max_turns"))
                    .or_else(|| op.and_then(|o| o.get("max_turns")))
                    .and_then(|v| v.as_u64())
                    .map(|n| n as usize)
                    .or(Some(20)),
                temperature: agent
                    .and_then(|a| a.get("temperature"))
                    .or_else(|| op.and_then(|o| o.get("temperature")))
                    .and_then(|v| v.as_f64())
                    .or(Some(0.3)),
                max_tokens: None,
                tools: agent
                    .and_then(|a| a.get("tools"))
                    .or_else(|| op.and_then(|o| o.get("tools")))
                    .and_then(|v| v.as_array())
                    .map(|arr| {
                        arr.iter()
                            .filter_map(|x| x.as_str().map(|s| s.to_string()))
                            .collect()
                    }),
                system_prompt: get_str(agent, "system_prompt")
                    .or_else(|| get_str(op, "system_prompt"))
                    .filter(|s| !s.is_empty()),
                routing_policy: None,
                agent_policy: None,
                eval_suites: None,
                eval_benchmarks: None,
                schedule_type: get_str(sched, "type")
                    .or_else(|| get_str(op, "schedule_type"))
                    .or_else(|| Some("interval".to_string())),
                schedule_value: sched_val,
                channels: None,
                required_capabilities: op
                    .and_then(|o| o.get("required_capabilities"))
                    .and_then(|v| v.as_array())
                    .map(|arr| {
                        arr.iter()
                            .filter_map(|x| x.as_str().map(|s| s.to_string()))
                            .collect()
                    }),
                raw,
            });
        }

        // Sectioned unified recipe format
        if has_sectioned {
            let sec = |name: &str| table.get(name).and_then(|v| v.as_object());
            let get_str = |m: Option<&serde_json::Map<String, serde_json::Value>>, k: &str| {
                m.and_then(|x| x.get(k))
                    .and_then(|v| v.as_str())
                    .map(|s| s.to_string())
            };
            let get_vec = |m: Option<&serde_json::Map<String, serde_json::Value>>, k: &str| {
                m.and_then(|x| x.get(k))
                    .and_then(|v| v.as_array())
                    .map(|arr| {
                        arr.iter()
                            .filter_map(|x| x.as_str().map(|s| s.to_string()))
                            .collect()
                    })
            };

            let r = sec("recipe");
            let intel = sec("intelligence");
            let eng = sec("engine");
            let ag = sec("agent");
            let learn = sec("learning");
            let ev = sec("eval");
            let sched = sec("schedule");
            let chan = sec("channels");

            let mut kind = get_str(r, "kind").unwrap_or_else(|| "discrete".to_string());
            if sched.is_some() && kind == "discrete" {
                kind = "operator".to_string();
            }
            let raw: HashMap<String, serde_json::Value> =
                table.iter().map(|(k, v)| (k.clone(), v.clone())).collect();

            return Ok(Recipe {
                name: get_str(r, "name").unwrap_or_default(),
                description: get_str(r, "description").or_else(|| Some(String::new())),
                version: get_str(r, "version").or_else(|| Some("0.1.0".to_string())),
                kind: Some(kind),
                model: get_str(intel, "model"),
                quantization: get_str(intel, "quantization"),
                provider: get_str(intel, "provider").or_else(|| get_str(eng, "provider")),
                engine_key: get_str(eng, "key"),
                agent_type: get_str(ag, "type"),
                max_turns: ag
                    .and_then(|a| a.get("max_turns"))
                    .and_then(|v| v.as_u64())
                    .map(|n| n as usize),
                temperature: ag
                    .and_then(|a| a.get("temperature"))
                    .and_then(|v| v.as_f64()),
                max_tokens: ag
                    .and_then(|a| a.get("max_tokens"))
                    .and_then(|v| v.as_u64())
                    .map(|n| n as usize),
                tools: get_vec(ag, "tools"),
                system_prompt: get_str(ag, "system_prompt"),
                routing_policy: get_str(learn, "routing"),
                agent_policy: get_str(learn, "agent"),
                eval_suites: get_vec(ev, "suites"),
                eval_benchmarks: get_vec(ev, "benchmarks"),
                schedule_type: get_str(sched, "type"),
                schedule_value: sched.and_then(|s| s.get("value")).map(|v| match v {
                    serde_json::Value::String(s) => s.clone(),
                    other => other.to_string(),
                }),
                channels: get_vec(chan, "output"),
                required_capabilities: get_vec(r, "required_capabilities"),
                raw,
            });
        }
    }

    toml::from_str(toml_str).map_err(|e| format!("Failed to parse recipe TOML: {e}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    const RECIPE_TOML: &str = r#"
name = "coding_assistant"
description = "A coding-focused assistant"
version = "0.1.0"
kind = "assistant"
model = "qwen3:8b"
engine_key = "ollama"
agent_type = "native_react"
max_turns = 10
temperature = 0.7
tools = ["calculator", "code_interpreter", "file_read"]
routing_policy = "heuristic"
"#;

    #[test]
    fn test_load_recipe() {
        let recipe = load_recipe(RECIPE_TOML).expect("should parse");
        assert_eq!(recipe.name, "coding_assistant");
        assert_eq!(recipe.model.as_deref(), Some("qwen3:8b"));
        assert_eq!(recipe.engine_key.as_deref(), Some("ollama"));
        assert_eq!(recipe.agent_type.as_deref(), Some("native_react"));
        assert_eq!(recipe.max_turns, Some(10));
        assert_eq!(recipe.tools.as_ref().map(|t| t.len()), Some(3));
    }

    #[test]
    fn test_to_builder_kwargs() {
        let recipe = load_recipe(RECIPE_TOML).unwrap();
        let kwargs = recipe.to_builder_kwargs();
        assert_eq!(kwargs["name"], serde_json::Value::String("coding_assistant".into()));
        assert_eq!(kwargs["temperature"], serde_json::json!(0.7));
        assert!(kwargs.contains_key("tools"));
        assert!(!kwargs.contains_key("schedule_type"));
    }

    #[test]
    fn test_minimal_recipe() {
        let toml_str = r#"name = "bare""#;
        let recipe = load_recipe(toml_str).expect("minimal recipe should parse");
        assert_eq!(recipe.name, "bare");
        assert!(recipe.model.is_none());
        assert!(recipe.tools.is_none());
        let kwargs = recipe.to_builder_kwargs();
        assert_eq!(kwargs.len(), 1);
    }

    #[test]
    fn test_recipe_with_extra_keys() {
        let toml_str = r#"
name = "extended"
custom_field = "hello"
"#;
        let recipe = load_recipe(toml_str).unwrap();
        assert_eq!(recipe.raw.get("custom_field").unwrap(), &serde_json::json!("hello"));
    }
}
