import assert from 'node:assert/strict';
import test from 'node:test';
import { isSolutionImage, readSolutionFile, solutionText } from '../src/solution-files.js';

test('passes a text solution and optional comment through the current API text field', async () => {
  const file = new File(['Подставлю t = x².'], 'решение.md', { type: 'text/markdown' });
  const attachment = await readSolutionFile(file);
  assert.equal(attachment.file, file);
  assert.equal(attachment.text, 'Подставлю t = x².');
  assert.equal(solutionText('', attachment), 'Подставлю t = x².');
  assert.equal(solutionText('Мой первый шаг', attachment), 'Мой первый шаг\n\nПодставлю t = x².');
});

test('keeps images as attachments and bounds text sent to API v1', async () => {
  const file = new File([new Uint8Array([1, 2, 3])], 'photo.JPG', { type: 'image/jpeg' });
  const attachment = await readSolutionFile(file);
  assert.equal(isSolutionImage(attachment.file), true);
  assert.equal(attachment.text, '');
  assert.equal(solutionText('Обосновываю замену переменной', attachment), 'Обосновываю замену переменной');
  assert.throws(() => solutionText('А'.repeat(3999), { text: 'ещё' }), /4000/u);
  await assert.rejects(readSolutionFile(new File(['x'], 'solution.svg')), /JPG/u);
  await assert.rejects(readSolutionFile(new File([], 'solution.png')), /пуст/u);
});
