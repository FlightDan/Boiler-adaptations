import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const source = await readFile(new URL('./index.js', import.meta.url), 'utf8');
const text = source.slice(source.indexOf('const panelText = {'), source.indexOf('export default'));
const moduleUrl = 'data:text/javascript;base64,' + Buffer.from(text).toString('base64');
const { enrollmentPrompt } = await import(moduleUrl);
assert.match(enrollmentPrompt({result: 'identifying'}, 'zh'), /身份验证/);
assert.match(enrollmentPrompt({result: 'ready'}, 'zh'), /轻触传感器/);
assert.match(enrollmentPrompt({result: 'identifying'}, 'en'), /authentication/);
assert.match(enrollmentPrompt({result: 'ready'}, 'en'), /Touch the sensor/);
assert.match(enrollmentPrompt({result: 'sampling', samples: 1, total: 8, guided: true}, 'zh'), /抬起/);
console.log('Chinese and English enrollment prompts passed');
