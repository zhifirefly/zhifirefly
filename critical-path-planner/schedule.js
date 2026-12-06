const PlannerCore = (() => {
  'use strict';

  const dayMillis = 86400000;
  const maxTasks = 80;
  const maxDuration = 365;

  function toEpochDay(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith('0000')) {
      throw new Error('请选择有效的开工日期。');
    }
    const date = new Date(`${value}T00:00:00Z`);
    if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== value) {
      throw new Error('请选择有效的开工日期。');
    }
    return date.getTime() / dayMillis;
  }

  function toDateString(day) {
    const iso = new Date(day * dayMillis).toISOString();
    if (iso[0] === '+') throw new Error('排程超出了 9999 年，请调整日期或工期。');
    return iso.slice(0, 10);
  }

  function weekday(day) {
    return (new Date(day * dayMillis).getUTCDay() + 6) % 7;
  }

  function makeCalendar(startDay, weekdaysOnly) {
    if (!weekdaysOnly) return (offset) => toDateString(startDay + offset);

    const startWeekday = weekday(startDay);
    const firstDay = startWeekday < 5 ? startDay : startDay + 7 - startWeekday;
    const firstWeekday = weekday(firstDay);
    return (offset) => {
      const remainder = offset % 5;
      const weekend = firstWeekday + remainder >= 5 ? 2 : 0;
      return toDateString(firstDay + 7 * Math.floor(offset / 5) + remainder + weekend);
    };
  }

  function normalizePlan(input) {
    if (!input || typeof input.title !== 'string' || !input.title.trim() ||
        typeof input.weekdaysOnly !== 'boolean' || !Array.isArray(input.tasks)) {
      throw new Error('请填写项目名称，并使用有效的排程数据。');
    }
    toEpochDay(input.startDate);
    if (input.tasks.length > maxTasks) throw new Error(`一个排程最多支持 ${maxTasks} 项任务。`);

    const ids = new Set();
    const tasks = input.tasks.map((task, index) => {
      if (!task || typeof task.id !== 'string' || !task.id.trim() || ids.has(task.id) ||
          typeof task.name !== 'string' || !task.name.trim() || !Array.isArray(task.dependsOn) ||
          task.dependsOn.some((id) => typeof id !== 'string')) {
        throw new Error(`第 ${index + 1} 项任务的名称、编号或依赖无效。`);
      }
      if (!Number.isInteger(task.duration) || task.duration < 1 || task.duration > maxDuration) {
        throw new Error(`「${task.name}」的工期须为 1 到 ${maxDuration} 天的整数。`);
      }
      ids.add(task.id);
      return {
        id: task.id,
        name: task.name.trim(),
        duration: task.duration,
        dependsOn: [...new Set(task.dependsOn)],
      };
    });
    for (const task of tasks) {
      if (task.dependsOn.some((id) => !ids.has(id))) {
        throw new Error(`「${task.name}」依赖一项不存在的任务。`);
      }
    }

    return { title: input.title.trim(), startDate: input.startDate, weekdaysOnly: input.weekdaysOnly, tasks };
  }

  function orderTasks(tasks) {
    const byId = new Map(tasks.map((task) => [task.id, task]));
    const done = new Set();
    const stack = [];
    const result = [];

    function visit(id) {
      if (done.has(id)) return;
      const loopStart = stack.indexOf(id);
      if (loopStart !== -1) {
        const loop = [...stack.slice(loopStart), id].map((key) => byId.get(key).name);
        throw new Error(`发现循环依赖：${loop.join(' → ')}。`);
      }
      stack.push(id);
      const task = byId.get(id);
      task.dependsOn.forEach(visit);
      stack.pop();
      done.add(id);
      result.push(task);
    }

    tasks.forEach((task) => visit(task.id));
    return result;
  }

  function calculateSchedule(input) {
    const plan = normalizePlan(input);
    const dateAt = makeCalendar(toEpochDay(plan.startDate), plan.weekdaysOnly);
    const ordered = orderTasks(plan.tasks);
    const timing = new Map();
    let duration = 0;

    for (const task of ordered) {
      const earliest = Math.max(0, ...task.dependsOn.map((id) => timing.get(id).end));
      const end = earliest + task.duration;
      timing.set(task.id, { earliest, end, latestEnd: Infinity });
      duration = Math.max(duration, end);
    }

    for (const task of ordered.slice().reverse()) {
      const row = timing.get(task.id);
      row.latest = Math.min(row.latestEnd, duration) - task.duration;
      for (const id of task.dependsOn) {
        const previous = timing.get(id);
        previous.latestEnd = Math.min(previous.latestEnd, row.latest);
      }
    }

    const tasks = plan.tasks.map((task) => {
      const row = timing.get(task.id);
      const slack = row.latest - row.earliest;
      return {
        ...task,
        startOffset: row.earliest,
        startDate: dateAt(row.earliest),
        finishDate: dateAt(row.end - 1),
        latestStartDate: dateAt(row.latest),
        slack,
        critical: slack === 0,
      };
    });

    return { plan, tasks, duration, finishDate: duration ? dateAt(duration - 1) : null, dateAt };
  }

  function examplePlan() {
    return {
      title: '应用上线计划',
      startDate: '2026-12-07',
      weekdaysOnly: true,
      tasks: [
        { id: 'a', name: '需求梳理', duration: 2, dependsOn: [] },
        { id: 'b', name: '原型设计', duration: 3, dependsOn: ['a'] },
        { id: 'c', name: '数据模型', duration: 4, dependsOn: ['a'] },
        { id: 'd', name: '界面实现', duration: 4, dependsOn: ['b'] },
        { id: 'e', name: '联调测试', duration: 3, dependsOn: ['c', 'd'] },
        { id: 'f', name: '发布准备', duration: 2, dependsOn: ['c'] },
        { id: 'g', name: '上线验收', duration: 1, dependsOn: ['e', 'f'] },
      ],
    };
  }

  return { calculateSchedule, examplePlan, maxTasks, maxDuration };
})();

if (typeof module === 'object' && module.exports) module.exports = PlannerCore;
