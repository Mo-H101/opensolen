import rawBrand from '../../../brand.json';

export interface BrandConfig {
  readonly display_name: string;
  readonly slug: string;
  readonly version: string;
  readonly executable: string;
  readonly env_prefix: string;
  readonly ipc_header: string;
  readonly health_proof_header: string;
  readonly bundle_id: string;
  readonly app_data_dir_name: string;
  readonly workspace_dir_name: string;
  readonly default_palette: string;
  readonly alternate_palette: string;
  readonly license: string;
}

export const BRAND: BrandConfig = Object.freeze({
  display_name: rawBrand.display_name,
  slug: rawBrand.slug,
  version: rawBrand.version,
  executable: rawBrand.executable,
  env_prefix: rawBrand.env_prefix,
  ipc_header: rawBrand.ipc_header,
  health_proof_header: rawBrand.health_proof_header,
  bundle_id: rawBrand.bundle_id,
  app_data_dir_name: rawBrand.app_data_dir_name,
  workspace_dir_name: rawBrand.workspace_dir_name,
  default_palette: rawBrand.default_palette,
  alternate_palette: rawBrand.alternate_palette,
  license: rawBrand.license,
});

export function getBrand(): BrandConfig {
  return BRAND;
}
