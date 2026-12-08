// Loads the page's pure music code (the parts of index.html between
// /*<testable>*/ markers) so the tests run the same code the app runs.
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
const parts = [...html.matchAll(/\/\*<testable>\*\/([\s\S]*?)\/\*<\/testable>\*\//g)].map(m => m[1]);
if (parts.length !== 5) throw new Error(`expected 5 testable blocks in index.html, found ${parts.length}`);

const names = ['TYPES', 'SUF', 'STR', 'parseChord', 'cName', 'shift', 'voicing', 'keyVoicing',
  'template', 'VOCAB', 'cos', 'okUrl', 'esc', 'parseChart', 'fromLookup', 'norm'];
export const music = vm.runInNewContext(`${parts.join('\n')}\n;({${names.join(',')}})`);
