export async function request(path, body, studyKey) {
  let response;
  try {
    const headers = studyKey ? { 'X-Study-Key': studyKey } : {};
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    response = await fetch(path, { method: body === undefined ? 'GET' : 'POST', headers,
      body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new Error('Не удалось связаться с сервером. Проверь подключение и попробуй снова.');
  }

  const data = await response.json().catch(() => null);
  if (response.ok && data && typeof data === 'object') return data;

  const error = new Error(typeof data?.error === 'string' ? data.error :
    response.ok ? 'Сервер вернул ответ в неожиданном формате.' : `Сервер не выполнил запрос (${response.status}).`);
  error.status = response.status;
  throw error;
}

export function createSession(body) {
  return request('/api/sessions', body);
}

export function getSession(id) {
  return request(`/api/sessions/${encodeURIComponent(id)}`);
}

export function sendMessage(id, body) {
  return request(`/api/sessions/${encodeURIComponent(id)}/messages`, body);
}

export function generateExercise(topic, difficulty, previousFormula) {
  return request('/api/ai/tasks', { topic, difficulty, ...(previousFormula ? { previous_formula: previousFormula } : {}) });
}

export function generateAssessment(studyKey, body) {
  return request('/api/ai/assessments', body, studyKey);
}

export function getGeneratedAssessment(studyKey, id) {
  return request(`/api/ai/assessments/${encodeURIComponent(id)}`, undefined, studyKey);
}

export function submitGeneratedAssessment(studyKey, id, body) {
  return request(`/api/ai/assessments/${encodeURIComponent(id)}/submissions`, body, studyKey);
}

export function createRequestId() {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

const STORAGE = 'shag.chats.v2';
const LEGACY_STORAGE = 'shag.sessions.v1';

export function readChats(profileId = 'local') {
  try {
    const stored = localStorage.getItem(`${STORAGE}.${profileId}`) ?? (profileId === 'local' ? localStorage.getItem(STORAGE) : null);
    const items = JSON.parse(stored ?? (profileId === 'local' ? localStorage.getItem(LEGACY_STORAGE) : null) ?? '[]');
    if (!Array.isArray(items)) return [];
    return items.flatMap(item => {
      if (typeof item?.id !== 'string' || typeof item.title !== 'string') return [];
      if (stored === null) return [{ id: item.id, title: item.title, lessons: [{ id: item.id }] }];
      const lessons = Array.isArray(item.lessons) ? item.lessons.filter(lesson => typeof lesson?.id === 'string') : [];
      return lessons.length ? [{ ...item, lessons }] : [];
    });
  } catch {
    return [];
  }
}

export function saveChats(chats, profileId = 'local') {
  try {
    localStorage.setItem(`${STORAGE}.${profileId}`, JSON.stringify(chats));
  } catch {
    // The current chat still works if browser storage is unavailable.
  }
}
