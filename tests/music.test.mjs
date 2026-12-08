// Tests for the chord logic in index.html. Run:  node --test tests/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { music as m } from './load_music.mjs';

// values built inside the loaded page code are compared as plain data
const plain = x => JSON.parse(JSON.stringify(x));
const chord = name => plain(m.parseChord(name));
const tones = c => new Set(m.TYPES[c.type].map(i => (c.root + i) % 12));
const toneKey = c => [...tones(c)].sort((a, b) => a - b).join(',');
const everyChord = () => Object.keys(m.TYPES).flatMap(type =>
  Array.from({ length: 12 }, (_, root) => ({ root, type, bass: null })));

test('parseChord reads root, quality and slash bass', () => {
  assert.deepEqual(chord('C'), { root: 0, type: 'maj', bass: null, flat: false });
  assert.deepEqual(chord('F#m7'), { root: 6, type: 'm7', bass: null, flat: false });
  assert.deepEqual(chord('Bb'), { root: 10, type: 'maj', bass: null, flat: true });
  assert.deepEqual(chord('D/F#'), { root: 2, type: 'maj', bass: 6, flat: false });
  assert.deepEqual(chord('Cmaj7/E'), { root: 0, type: 'maj7', bass: 4, flat: false });
  assert.equal(chord('Cadd9').type, 'add9');
  assert.equal(chord('Asus4').type, 'sus4');
  assert.equal(chord('F#m7b5').type, 'm7b5');
});

test('parseChord understands common spellings of the same chord', () => {
  for (const name of ['Cmaj7', 'CM7', 'CΔ', 'Cma7']) assert.equal(chord(name).type, 'maj7', name);
  for (const name of ['Cm', 'Cmin', 'C-']) assert.equal(chord(name).type, 'min', name);
  assert.equal(chord('Dsus').type, 'sus4');
  assert.equal(chord('Cm(maj7)').type, 'mmaj7');
  // extensions the app has no shape for fall back to the nearest chord it knows
  assert.equal(chord('E7#9').type, '7');
  assert.equal(chord('A13').type, '7');
});

test('parseChord rejects text that is not a chord', () => {
  for (const text of ['H', 'N.C.', 'am', 'hello', 'C/', '', 'x2', '|'])
    assert.equal(m.parseChord(text), null, JSON.stringify(text));
});

test('every chord name the app writes can be read back', () => {
  for (const c of everyChord()) for (const flat of [false, true]) {
    const back = m.parseChord(m.cName(c, flat));
    assert.ok(back, m.cName(c, flat));
    assert.deepEqual([back.root, back.type], [c.root, c.type], m.cName(c, flat));
  }
});

test('cName spells black keys as sharps or flats on request', () => {
  const c = { root: 10, type: 'min', bass: 1 };
  assert.equal(m.cName(c, false), 'A#m/C#');
  assert.equal(m.cName(c, true), 'Bbm/Db');
});

test('shift transposes root and bass and wraps around the octave', () => {
  assert.equal(m.cName(m.shift(m.parseChord('D/F#'), 2)), 'E/G#');
  assert.equal(m.cName(m.shift(m.parseChord('C'), -1)), 'B');
  assert.equal(m.cName(m.shift(m.parseChord('Am7'), 12)), 'Am7');
  assert.equal(m.cName(m.shift(m.parseChord('G'), -24)), 'G');
});

test('guitar: the familiar open shapes', () => {
  const frets = name => plain(m.voicing(m.parseChord(name)).frets);
  assert.deepEqual(frets('G'), [3, 2, 0, 0, 0, 3]);
  assert.deepEqual(frets('Am'), [null, 0, 2, 2, 1, 0]);
  assert.deepEqual(frets('D'), [null, null, 0, 2, 3, 2]);
  assert.deepEqual(frets('E'), [0, 2, 2, 1, 0, 0]);
});

test('guitar: every chord gets a playable shape that sounds only chord notes', () => {
  for (const c of everyChord()) {
    const name = m.cName(c);
    const v = m.voicing(c);
    assert.ok(v, `${name} has no shape`);
    assert.equal(v.frets.length, 6, name);
    const played = v.frets.filter(f => f != null);
    assert.ok(played.length >= 3, `${name} uses too few strings`);
    assert.ok(Math.max(...played) <= 15 && Math.min(...played) >= 0, `${name} frets out of range`);
    assert.ok(Math.max(...played.filter(f => f > 0), 0) - Math.min(...played.filter(f => f > 0), 99) <= 4
      || played.every(f => f === 0), `${name} stretches more than 4 frets`);
    const notes = v.frets.map((f, i) => (f == null ? null : (m.STR[i] + f) % 12)).filter(n => n != null);
    for (const n of notes) assert.ok(tones(c).has(n), `${name} sounds a note outside the chord`);
    assert.ok(notes.includes(c.root), `${name} shape is missing its root`);
  }
});

test('keyboard: right hand plays exactly the chord, slash bass goes underneath', () => {
  for (const c of everyChord()) {
    const v = m.keyVoicing(c);
    assert.deepEqual(new Set(v.rh.map(n => n % 12)), tones(c), m.cName(c));
    assert.ok(Math.min(...v.rh) >= 53 && Math.max(...v.rh) <= 84, `${m.cName(c)} is off the drawn keyboard`);
    assert.equal(v.bass, null);
  }
  const slash = m.keyVoicing(m.parseChord('C/E'));
  assert.equal(slash.bass % 12, 4);
  assert.ok(slash.bass < Math.min(...slash.rh));
});

