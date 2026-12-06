const GridSearch = (() => {
  'use strict';

  const algorithms = ['bfs', 'dijkstra', 'astar'];

  class MinHeap {
    constructor() {
      this.items = [];
    }

    get length() {
      return this.items.length;
    }

    static before(a, b) {
      return a.score < b.score || (a.score === b.score && a.order < b.order);
    }

    push(item) {
      const { items } = this;
      let index = items.length;
      items.push(item);
      while (index > 0) {
        const parent = Math.floor((index - 1) / 2);
        if (!MinHeap.before(item, items[parent])) break;
        items[index] = items[parent];
        index = parent;
      }
      items[index] = item;
    }

    shift() {
      const { items } = this;
      const first = items[0];
      const last = items.pop();
      if (!items.length) return first;

      let index = 0;
      while (index * 2 + 1 < items.length) {
        const left = index * 2 + 1;
        const right = left + 1;
        const child = right < items.length && MinHeap.before(items[right], items[left]) ? right : left;
        if (!MinHeap.before(items[child], last)) break;
        items[index] = items[child];
        index = child;
      }
      items[index] = last;
      return first;
    }
  }

  function adjacent(index, width, height, step = 1) {
    const x = index % width;
    const y = Math.floor(index / width);
    const neighbors = [];
    if (x + step < width) neighbors.push(index + step);
    if (y + step < height) neighbors.push(index + width * step);
    if (x - step >= 0) neighbors.push(index - step);
    if (y - step >= 0) neighbors.push(index - width * step);
    return neighbors;
  }

  function manhattan(index, end, width) {
    return Math.abs(index % width - end % width) + Math.abs(Math.floor(index / width) - Math.floor(end / width));
  }

  function search(board, algorithm) {
    if (!algorithms.includes(algorithm)) throw new Error('未知的搜索算法。');
    const { width, height, start, end, cells } = board;
    if (!Number.isInteger(width) || width < 1 || !Number.isInteger(height) || height < 1 ||
        !Array.isArray(cells) || cells.length !== width * height ||
        cells.some((cost) => !Number.isInteger(cost) || cost < 0 || cost > 9) ||
        !Number.isInteger(start) || !Number.isInteger(end) || !cells[start] || !cells[end]) {
      throw new Error('地图无效，起点和终点必须可通行。');
    }

    const isBfs = algorithm === 'bfs';
    const frontier = isBfs ? [] : new MinHeap();
    const distance = Array(cells.length).fill(Infinity);
    const parents = new Int32Array(cells.length).fill(-1);
    const visited = [];
    let head = 0;
    let order = 0;

    function enqueue(index, cost) {
      const heuristic = algorithm === 'astar' ? manhattan(index, end, width) : 0;
      frontier.push({ index, cost, score: cost + heuristic, order: order++ });
    }

    distance[start] = 0;
    enqueue(start, 0);
    while (frontier.length > head) {
      const { index, cost } = isBfs ? frontier[head++] : frontier.shift();
      if (cost !== distance[index]) continue;
      visited.push(index);
      if (index === end) {
        const path = [];
        for (let cell = end; cell !== -1; cell = parents[cell]) path.push(cell);
        path.reverse();
        const cost = path.slice(1).reduce((total, cell) => total + cells[cell], 0);
        return { visited, path, cost };
      }

      for (const next of adjacent(index, width, height)) {
        if (cells[next] === 0) continue;
        const candidate = cost + (isBfs ? 1 : cells[next]);
        if (candidate >= distance[next]) continue;
        distance[next] = candidate;
        parents[next] = index;
        enqueue(next, candidate);
      }
    }
    return { visited, path: [], cost: null };
  }

  function blankBoard() {
    const width = 25;
    const height = 15;
    return { width, height, cells: Array(width * height).fill(1), start: 7 * width + 2, end: 7 * width + 22 };
  }

  function exampleBoard() {
    const board = blankBoard();
    for (let y = 6; y <= 8; y++) {
      for (let x = 7; x <= 17; x++) board.cells[y * board.width + x] = 5;
    }
    for (let y = 0; y <= 10; y++) {
      if (y !== 3 && y !== 7) board.cells[y * board.width + 5] = 0;
    }
    for (let y = 5; y < board.height; y++) {
      if (y !== 7 && y !== 11) board.cells[y * board.width + 19] = 0;
    }
    for (let x = 11; x <= 16; x++) board.cells[11 * board.width + x] = 0;
    return board;
  }

  function makeMaze(random = Math.random) {
    const board = blankBoard();
    const { width, height, cells } = board;
    cells.fill(0);
    board.start = width + 1;
    board.end = (height - 2) * width + width - 2;
    cells[board.start] = 1;
    const stack = [board.start];

    while (stack.length) {
      const current = stack[stack.length - 1];
      const unvisited = adjacent(current, width, height, 2).filter((cell) => cells[cell] === 0);
      if (unvisited.length === 0) {
        stack.pop();
        continue;
      }
      const next = unvisited[Math.floor(random() * unvisited.length)];
      cells[(next + current) / 2] = 1;
      cells[next] = 1;
      stack.push(next);
    }
    return board;
  }

  return { algorithms, search, blankBoard, exampleBoard, makeMaze };
})();

if (typeof module === 'object' && module.exports) module.exports = GridSearch;
