(() => {
  'use strict';

  const { algorithms, search, exampleBoard, blankBoard, makeMaze } = GridSearch;
  const elements = Object.fromEntries([...document.querySelectorAll('[id]')].map((item) => [item.id, item]));
  const { board: boardElement, algorithm, play, progress, speed, status } = elements;
  const names = { bfs: 'BFS', dijkstra: 'Dijkstra', astar: 'A*' };
  const notes = {
    bfs: 'BFS 优先找步数最少的路线。遇到更费力的泥地时，步数少的路线可能成本更高。',
    dijkstra: 'Dijkstra 按目前的累计成本探索，找到总成本最低的路线。',
    astar: 'A* 在累计成本上加一个到终点的距离估计，优先探索有希望的格子。',
  };
  const tiles = [];
  let board = exampleBoard();
  let brush = 'wall';
  let roving = board.start;
  let results;
  let trace = [];
  let shown = 0;
  let animation = null;
  let stroke = null;

  function cellText(index) {
    const column = index % board.width + 1;
    const row = Math.floor(index / board.width) + 1;
    let terrain = '平地';
    if (index === board.start) terrain = '起点';
    else if (index === board.end) terrain = '终点';
    else if (board.cells[index] === 0) terrain = '墙壁';
    else if (board.cells[index] > 1) terrain = `泥地，成本 ${board.cells[index]}`;
    return `第 ${row} 行，第 ${column} 列，${terrain}`;
  }

  function renderTile(index) {
    const tile = tiles[index];
    const cost = board.cells[index];
    tile.dataset.terrain = cost === 0 ? 'wall' : cost === 1 ? 'plain' : 'mud';
    if (index === board.start) tile.dataset.marker = 'start';
    else if (index === board.end) tile.dataset.marker = 'end';
    else delete tile.dataset.marker;
    tile.setAttribute('aria-label', cellText(index));
  }

  function setRoving(index, focus = false) {
    tiles[roving].tabIndex = -1;
    roving = index;
    tiles[index].tabIndex = 0;
    if (focus) tiles[index].focus({ preventScroll: true });
  }

  function renderFrame(next) {
    while (shown < next) {
      const { index, className } = trace[shown++];
      tiles[index].classList.add(className);
    }
    while (shown > next) {
      const { index, className } = trace[--shown];
      tiles[index].classList.remove(className);
    }
    progress.value = shown;
    elements['progress-label'].textContent = `${shown} / ${trace.length}`;
    updateControls();
  }

  function updateControls() {
    const atEnd = shown === trace.length;
    play.disabled = !trace.length;
    elements.step.disabled = atEnd;
    if (animation !== null) play.textContent = '暂停';
    else if (atEnd) play.textContent = '重播搜索';
    else play.textContent = shown ? '继续播放' : '播放搜索';
  }

  function stopPlayback() {
    if (animation !== null) cancelAnimationFrame(animation);
    animation = null;
    updateControls();
  }

  function renderStatus() {
    const result = results.get(algorithm.value);
    if (shown === trace.length) {
      status.textContent = result.path.length ? `找到路线 · ${result.path.length - 1} 步 · 成本 ${result.cost}` : '起点与终点之间没有通路。';
    } else {
      status.textContent = shown ? '回放已暂停。' : '地图已就绪，可以播放搜索。';
    }
  }

  function renderComparison() {
    const rows = algorithms.map((key) => {
      const result = results.get(key);
      const row = document.createElement('tr');
      row.dataset.algorithm = key;
      if (key === algorithm.value) row.classList.add('selected');
      const heading = document.createElement('th');
      heading.scope = 'row';
      heading.textContent = names[key];
      row.append(heading);
      for (const value of [result.path.length ? result.path.length - 1 : '—', result.cost ?? '—', result.visited.length]) {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.append(cell);
      }
      return row;
    });
    elements.comparison.replaceChildren(...rows);
    elements['algorithm-note'].textContent = notes[algorithm.value];
  }

  function selectTrace(showAll) {
    stopPlayback();
    renderFrame(0);
    const { visited, path } = results.get(algorithm.value);
    trace = [
      ...visited.map((index) => ({ index, className: 'is-visited' })),
      ...path.map((index) => ({ index, className: 'is-path' })),
    ];
    progress.max = trace.length;
    renderComparison();
    renderFrame(showAll ? trace.length : 0);
    renderStatus();
  }

  function recalculate(showAll = true) {
    results = new Map(algorithms.map((key) => [key, search(board, key)]));
    selectTrace(showAll);
  }

  function loadBoard(next) {
    board = next;
    tiles.forEach((_, index) => renderTile(index));
    setRoving(board.start);
    recalculate();
  }

  function playSearch() {
    if (animation !== null) {
      stopPlayback();
      renderStatus();
      return;
    }
    if (shown === trace.length) renderFrame(0);
    let previousTime;
    let credit = 0;
    status.textContent = `正在回放 ${names[algorithm.value]}。`;

    function frame(now) {
      if (previousTime !== undefined) credit += (now - previousTime) * Number(speed.value) * 0.07;
      previousTime = now;
      const steps = Math.floor(credit);
      credit -= steps;
      if (steps) renderFrame(Math.min(shown + steps, trace.length));
      if (shown === trace.length) {
        stopPlayback();
        renderStatus();
      } else {
        animation = requestAnimationFrame(frame);
      }
    }
    animation = requestAnimationFrame(frame);
    updateControls();
  }

  function editTile(index) {
    if (index === board.start || index === board.end) return false;
    if (brush === 'start' || brush === 'end') {
      const previous = board[brush];
      board[brush] = index;
      board.cells[index] = 1;
      renderTile(previous);
    } else {
      const terrain = { wall: 0, mud: 5, erase: 1 }[brush];
      if (board.cells[index] === terrain) return false;
      board.cells[index] = terrain;
    }
    renderTile(index);
    return true;
  }

  function paintStroke(index) {
    const previous = stroke.previous ?? index;
    const x = previous % board.width;
    const y = Math.floor(previous / board.width);
    const dx = index % board.width - x;
    const dy = Math.floor(index / board.width) - y;
    const length = Math.max(Math.abs(dx), Math.abs(dy), 1);
    let changed = false;
    for (let step = 1; step <= length; step++) {
      const column = x + Math.round(dx * step / length);
      const row = y + Math.round(dy * step / length);
      if (editTile(row * board.width + column)) changed = true;
    }
    stroke.previous = index;
    if (!changed || stroke.changed) return;
    stroke.changed = true;
    stopPlayback();
    renderFrame(0);
    status.textContent = '正在修改地图…';
  }

  function finishStroke({ pointerId }) {
    if (pointerId !== stroke?.pointerId) return;
    const { changed } = stroke;
    stroke = null;
    if (changed) recalculate(false);
  }

  boardElement.style.setProperty('--columns', board.width);
  elements['size-label'].textContent = `${board.width} × ${board.height}`;
  for (const index of board.cells.keys()) {
    const tile = document.createElement('button');
    tile.type = 'button';
    tile.className = 'tile';
    tile.dataset.index = index;
    tile.tabIndex = -1;
    tiles.push(tile);
    boardElement.append(tile);
    renderTile(index);
  }
  setRoving(board.start);

  elements.toolbar.addEventListener('click', ({ target }) => {
    const button = target.closest('[data-brush]');
    if (!button) return;
    elements.toolbar.querySelector('[aria-pressed="true"]').setAttribute('aria-pressed', 'false');
    button.setAttribute('aria-pressed', 'true');
    brush = button.dataset.brush;
  });

  boardElement.addEventListener('pointerdown', (event) => {
    const tile = event.target.closest('.tile');
    if (!tile || event.button !== 0 || !event.isPrimary) return;
    event.preventDefault();
    const index = Number(tile.dataset.index);
    setRoving(index, true);
    if (brush === 'start' || brush === 'end') {
      if (editTile(index)) recalculate(false);
      return;
    }
    stroke = { pointerId: event.pointerId, previous: index, changed: false };
    boardElement.setPointerCapture(event.pointerId);
    paintStroke(index);
  });

  boardElement.addEventListener('pointermove', ({ pointerId, clientX, clientY }) => {
    if (pointerId !== stroke?.pointerId) return;
    const hit = document.elementFromPoint(clientX, clientY);
    const tile = hit?.closest('.tile');
    if (tile && boardElement.contains(tile)) paintStroke(Number(tile.dataset.index));
    else if (!boardElement.contains(hit)) stroke.previous = null;
  });

  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) boardElement.addEventListener(type, finishStroke);

  boardElement.addEventListener('click', (event) => {
    const tile = event.target.closest('.tile');
    if (!tile || event.detail !== 0) return;
    if (editTile(Number(tile.dataset.index))) recalculate(false);
  });

  boardElement.addEventListener('keydown', (event) => {
    const tile = event.target.closest('.tile');
    if (!tile) return;
    const index = Number(tile.dataset.index);
    let next = index;
    switch (event.key) {
      case 'ArrowRight': if (index % board.width < board.width - 1) next++; break;
      case 'ArrowLeft': if (index % board.width > 0) next--; break;
      case 'ArrowUp': if (index >= board.width) next -= board.width; break;
      case 'ArrowDown': if (index < tiles.length - board.width) next += board.width; break;
      default: return;
    }
    event.preventDefault();
    setRoving(next, true);
  });

  elements.example.addEventListener('click', () => loadBoard(exampleBoard()));
  elements.maze.addEventListener('click', () => loadBoard(makeMaze()));
  elements.blank.addEventListener('click', () => loadBoard(blankBoard()));
  algorithm.addEventListener('change', () => selectTrace(true));
  play.addEventListener('click', playSearch);
  elements.step.addEventListener('click', () => {
    stopPlayback();
    renderFrame(Math.min(shown + 1, trace.length));
    renderStatus();
  });
  progress.addEventListener('input', () => {
    stopPlayback();
    renderFrame(Number(progress.value));
    renderStatus();
  });
  recalculate();
})();
