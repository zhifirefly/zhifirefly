(() => {
  'use strict';

  const { calculateSchedule, examplePlan, maxTasks, maxDuration } = PlannerCore;
  const elements = Object.fromEntries([...document.querySelectorAll('[id]')].map((item) => [item.id, item]));
  const storageKey = 'critical-path-planner:v1';
  const taskList = elements['task-list'];
  const timeline = elements.timeline;
  const dialog = elements['dependencies-dialog'];
  let model = restore();
  let result;
  let selectedId;
  let dependencyRow;
  let nextId = 1;
  let latestImport = 0;

  function element(tag, className, text) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (text !== undefined) item.textContent = text;
    return item;
  }

  function restore() {
    try {
      const saved = localStorage.getItem(storageKey);
      if (saved) return calculateSchedule(JSON.parse(saved)).plan;
    } catch {
      // Opening the HTML file directly may disable access to browser storage.
    }
    return examplePlan();
  }

  function persist(plan) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(plan));
      return true;
    } catch {
      return false;
    }
  }

  function notice(message, error = false) {
    elements.notice.hidden = !message;
    elements.notice.classList.toggle('error', error);
    elements.notice.textContent = message;
  }

  function renderSettings() {
    elements['project-title'].value = model.title;
    elements['start-date'].value = model.startDate;
    elements['weekdays-only'].checked = model.weekdaysOnly;
  }

  function updateDependencyButton(button, task) {
    const count = task.dependsOn.length;
    button.textContent = count ? `依赖 ${count} 项` : '设依赖';
    button.setAttribute('aria-label', `设置「${task.name}」的前置任务，已选 ${count} 项`);
  }

  function renderEditor() {
    const rows = model.tasks.map((task, index) => {
      const row = element('div', 'task-row');
      row.dataset.task = task.id;
      const name = element('input');
      name.type = 'text';
      name.value = task.name;
      name.dataset.field = 'name';
      name.setAttribute('aria-label', `任务 ${index + 1} 名称`);
      const duration = element('input');
      duration.type = 'number';
      duration.min = 1;
      duration.max = maxDuration;
      duration.step = 1;
      duration.dataset.field = 'duration';
      duration.value = task.duration;
      duration.setAttribute('aria-label', `任务 ${index + 1} 工期（天）`);
      const dependency = element('button', 'quiet');
      dependency.type = 'button';
      dependency.dataset.action = 'dependency';
      updateDependencyButton(dependency, task);
      const remove = element('button', 'icon-button', '×');
      remove.type = 'button';
      remove.dataset.action = 'remove';
      remove.setAttribute('aria-label', `删除任务 ${index + 1}`);
      row.append(name, duration, dependency, remove);
      return row;
    });
    taskList.replaceChildren(...(rows.length ? rows : [element('p', 'muted task-empty', '新增一项任务，开始排程。')]));
    elements['add-task'].disabled = rows.length >= maxTasks;
  }

  function renderInspector() {
    const inspector = elements['task-inspector'];
    const task = result?.tasks.find((row) => row.id === selectedId);
    inspector.replaceChildren();
    if (!task) return;

    const durationLabel = model.weekdaysOnly ? '个工作日' : '天';
    const names = task.dependsOn.map((id) => result.tasks.find((row) => row.id === id).name);
    inspector.append(
      element('strong', '', task.name),
      element('p', 'muted', `开工 ${task.startDate} · 完工 ${task.finishDate} · 工期 ${task.duration} ${durationLabel}`),
      element('p', 'muted', task.critical
        ? '关键任务 · 晚开工会推迟预计完工日期。'
        : `可推迟 ${task.slack} ${durationLabel} · 最晚开工 ${task.latestStartDate}`),
      element('p', 'muted', `前置任务  ${names.length ? names.join('、') : '无'}`),
    );
  }

  function renderTimeline() {
    if (!result?.tasks.length) {
      const message = result ? '暂无任务。' : '排程将在数据修正后恢复。';
      timeline.replaceChildren(element('p', 'chart-empty', message));
      timeline.removeAttribute('tabindex');
      renderInspector();
      return;
    }
    const { tasks, duration, dateAt } = result;
    if (!tasks.some((task) => task.id === selectedId)) selectedId = tasks[0].id;
    timeline.tabIndex = 0;
    timeline.setAttribute('role', 'region');
    timeline.setAttribute('aria-label', '甘特图，可横向滚动');

    const chart = element('div', 'chart');
    const tickEvery = Math.ceil(duration / 6);
    chart.style.setProperty('--tick-gap', `${tickEvery / duration * 100}%`);
    const dates = element('div', 'chart-row chart-dates');
    const dateTrack = element('div', 'chart-track');
    for (let offset = 0; offset < duration; offset += tickEvery) {
      const date = dateAt(offset);
      const tick = element('span', 'tick', date.slice(5));
      tick.style.left = `${offset / duration * 100}%`;
      tick.title = date;
      dateTrack.append(tick);
    }
    dates.append(element('span', 'chart-label', '任务 / 日期'), dateTrack);
    chart.append(dates);

    const sorted = [...tasks].sort((first, second) => first.startOffset - second.startOffset);
    for (const task of sorted) {
      const row = element('div', 'chart-row');
      const label = element('span', 'chart-label', task.name);
      label.title = task.name;
      const track = element('div', 'chart-track');
      const bar = element('button', task.critical ? 'bar key' : 'bar');
      bar.type = 'button';
      bar.dataset.task = task.id;
      bar.style.left = `${task.startOffset / duration * 100}%`;
      bar.style.width = `${task.duration / duration * 100}%`;
      bar.title = `${task.name} · ${task.startDate} 至 ${task.finishDate}`;
      bar.setAttribute('aria-label', task.critical ? `${bar.title} · 关键任务` : bar.title);
      bar.setAttribute('aria-pressed', task.id === selectedId);
      track.append(bar);
      row.append(label, track);
      chart.append(row);
    }
    timeline.replaceChildren(chart);
    renderInspector();
  }

  function refresh(message = '') {
    elements.heading.textContent = model.title.trim() || '未命名项目';
    result = null;
    try {
      result = calculateSchedule(model);
      const stored = persist(result.plan);
      const storageMessage = stored ? '' : '浏览器存储不可用，可以导出 JSON 保存。';
      notice([message, storageMessage].filter(Boolean).join(' '));
    } catch (error) {
      notice(error.message, true);
    }
    const actualStart = result?.duration ? result.dateAt(0) : model.startDate;
    const calendar = model.weekdaysOnly ? '工作日（周一至周五）' : '自然日';
    elements['calendar-summary'].textContent = `${actualStart ? `开工 ${actualStart} · ` : ''}按${calendar}计算`;
    elements['finish-date'].textContent = result?.finishDate ?? '—';
    elements.duration.textContent = result ? `${result.duration} ${model.weekdaysOnly ? '工作日' : '天'}` : '—';
    elements['critical-count'].textContent = result ? `${result.tasks.filter((task) => task.critical).length} 项` : '—';
    elements['export-plan'].disabled = !result;
    renderTimeline();
  }

  function replacePlan(plan, message) {
    model = plan;
    selectedId = undefined;
    renderSettings();
    renderEditor();
    refresh(message);
  }

  for (const [id, key] of [
    ['project-title', 'title'], ['start-date', 'startDate'], ['weekdays-only', 'weekdaysOnly'],
  ]) {
    elements[id].addEventListener('change', ({ target }) => {
      model[key] = target.type === 'checkbox' ? target.checked : target.value;
      refresh();
    });
  }

  elements['add-task'].addEventListener('click', () => {
    const usedIds = new Set(model.tasks.map((task) => task.id));
    let id;
    do { id = `task-${nextId++}`; } while (usedIds.has(id));
    model.tasks.push({ id, name: '新任务', duration: 1, dependsOn: [] });
    selectedId = id;
    renderEditor();
    refresh();
    const input = taskList.lastElementChild.querySelector('input');
    input.focus();
    input.select();
  });

  taskList.addEventListener('change', ({ target }) => {
    const row = target.closest('.task-row');
    if (!row || !target.dataset.field) return;
    const task = model.tasks.find((item) => item.id === row.dataset.task);
    if (target.dataset.field === 'name') {
      task.name = target.value;
      updateDependencyButton(row.querySelector('[data-action="dependency"]'), task);
    } else {
      task.duration = target.valueAsNumber;
    }
    refresh();
  });

  function openDependencies(row, task) {
    dependencyRow = row;
    elements['deps-task'].textContent = `「${task.name}」会在所选任务全部完成后开始。`;
    const options = model.tasks.filter((item) => item !== task).map((item) => {
      const label = element('label');
      const input = element('input');
      input.type = 'checkbox';
      input.value = item.id;
      input.checked = task.dependsOn.includes(item.id);
      label.append(input, element('span', '', item.name));
      return label;
    });
    elements['deps-list'].replaceChildren(...(options.length ? options : [element('p', 'muted', '暂无其他任务可选。')]));
    dialog.returnValue = '';
    dialog.showModal();
  }

  taskList.addEventListener('click', ({ target }) => {
    const button = target.closest('button');
    if (!button) return;
    const row = button.closest('.task-row');
    const index = model.tasks.findIndex((task) => task.id === row.dataset.task);
    const task = model.tasks[index];
    if (button.dataset.action === 'dependency') {
      openDependencies(row, task);
      return;
    }
    model.tasks.splice(index, 1);
    model.tasks.forEach((item) => { item.dependsOn = item.dependsOn.filter((id) => id !== task.id); });
    renderEditor();
    refresh();
    const next = taskList.children[Math.min(index, model.tasks.length - 1)]?.querySelector('input');
    (next ?? elements['add-task']).focus();
  });

  dialog.addEventListener('close', () => {
    if (dialog.returnValue !== 'save') return;
    const task = model.tasks.find((item) => item.id === dependencyRow.dataset.task);
    task.dependsOn = [...elements['deps-list'].querySelectorAll('input:checked')].map((input) => input.value);
    updateDependencyButton(dependencyRow.querySelector('[data-action="dependency"]'), task);
    refresh();
  });

  timeline.addEventListener('click', ({ target }) => {
    const bar = target.closest('.bar');
    if (!bar) return;
    timeline.querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed', 'false');
    selectedId = bar.dataset.task;
    bar.setAttribute('aria-pressed', 'true');
    renderInspector();
  });

  elements['load-example'].addEventListener('click', () => {
    if (window.confirm('载入示例会替换当前排程。继续吗？')) replacePlan(examplePlan(), '已载入示例。');
  });

  elements['import-plan'].addEventListener('click', () => elements['plan-file'].click());
  elements['plan-file'].addEventListener('change', async ({ target }) => {
    const file = target.files[0];
    target.value = '';
    if (!file) return;
    const request = ++latestImport;
    try {
      const contents = await file.text();
      if (request !== latestImport) return;
      const plan = calculateSchedule(JSON.parse(contents)).plan;
      replacePlan(plan, '已导入排程。');
    } catch (error) {
      if (request !== latestImport) return;
      const message = error instanceof SyntaxError ? '文件须为有效的 JSON。' : error.message;
      notice(`导入失败。${message}`, true);
    }
  });

  elements['export-plan'].addEventListener('click', () => {
    if (!result) return;
    const blob = new Blob([JSON.stringify(result.plan, null, 2) + '\n'], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = element('a');
    link.href = url;
    link.download = 'project-plan.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  renderSettings();
  renderEditor();
  refresh();
})();
