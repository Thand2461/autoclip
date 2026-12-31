const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')
const L = loadTs(path.join(__dirname, '../src/features/folderEdit/layout.ts'), { './api': {} })
const near = (a, b, message) => assert.ok(Math.abs(a - b) < 0.002, message || `${a} is not ${b}`)
const plain = value => JSON.parse(JSON.stringify(value))

const caption = (start, end, text, words) => ({ start, end, text, words: words ?? null })
const scenes = [
  { id: 'a', clip: 'c1', start: 0, end: 6, headline: 'Giá', captions: [caption(0, 3, 'một hai ba'), caption(4, 6, 'bốn năm')], picture: { start: 1, end: 3, query: '', file: 'x.jpg' } },
  { id: 'b', clip: 'c2', start: 10, end: 14, headline: '', captions: [caption(10, 14, 'sáu bảy tám chín', [[10, 11], [11, 12], [12, 13], [13, 14]])], sounds: [{ name: 'pop', at: 1 }, { name: 'hit', at: 3 }] },
]
// The first scene had a silence of one second removed, and its cut moved a little.
const rendered = [
  { id: 'a', clip: 'c1', start: 0, end: 6, parts: [[0.05, 3], [4, 6.05]], sounds: [{ name: 'hit', at: 0.05 }] },
  { id: 'b', clip: 'c2', start: 10, end: 14, parts: [[10, 14]], sounds: [] },
]

test('places scenes by what the last render kept', () => {
  const placed = L.place(scenes, rendered)
  near(placed[0].length, 5)
  near(placed[1].start, 5)
  near(L.totalOf(placed), 9)
  near(L.toScene(placed[0].parts, 4), 2.95)
  near(L.toSource(placed[0].parts, 3.95), 5)
  assert.deepEqual(plain(L.partsOf(scenes[0], [])), [[0, 6]])
  near(L.lengthOf(L.partsOf({ ...scenes[0], end: 8 }, rendered)), 7)
  near(L.lengthOf(L.partsOf({ ...scenes[0], start: 3.5 }, rendered)), 2.05)
})

test('follows a moment into another order, and knows when it is gone', () => {
  const old = L.asPlaced(rendered)
  const swapped = L.place(L.move(scenes, 0, 1), rendered)
  near(L.follow(old, swapped, 1), 5)
  near(L.follow(swapped, old, 1), 6)
  assert.equal(L.follow(old, L.place([scenes[1]], rendered), 1), null)
})

test('trimming keeps captions and pictures inside, and uncovers speech', () => {
  const lines = [caption(0, 3, 'một hai ba'), caption(4, 6, 'bốn năm'), { start: 6.2, end: 8, text: 'mười lăm', words: [{ start: 6.2, end: 7, text: 'mười' }, { start: 7, end: 8, text: 'lăm' }] }]
  const short = L.trim(scenes[0], 'end', 2.2, 20, lines)
  assert.equal(short.captions.length, 1)
  assert.equal(short.picture.end, 2.2)
  const long = L.trim(scenes[0], 'end', 8, 20, lines)
  assert.deepEqual(plain(long.captions.map(c => c.text)), ['một hai ba', 'bốn năm', 'mười lăm'])
  assert.deepEqual(plain(long.captions[2].words), [[6.2, 7], [7, 8]])
  assert.equal(L.trim(scenes[0], 'start', 99, 20, lines).start, 5.7)
  assert.equal(L.trim(scenes[0], 'end', 99, 20, lines).end, 20)
  assert.equal(L.trim(scenes[0], 'start', 2.8, 20, lines).picture, null)
})

test('splits a scene with its words, picture and effects', () => {
  const placed = L.place(scenes, rendered)
  const next = L.split(placed, 5 + 2, 'n')
  assert.deepEqual(plain(next.map(s => [s.id, s.start, s.end])), [['a', 0, 6], ['b', 10, 12], ['n', 12, 14]])
  assert.deepEqual(plain(next.slice(1).map(s => s.captions[0].text)), ['sáu bảy', 'tám chín'])
  assert.deepEqual(plain(next[2].captions[0].words), [[12, 13], [13, 14]])
  assert.deepEqual(plain(next.slice(1).map(s => s.sounds)), [[{ name: 'pop', at: 1 }], [{ name: 'hit', at: 1 }]])
  near(L.totalOf(L.place(next, rendered)), 9)
  const first = L.split(placed, 2.5, 'n')
  assert.equal(first[0].headline, 'Giá')
  assert.equal(first[1].headline, '')
  assert.ok(first[0].picture && !first[1].picture)
  assert.equal(L.split(placed, 5.1, 'n').length, 2)
})

test('moves items inside their scene and effects anywhere', () => {
  assert.deepEqual(plain(L.slide([1, 3], [0, 6], 'move', 9)), [4, 6])
  assert.deepEqual(plain(L.slide([1, 3], [0, 6], 'start', 9)), [2.5, 3])
  assert.deepEqual(plain(L.slide([1, 3], [0, 6], 'end', 1)), [1, 4])
  const placed = L.place(scenes, rendered)
  const moved = L.putSound(placed, rendered, 'hit', 6, { scene: 'a', index: 0 })
  assert.deepEqual(plain(moved.map(s => s.sounds)), [[], [{ name: 'pop', at: 1 }, { name: 'hit', at: 1 }, { name: 'hit', at: 3 }]])
  assert.equal(L.putSound(placed, rendered, 'pop', 1)[0].sounds.length, 2)
  assert.equal(L.putSound(placed, rendered, 'pop', 1)[1], scenes[1])
})
