/**
 * Multi-provider free API pool & manual model switching helpers for EDITH HUD.
 */
import { authHeaders } from './api';
import { hub } from './phone';

export type BrainProvider = {
  id: string;
  label: string;
  key_name: string;
  requires_env?: string;
  configured: boolean;
  free: boolean;
  signup: string;
  default_model: string;
  active_model: string;
  models: string[];
  priority: number;
  ok: boolean | null;
  ms: number;
  last_error: string;
  cooldown_s: number;
  base_url: string;
};

export type TaskMapModel = {
  provider: string;
  model: string;
  free: boolean;
  configured: boolean;
  ok: boolean | null;
  ms: number;
  cooldown_s: number;
};

export type TaskMapTier = {
  max_tokens: number;
  effort: string | null;
  speed_target_ms: number;
  note: string;
  best: string;
  ready_count: number;
  models: TaskMapModel[];
};

export type TaskMapEntry = {
  id: string;
  label: string;
  goal: string;
  trait: string;
  tiers: Record<'low' | 'medium' | 'high', TaskMapTier>;
};

export type BrainRaceMode = 'hedge' | 'race' | 'sequential';

export type BrainStatus = {
  mode: 'auto' | 'manual';
  race_mode?: BrainRaceMode;
  race_top_n?: number;
  race_stagger_ms?: number;
  connect_timeout_s?: number;
  provider: string;
  model: string;
  openrouter_free_only?: boolean;
  active: {
    provider: string;
    model: string;
    ms: number;
    task?: string;
    intensity?: string;
    score?: number;
    reason?: string;
  };
  order: Array<{ provider: string; model: string }>;
  task_routes?: Record<string, Record<string, string>>;
  task_map?: TaskMapEntry[];
  configured_count: number;
  providers: BrainProvider[];
  results?: Array<{ provider: string; model: string; ok: boolean; ms: number; error: string }>;
};

export async function fetchBrainStatus(): Promise<BrainStatus | null> {
  try {
    const r = await fetch(`${hub()}/v1/edith/brain`, { headers: authHeaders() });
    return r.ok ? ((await r.json()) as BrainStatus) : null;
  } catch {
    return null;
  }
}

export async function setBrainConfig(patch: {
  mode?: 'auto' | 'manual';
  race_mode?: BrainRaceMode;
  provider?: string;
  model?: string;
  reset_health?: boolean;
}): Promise<BrainStatus | null> {
  try {
    const r = await fetch(`${hub()}/v1/edith/brain`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(patch),
    });
    return r.ok ? ((await r.json()) as BrainStatus) : null;
  } catch {
    return null;
  }
}

export async function saveBrainKey(provider: string, key: string): Promise<{ ok: boolean; status?: BrainStatus; error?: string }> {
  try {
    const r = await fetch(`${hub()}/v1/edith/brain/keys`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ provider, key }),
    });
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      return { ok: false, error: d.detail || `HTTP ${r.status}` };
    }
    return { ok: true, status: (await r.json()) as BrainStatus };
  } catch (e) {
    return { ok: false, error: (e as Error).message };
  }
}

export async function probeBrainProviders(provider = ''): Promise<BrainStatus | null> {
  try {
    const r = await fetch(`${hub()}/v1/edith/brain/probe`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ provider }),
    });
    return r.ok ? ((await r.json()) as BrainStatus) : null;
  } catch {
    return null;
  }
}
