import { describe, expect, it } from 'vitest';
import rawBrand from '../../../brand.json';
import { BRAND, getBrand } from './brand';

describe('brand config', () => {
  it('loads single-source brand.json fields cleanly', () => {
    expect(BRAND.display_name).toBe('OpenSolen');
    expect(BRAND.slug).toBe('opensolen');
    expect(BRAND.version).toBe(rawBrand.version);
    expect(BRAND.version).toMatch(/^\d+\.\d+\.\d+/);
    expect(BRAND.executable).toBe('OpenSolen.exe');
    expect(BRAND.env_prefix).toBe('OPENSOLEN');
    expect(BRAND.ipc_header).toBe('X-OpenSolen-IPC-Token');
    expect(BRAND.health_proof_header).toBe('X-OpenSolen-Health-Proof');
    expect(BRAND.bundle_id).toBe('app.opensolen.desktop');
    expect(BRAND.app_data_dir_name).toBe('OpenSolen');
    expect(BRAND.workspace_dir_name).toBe('OpenSolen Workspace');
    expect(BRAND.default_palette).toBe('atelier-clay');
    expect(BRAND.alternate_palette).toBe('doomsday-parchment');
    expect(BRAND.license).toBe('Apache-2.0');
    expect(getBrand()).toBe(BRAND);
    expect(Object.isFrozen(BRAND)).toBe(true);
  });
});
