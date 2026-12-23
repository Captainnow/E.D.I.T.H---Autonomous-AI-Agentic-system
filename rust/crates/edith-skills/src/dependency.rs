//! Skill dependency graph validation, topological sort, transitive capability
//! union, and trust/capability security classification.
//!
//! Mirrors `edith.skills.dependency` and `edith.skills.security`.

use serde::{Deserialize, Serialize};
use std::collections::{BTreeSet, HashMap, HashSet, VecDeque};

/// Capabilities considered dangerous for skill review/gating.
pub const DANGEROUS_CAPABILITIES: &[&str] =
    &["shell:execute", "network:listen", "filesystem:write"];

/// Minimal node representation passed from Python for dependency analysis.
#[derive(Debug, Clone, Deserialize)]
pub struct SkillDepNode {
    #[serde(default)]
    pub depends: Vec<String>,
    #[serde(default)]
    pub step_skill_names: Vec<String>,
    #[serde(default)]
    pub required_capabilities: Vec<String>,
}

/// Validation result for `validate_dependencies`.
#[derive(Debug, Clone, Serialize)]
#[serde(tag = "status", rename_all = "snake_case")]
pub enum DependencyValidation {
    Ok { order: Vec<String> },
    Cycle { message: String, skills: Vec<String> },
    DepthExceeded { message: String },
}

/// Build the directed dependency graph restricted to skills present in `skills`.
pub fn build_dependency_graph(
    skills: &HashMap<String, SkillDepNode>,
) -> HashMap<String, BTreeSet<String>> {
    let mut graph: HashMap<String, BTreeSet<String>> = skills
        .keys()
        .map(|k| (k.clone(), BTreeSet::new()))
        .collect();

    for (name, node) in skills {
        let deps = graph.get_mut(name).expect("key exists");
        for dep in &node.depends {
            if skills.contains_key(dep) {
                deps.insert(dep.clone());
            }
        }
        for step_skill in &node.step_skill_names {
            if !step_skill.is_empty() && skills.contains_key(step_skill) {
                deps.insert(step_skill.clone());
            }
        }
    }
    graph
}

/// Validate skill dependencies (Kahn's algorithm + DFS depth limit).
pub fn validate_dependencies(
    skills: &HashMap<String, SkillDepNode>,
    max_depth: usize,
) -> DependencyValidation {
    let graph = build_dependency_graph(skills);

    let mut reverse: HashMap<String, Vec<String>> =
        graph.keys().map(|k| (k.clone(), Vec::new())).collect();
    let mut in_degree: HashMap<String, usize> = HashMap::with_capacity(graph.len());

    for (name, deps) in &graph {
        in_degree.insert(name.clone(), deps.len());
        for dep in deps {
            if let Some(rev) = reverse.get_mut(dep) {
                rev.push(name.clone());
            }
        }
    }

    let mut queue: VecDeque<String> = in_degree
        .iter()
        .filter(|(_, &deg)| deg == 0)
        .map(|(k, _)| k.clone())
        .collect();
    let mut order: Vec<String> = Vec::with_capacity(graph.len());

    while let Some(node) = queue.pop_front() {
        order.push(node.clone());
        if let Some(dependents) = reverse.get(&node) {
            for dep in dependents {
                if let Some(d) = in_degree.get_mut(dep) {
                    *d -= 1;
                    if *d == 0 {
                        queue.push_back(dep.clone());
                    }
                }
            }
        }
    }

    if order.len() != graph.len() {
        let ordered_set: HashSet<&str> = order.iter().map(String::as_str).collect();
        let mut cyclic: Vec<String> = graph
            .keys()
            .filter(|k| !ordered_set.contains(k.as_str()))
            .cloned()
            .collect();
        cyclic.sort();
        let msg = format!(
            "Cycle detected in skill dependency graph. Skills involved: {:?}",
            cyclic
        );
        return DependencyValidation::Cycle {
            message: msg,
            skills: cyclic,
        };
    }

    let mut depth_cache: HashMap<String, usize> = HashMap::with_capacity(graph.len());
    fn calc_depth(
        name: &str,
        graph: &HashMap<String, BTreeSet<String>>,
        cache: &mut HashMap<String, usize>,
    ) -> usize {
        if let Some(&cached) = cache.get(name) {
            return cached;
        }
        let max_child = graph
            .get(name)
            .map(|deps| {
                deps.iter()
                    .map(|d| calc_depth(d, graph, cache))
                    .max()
                    .unwrap_or(0)
            })
            .unwrap_or(0);
        let depth = max_child + 1;
        cache.insert(name.to_string(), depth);
        depth
    }

    for name in graph.keys() {
        let d = calc_depth(name, &graph, &mut depth_cache);
        if d > max_depth {
            return DependencyValidation::DepthExceeded {
                message: format!("Skill '{name}' depth {d} exceeds max_depth={max_depth}"),
            };
        }
    }

    DependencyValidation::Ok { order }
}

