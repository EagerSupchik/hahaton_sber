import { MAX_TEXT } from './study.js';

export const SOLUTION_TYPES = '.jpg,.jpeg,.png,.webp,.gif,.avif,.pdf,.txt,.md';
const SUPPORTED_EXTENSION = /\.(jpe?g|png|webp|gif|avif|pdf|txt|md)$/iu;
const IMAGE_EXTENSION = /\.(jpe?g|png|webp|gif|avif)$/iu;

export function isSolutionImage(file) {
  return IMAGE_EXTENSION.test(file.name);
}

export async function readSolutionFile(file) {
  if (!SUPPORTED_EXTENSION.test(file.name)) throw new Error('Выбери изображение JPG, PNG, WebP, GIF, AVIF либо файл PDF, TXT или Markdown.');
  if (!file.size) throw new Error('Файл пуст. Выбери другой файл.');
  if (file.size > 10 * 1024 * 1024) throw new Error('Выбери файл размером до 10 МБ.');
  if (!/\.(txt|md)$/iu.test(file.name)) return { file, text: '' };

  let text;
  try { text = (await file.text()).trim(); }
  catch { throw new Error('Не удалось прочитать файл. Попробуй снова или вставь решение в чат.'); }
  if (!text || /[\u0000\uFFFD]/u.test(text)) throw new Error('Выбери текстовый файл с решением в кодировке UTF-8.');
  if (Array.from(text).length > MAX_TEXT) throw new Error(`В текстовом решении может быть до ${MAX_TEXT} символов.`);
  return { file, text };
}

export function solutionText(draft, attachment) {
  const text = [draft.trim(), attachment?.text].filter(Boolean).join('\n\n');
  if (Array.from(text).length > MAX_TEXT) throw new Error(`Решение и комментарий вместе должны быть не длиннее ${MAX_TEXT} символов.`);
  return text;
}

async function solutionStore(mode, action) {
  const database = await new Promise((resolve, reject) => {
    const request = indexedDB.open('shag.solution-files', 1);
    request.onupgradeneeded = () => {
      const store = request.result.createObjectStore('attachments', { keyPath: ['sessionId', 'index'] });
      store.createIndex('sessionId', 'sessionId');
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

  try {
    return await new Promise((resolve, reject) => {
      const transaction = database.transaction('attachments', mode);
      const request = action(transaction.objectStore('attachments'));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    database.close();
  }
}

export function saveSolutionFile(record) {
  return solutionStore('readwrite', store => store.put(record));
}

export function loadSolutionFiles(sessionId) {
  return solutionStore('readonly', store => store.index('sessionId').getAll(sessionId));
}
