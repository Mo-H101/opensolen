//! Single-source brand configuration embedded at compile time from `brand.json`.

use std::sync::OnceLock;

use serde::Deserialize;

const RAW_BRAND_JSON: &str = include_str!("../../../brand.json");

fn default_version() -> String {
    "2.1.1".to_string()
}

fn default_executable() -> String {
    "OpenSolen.exe".to_string()
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct BrandConfig {
    pub display_name: String,
    pub slug: String,
    #[serde(default = "default_version")]
    pub version: String,
    #[serde(default = "default_executable")]
    pub executable: String,
    pub env_prefix: String,
    pub ipc_header: String,
    pub health_proof_header: String,
    pub bundle_id: String,
    pub app_data_dir_name: String,
    pub workspace_dir_name: String,
    pub default_palette: String,
    pub alternate_palette: String,
    pub license: String,
}

static BRAND: OnceLock<BrandConfig> = OnceLock::new();

pub fn load_brand() -> BrandConfig {
    serde_json::from_str(RAW_BRAND_JSON).expect("embedded brand.json must be valid BrandConfig JSON")
}

pub fn brand() -> &'static BrandConfig {
    BRAND.get_or_init(load_brand)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn embedded_brand_matches_brand_json_fields() {
        let cfg = brand();
        let raw: serde_json::Value =
            serde_json::from_str(RAW_BRAND_JSON).expect("brand.json must be valid JSON");
        let expected_version = raw["version"].as_str().expect("brand.json version string");
        assert_eq!(cfg.display_name, "OpenSolen");
        assert_eq!(cfg.slug, "opensolen");
        assert_eq!(cfg.version, expected_version);
        assert!(!cfg.version.is_empty());
        assert_eq!(cfg.executable, "OpenSolen.exe");
        assert_eq!(cfg.env_prefix, "OPENSOLEN");
        assert_eq!(cfg.ipc_header, "X-OpenSolen-IPC-Token");
        assert_eq!(cfg.health_proof_header, "X-OpenSolen-Health-Proof");
        assert_eq!(cfg.bundle_id, "app.opensolen.desktop");
        assert_eq!(cfg.app_data_dir_name, "OpenSolen");
        assert_eq!(cfg.workspace_dir_name, "OpenSolen Workspace");
        assert_eq!(cfg.default_palette, "atelier-clay");
        assert_eq!(cfg.alternate_palette, "doomsday-parchment");
        assert_eq!(cfg.license, "Apache-2.0");
    }

    #[test]
    fn load_brand_returns_identical_singleton_values() {
        assert_eq!(load_brand(), *brand());
    }
}