/// Compute transitive union of `required_capabilities` preserving first-seen order.
pub fn compute_capability_union(
    skill_name: &str,
    skills: &HashMap<String, SkillDepNode>,
) -> Vec<String> {
    if !skills.contains_key(skill_name) {
        return Vec::new();
    }
    let graph = build_dependency_graph(skills);
    let mut seen_skills: HashSet<String> = HashSet::new();
    let mut seen_caps: HashSet<String> = HashSet::new();
    let mut caps_ordered: Vec<String> = Vec::new();

    fn dfs(
        name: &str,
        skills: &HashMap<String, SkillDepNode>,
        graph: &HashMap<String, BTreeSet<String>>,
        seen_skills: &mut HashSet<String>,
        seen_caps: &mut HashSet<String>,
        caps_ordered: &mut Vec<String>,
    ) {
        if !seen_skills.insert(name.to_string()) {
            return;
        }
        if let Some(node) = skills.get(name) {
            for cap in &node.required_capabilities {
                if seen_caps.insert(cap.clone()) {
                    caps_ordered.push(cap.clone());
                }
            }
        }
        if let Some(deps) = graph.get(name) {
            for dep in deps {
                dfs(dep, skills, graph, seen_skills, seen_caps, caps_ordered);
            }
        }
    }

    dfs(
        skill_name,
        skills,
        &graph,
        &mut seen_skills,
        &mut seen_caps,
        &mut caps_ordered,
    );
    caps_ordered
}

/// Classify a skill's trust tier based on provenance flags.
pub fn classify_trust_tier(
    is_bundled: bool,
    is_workspace: bool,
    has_signature: bool,
    in_index: bool,
) -> &'static str {
    if is_bundled {
        "bundled"
    } else if is_workspace {
        "workspace"
    } else if has_signature && in_index {
        "indexed"
    } else {
        "unreviewed"
    }
}

/// Return capabilities in `required` that are missing from `allowed`.
pub fn validate_capabilities(required: &[String], allowed: &HashSet<String>) -> Vec<String> {
    required
        .iter()
        .filter(|cap| !allowed.contains(cap.as_str()))
        .cloned()
        .collect()
}

/// Return the subset of `required` that are classified as dangerous.
pub fn has_dangerous_capabilities(required: &[String]) -> Vec<String> {
    required
        .iter()
        .filter(|cap| DANGEROUS_CAPABILITIES.contains(&cap.as_str()))
        .cloned()
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn node(depends: &[&str], caps: &[&str]) -> SkillDepNode {
        SkillDepNode {
            depends: depends.iter().map(|s| (*s).to_string()).collect(),
            step_skill_names: Vec::new(),
            required_capabilities: caps.iter().map(|s| (*s).to_string()).collect(),
        }
    }

    #[test]
    fn test_validate_dependencies_ok() {
        let mut skills = HashMap::new();
        skills.insert("base".into(), node(&[], &["net"]));
        skills.insert("app".into(), node(&["base"], &["fs"]));
        match validate_dependencies(&skills, 5) {
            DependencyValidation::Ok { order } => {
                assert_eq!(order, vec!["base", "app"]);
            }
            other => panic!("expected Ok, got {other:?}"),
        }
    }

    #[test]
    fn test_validate_dependencies_cycle() {
        let mut skills = HashMap::new();
        skills.insert("a".into(), node(&["b"], &[]));
        skills.insert("b".into(), node(&["a"], &[]));
        match validate_dependencies(&skills, 5) {
            DependencyValidation::Cycle { skills: cyc, .. } => {
                assert_eq!(cyc, vec!["a", "b"]);
            }
            other => panic!("expected Cycle, got {other:?}"),
        }
    }

    #[test]
    fn test_validate_dependencies_depth_exceeded() {
        let mut skills = HashMap::new();
        skills.insert("a".into(), node(&[], &[]));
        skills.insert("b".into(), node(&["a"], &[]));
        skills.insert("c".into(), node(&["b"], &[]));
        assert!(matches!(
            validate_dependencies(&skills, 2),
            DependencyValidation::DepthExceeded { .. }
        ));
    }

    #[test]
    fn test_capability_union_dedup_order() {
        let mut skills = HashMap::new();
        skills.insert("a".into(), node(&["b"], &["cap1", "cap2"]));
        skills.insert("b".into(), node(&[], &["cap2", "cap3"]));
        assert_eq!(
            compute_capability_union("a", &skills),
            vec!["cap1", "cap2", "cap3"]
        );
    }

    #[test]
    fn test_trust_tier_priority() {
        assert_eq!(classify_trust_tier(true, true, true, true), "bundled");
        assert_eq!(classify_trust_tier(false, true, true, true), "workspace");
        assert_eq!(classify_trust_tier(false, false, true, true), "indexed");
        assert_eq!(classify_trust_tier(false, false, true, false), "unreviewed");
    }

    #[test]
    fn test_dangerous_and_validate_capabilities() {
        let req = vec!["shell:execute".into(), "read".into()];
        assert_eq!(has_dangerous_capabilities(&req), vec!["shell:execute"]);
        let allowed: HashSet<String> = ["read".to_string()].into_iter().collect();
        assert_eq!(validate_capabilities(&req, &allowed), vec!["shell:execute"]);
    }
}
