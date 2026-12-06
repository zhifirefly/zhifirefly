const test = require('node:test');
const assert = require('node:assert/strict');
const { algorithms, search, exampleBoard, makeMaze } = require('./search.js');

function validateRoute(board, result) {
  assert.equal(result.path[0], board.start);
  assert.equal(result.path.at(-1), board.end);
  let cost = 0;
  for (let index = 1; index < result.path.length; index++) {
    const previous = result.path[index - 1];
    const next = result.path[index];
    const deltaX = Math.abs(previous % board.width - next % board.width);
    const deltaY = Math.abs(Math.floor(previous / board.width) - Math.floor(next / board.width));
    assert.equal(deltaX + deltaY, 1);
    assert.ok(board.cells[next] > 0);
    cost += board.cells[next];
  }
  assert.equal(result.cost, cost);
  assert.equal(new Set(result.visited).size, result.visited.length);
}

test('BFS 走更少格，Dijkstra 和 A* 找到更低成本的绕行路线', () => {
  const board = { width: 3, height: 2, cells: [1, 5, 1, 1, 1, 1], start: 0, end: 2 };
  assert.deepEqual(search(board, 'bfs').path, [0, 1, 2]);
  assert.equal(search(board, 'bfs').cost, 6);
  for (const algorithm of ['dijkstra', 'astar']) {
    const result = search(board, algorithm);
    assert.deepEqual(result.path, [0, 3, 4, 5, 2]);
    assert.equal(result.cost, 4);
  }
});

test('示例地图上的三条路径合法，成本与步数可以取舍', () => {
  const board = exampleBoard();
  const results = algorithms.map((algorithm) => search(board, algorithm));
  results.forEach((result) => validateRoute(board, result));
  assert.ok(results[0].path.length < results[1].path.length);
  assert.ok(results[0].cost > results[1].cost);
  assert.equal(results[1].cost, results[2].cost);
});

test('没有通路时不会穿墙或绕过地图边界', () => {
  const board = { width: 2, height: 2, cells: [0, 1, 1, 0], start: 1, end: 2 };
  for (const algorithm of algorithms) {
    assert.deepEqual(search(board, algorithm), { visited: [1], path: [], cost: null });
  }
});

test('起点等于终点时，成本为零', () => {
  const board = { width: 1, height: 1, cells: [5], start: 0, end: 0 };
  for (const algorithm of algorithms) {
    assert.deepEqual(search(board, algorithm), { visited: [0], path: [0], cost: 0 });
  }
});

test('生成的迷宫保持连通，路径不跨边界', () => {
  const board = makeMaze(() => 0.7);
  assert.ok(board.cells.includes(0));
  assert.ok(board.cells.includes(1));
  for (const algorithm of algorithms) validateRoute(board, search(board, algorithm));
});

test('100 组固定随机地图上，A* 和 Dijkstra 的最佳成本一致', () => {
  let seed = 24673;
  function random() {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return seed / 2 ** 32;
  }

  for (let run = 0; run < 100; run++) {
    const board = { width: 9, height: 7, cells: [], start: 0, end: 62 };
    board.cells = Array.from({ length: 63 }, () => Math.floor(random() * 6));
    board.cells[board.start] = 1;
    board.cells[board.end] = 1;
    const weighted = algorithms.slice(1).map((algorithm) => search(board, algorithm));
    assert.equal(weighted[0].cost, weighted[1].cost);
    weighted.filter((result) => result.path.length).forEach((result) => validateRoute(board, result));
  }
});

test('拒绝障碍上的起终点和未知算法', () => {
  assert.throws(() => search({ width: 1, height: 1, cells: [0], start: 0, end: 0 }, 'astar'), /地图/);
  assert.throws(() => search(exampleBoard(), 'invalid'), /算法/);
});