test('detection templates are unit length', () => {
  for (const { c, t } of m.VOCAB) {
    const len = Math.hypot(...t);
    assert.ok(Math.abs(len - 1) < 1e-5, m.cName(c));
    assert.ok(Math.abs(m.cos(t, t) - 1) < 1e-5, m.cName(c));
  }
});

test('detection names every chord in its vocabulary from that chord\'s own notes', () => {
  assert.equal(m.VOCAB.length, 96);
  for (const target of m.VOCAB) {
    const chroma = new Float32Array(12);
    for (const pc of tones(target.c)) chroma[pc] = 1;
    let best = null, bestScore = -Infinity;
    for (const v of m.VOCAB) {
      const score = m.cos(chroma, v.t) - v.pen;
      if (score > bestScore) { bestScore = score; best = v; }
    }
    // Csus2 and Gsus4 are the same three notes, so compare notes, not names
    assert.equal(toneKey(best.c), toneKey(target.c), `${m.cName(target.c)} heard as ${m.cName(best.c)}`);
  }
});

test('detection: C major notes score C above its close relatives', () => {
  const chroma = new Float32Array(12);
  for (const pc of [0, 4, 7]) chroma[pc] = 1;
  const score = name => {
    const c = m.parseChord(name);
    const v = m.VOCAB.find(x => x.c.root === c.root && x.c.type === c.type);
    return m.cos(chroma, v.t) - v.pen;
  };
  for (const other of ['Am', 'Em', 'C7', 'Cmaj7', 'Am7', 'G', 'F'])
    assert.ok(score('C') > score(other), `C should beat ${other}`);
});

const SHEET = [
  '{title: Test Song}', '{capo: 2}',
  '[Verse]', 'Am   C   D   F', 'A long time ago',
  'Chorus:', '[C]Hello [G]world', '| G | D | x2', '[Am]', 'Bb F',
].join('\n');

test('parseChart splits a sheet into sections, chords and lyrics', () => {
  const chart = m.parseChart(SHEET);
  const view = chart.sections.map(s => [s.name, s.lines.map(l => (l.ly != null ? `lyric:${l.ly}` : l.ch.map(t => t.text).join(' ')))]);
  assert.deepEqual(plain(view), [
    ['Verse', ['Am C D F', 'lyric:A long time ago']],
    ['Chorus', ['C G', 'lyric:Hello world', '| G | D | x2', 'Am', 'Bb F']],
  ]);
  assert.deepEqual(plain(chart.meta), { title: 'Test Song', capo: '2' });
  assert.equal(chart.flat, true);
});

test('parseChart lists chords in playing order, skipping bars and repeat marks', () => {
  const chart = m.parseChart(SHEET);
  assert.deepEqual(plain(chart.seq.map(c => m.cName(c, true))), ['Am', 'C', 'D', 'F', 'C', 'G', 'G', 'D', 'Am', 'Bb', 'F']);
  // each chord token points at its place in that order
  const indexes = chart.sections.flatMap(s => s.lines).flatMap(l => l.ch || []).filter(t => t.c).map(t => t.i);
  assert.deepEqual(plain(indexes), [...chart.seq.keys()]);
});

test('parseChart keeps inline chords above the word they belong to', () => {
  const chart = m.parseChart('[C]Hello [G]world');
  const [chords, lyric] = chart.sections[0].lines;
  assert.equal(lyric.ly, 'Hello world');
  const g = chords.ch.find(t => t.text === 'G');
  assert.equal(g.at, lyric.ly.indexOf('world'));
});

test('parseChart does not mistake lyrics for chords', () => {
  const chart = m.parseChart('A day in the life\nI Am the one\nBe a good dog');
  assert.equal(chart.seq.length, 0);
  assert.ok(chart.sections[0].lines.every(l => l.ly != null));
});

test('a looked-up song survives the trip into chart text and back', () => {
  const lookup = { sections: [
    { name: 'Intro', lines: ['Em7 G'] },
    { name: 'Verse', lines: ['Em7 G Dsus4 A7sus4', 'Cadd9 Dsus4 A7sus4'] },
  ] };
  const chart = m.parseChart(m.fromLookup(lookup));
  assert.deepEqual(plain(chart.sections.map(s => s.name)), ['Intro', 'Verse']);
  assert.deepEqual(plain(chart.seq.map(c => m.cName(c))), ['Em7', 'G', 'Em7', 'G', 'Dsus4', 'A7sus4', 'Cadd9', 'Dsus4', 'A7sus4']);
});

test('norm makes song titles comparable', () => {
  assert.equal(m.norm('Truisms 4 Dummies! — Héadache'), 'truisms 4 dummies héadache');
  assert.equal(m.norm("  Don't   Stop  "), 'don t stop');
  assert.equal(m.norm(null), '');
});

test('only real web links become clickable; text is escaped for the page', () => {
  assert.equal(m.okUrl({ url: 'https://example.com/a' }), true);
  assert.equal(m.okUrl({ url: 'HTTP://example.com' }), true);
  for (const bad of [{ url: 'javascript:alert(1)' }, { url: 'data:text/html,x' }, { url: '//example.com' }, {}, null])
    assert.equal(m.okUrl(bad), false, JSON.stringify(bad));
  assert.equal(m.esc(`<a href="x" onclick='y'>&`), '&lt;a href=&quot;x&quot; onclick=&#39;y&#39;&gt;&amp;');
});
