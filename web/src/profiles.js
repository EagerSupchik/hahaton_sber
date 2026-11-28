const STORAGE = 'shag.platform.v1';
export const DEFAULT_PROFILE = 'local';

export const THEMES = [
  { id: 'light', title: 'Светлая' }, { id: 'paper', title: 'Бумага' },
  { id: 'dark', title: 'Сумерки' }, { id: 'night', title: 'Ночь' }, { id: 'system', title: 'Как в системе' },
];

export function newProfile(id, name, theme = 'light') {
  return { id, name, theme, solved: {}, attempts: [], drafts: {} };
}

export function readProfiles() {
  try {
    const state = JSON.parse(localStorage.getItem(STORAGE));
    const profiles = state?.profiles?.flatMap(profile => typeof profile?.id === 'string' && typeof profile.name === 'string' ? [
      { ...newProfile(profile.id, profile.name), ...profile },
    ] : []);
    if (profiles?.length) return {
      profiles, active: profiles.some(profile => profile.id === state.active) ? state.active : profiles[0].id,
    };
  } catch {
    // Fall back to the local profile if storage is unavailable.
  }
  return { profiles: [newProfile(DEFAULT_PROFILE, 'Гость')], active: DEFAULT_PROFILE };
}

export function saveProfiles(state) {
  try { localStorage.setItem(STORAGE, JSON.stringify(state)); }
  catch { /* The current view remains usable. */ }
}
