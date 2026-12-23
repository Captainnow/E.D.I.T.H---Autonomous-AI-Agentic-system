//! PyO3 bindings for skill manifests and verification.

use pyo3::prelude::*;

#[pyclass(name = "SkillManifest")]
pub struct PySkillManifest {
    inner: openjarvis_skills::SkillManifest,
}

#[pymethods]
impl PySkillManifest {
    #[getter]
    fn name(&self) -> &str {
        &self.inner.name
    }

    #[getter]
    fn version(&self) -> &str {
        &self.inner.version
    }

    #[getter]
    fn description(&self) -> &str {
        &self.inner.description
    }

    #[getter]
    fn author(&self) -> &str {
        &self.inner.author
    }

    #[getter]
    fn steps_count(&self) -> usize {
        self.inner.steps.len()
    }

    #[getter]
    fn required_capabilities(&self) -> Vec<String> {
        self.inner.required_capabilities.clone()
    }

    fn to_json(&self) -> String {
        serde_json::to_string(&self.inner).unwrap_or_default()
    }

    fn manifest_bytes(&self) -> Vec<u8> {
        self.inner.manifest_bytes()
    }

    fn verify_signature(&self, public_key_hex: &str) -> bool {
        match parse_public_key_hex(public_key_hex) {
            Some(key_bytes) => openjarvis_skills::verify_signature(&self.inner, &key_bytes),
            None => false,
        }
    }
}

fn parse_public_key_hex(public_key_hex: &str) -> Option<Vec<u8>> {
    if !public_key_hex.len().is_multiple_of(2) {
        return None;
    }
    if !public_key_hex.is_ascii() {
        return None;
    }

    let mut key_bytes = Vec::with_capacity(public_key_hex.len() / 2);
    for i in (0..public_key_hex.len()).step_by(2) {
        match u8::from_str_radix(&public_key_hex[i..i + 2], 16) {
            Ok(byte) => key_bytes.push(byte),
            Err(_) => return None,
        }
    }
    Some(key_bytes)
}

#[pyfunction]
pub fn load_skill(toml_str: &str) -> PyResult<PySkillManifest> {
    let manifest = openjarvis_skills::load_skill(toml_str)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e))?;
    Ok(PySkillManifest { inner: manifest })
}

#[pyfunction]
pub fn build_skill_dependency_graph(skills_json: &str) -> PyResult<String> {
    let skills: std::collections::HashMap<String, openjarvis_skills::SkillDepNode> =
        serde_json::from_str(skills_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    let graph = openjarvis_skills::build_dependency_graph(&skills);
    serde_json::to_string(&graph)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
}

#[pyfunction]
#[pyo3(signature = (skills_json, max_depth=5))]
pub fn validate_skill_dependencies(skills_json: &str, max_depth: usize) -> PyResult<String> {
    let skills: std::collections::HashMap<String, openjarvis_skills::SkillDepNode> =
        serde_json::from_str(skills_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    let res = openjarvis_skills::validate_dependencies(&skills, max_depth);
    serde_json::to_string(&res)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
}

#[pyfunction]
pub fn compute_skill_capability_union(skill_name: &str, skills_json: &str) -> PyResult<Vec<String>> {
    let skills: std::collections::HashMap<String, openjarvis_skills::SkillDepNode> =
        serde_json::from_str(skills_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    Ok(openjarvis_skills::compute_capability_union(
        skill_name, &skills,
    ))
}

#[pyfunction]
#[pyo3(signature = (is_bundled=false, is_workspace=false, has_signature=false, in_index=false))]
pub fn classify_skill_trust_tier(
    is_bundled: bool,
    is_workspace: bool,
    has_signature: bool,
    in_index: bool,
) -> &'static str {
    openjarvis_skills::classify_trust_tier(is_bundled, is_workspace, has_signature, in_index)
}

#[pyfunction]
pub fn validate_skill_capabilities(required: Vec<String>, allowed: Vec<String>) -> Vec<String> {
    let allowed_set: std::collections::HashSet<String> = allowed.into_iter().collect();
    openjarvis_skills::validate_capabilities(&required, &allowed_set)
}

#[pyfunction]
pub fn has_dangerous_skill_capabilities(required: Vec<String>) -> Vec<String> {
    openjarvis_skills::has_dangerous_capabilities(&required)
}

#[pyfunction]
pub fn parse_skill_frontmatter(frontmatter_json: &str) -> PyResult<String> {
    let map: serde_json::Map<String, serde_json::Value> = serde_json::from_str(frontmatter_json)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    let parsed = openjarvis_skills::parse_skill_frontmatter(&map)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e))?;
    serde_json::to_string(&parsed)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
}

#[cfg(test)]
mod tests {
    use super::parse_public_key_hex;

    #[test]
    fn empty_input_returns_empty_vec() {
        assert_eq!(parse_public_key_hex(""), Some(Vec::new()));
    }

    #[test]
    fn valid_hex_decodes() {
        assert_eq!(
            parse_public_key_hex("0a1b2cFF"),
            Some(vec![0x0a, 0x1b, 0x2c, 0xff])
        );
    }

    #[test]
    fn odd_length_rejected_without_panic() {
        // Regression: the pre-fix implementation sliced public_key_hex[i..i+2]
        // on an odd-length string, triggering an out-of-bounds panic and a
        // DoS vector when the input was attacker-controlled.
        assert_eq!(parse_public_key_hex("0"), None);
        assert_eq!(parse_public_key_hex("abc"), None);
        assert_eq!(parse_public_key_hex("0a1b2"), None);
    }

    #[test]
    fn non_hex_chars_rejected() {
        // Pre-fix `filter_map` silently dropped non-hex chars and produced a
        // truncated key, which would also have caused verification surprises.
        assert_eq!(parse_public_key_hex("zz"), None);
        assert_eq!(parse_public_key_hex("0aZZ"), None);
        assert_eq!(parse_public_key_hex("gh"), None);
    }

    #[test]
    fn multibyte_utf8_rejected_without_panic() {
        // Pre-fix indexing public_key_hex[i..i+2] on a non-ASCII string could
        // split a multi-byte UTF-8 codepoint and panic. The ASCII-only check
        // makes the rejection explicit instead of relying on from_str_radix's
        // post-slice error path.
        assert_eq!(parse_public_key_hex("é"), None);
        assert_eq!(parse_public_key_hex("aaé"), None);
    }
}
