const test = require('node:test');
const assert = require('node:assert/strict');
const { calculateSchedule, examplePlan } = require('./schedule.js');

const task = (id, duration, dependsOn = []) => ({ id, name: id, duration, dependsOn });
const plan = (tasks, startDate = '2026-12-11', weekdaysOnly = true) => ({
  title: '测试排程', startDate, weekdaysOnly, tasks,
});

test('并行、合流和倒推松弛时间', () => {
  const result = calculateSchedule(examplePlan());
  assert.equal(result.duration, 13);
  assert.equal(result.finishDate, '2026-12-23');
  assert.deepEqual(result.tasks.filter((row) => row.critical).map((row) => row.id), ['a', 'b', 'd', 'e', 'g']);
  const data = result.tasks.find((row) => row.id === 'c');
  assert.equal(data.startDate, '2026-12-09');
  assert.equal(data.latestStartDate, '2026-12-14');
  assert.equal(data.slack, 3);
});

test('依赖任务隔日开工，自动跨过周末', () => {
  const result = calculateSchedule(plan([task('b', 5, ['a']), task('a', 1)]));
  assert.equal(result.tasks[0].startDate, '2026-12-14');
  assert.equal(result.finishDate, '2026-12-18');
});

test('周末起始日期和自然日模式', () => {
  const tasks = [task('a', 3)];
  assert.equal(calculateSchedule(plan(tasks, '2026-12-12')).finishDate, '2026-12-16');
  assert.equal(calculateSchedule(plan(tasks, '2026-12-12', false)).finishDate, '2026-12-14');
});

test('两条等长路径都是关键路径', () => {
  const result = calculateSchedule(plan([task('a', 2), task('b', 2), task('c', 1, ['a', 'b'])]));
  assert.equal(result.tasks.filter((row) => row.critical).length, 3);
});

test('循环错误列出实际经过的任务', () => {
  assert.throws(() => calculateSchedule(plan([task('a', 1, ['b']), task('b', 1, ['a'])])), /a → b → a/);
  assert.throws(() => calculateSchedule(plan([task('a', 1, ['a'])])), /a → a/);
});

test('拒绝无效日期、缺失依赖、重复编号和非法工期', () => {
  assert.throws(() => calculateSchedule(plan([], '2026-02-30')), /日期/);
  assert.throws(() => calculateSchedule(plan([task('a', 1, ['b'])])), /不存在/);
  assert.throws(() => calculateSchedule(plan([task('a', 1), task('a', 2)])), /编号/);
  assert.throws(() => calculateSchedule(plan([task('a', 0)])), /工期/);
  assert.throws(() => calculateSchedule(plan([task('a', 2)], '9999-12-31', false)), /9999/);
});

test('空计划可编辑，无虚假的完工时间', () => {
  const result = calculateSchedule(plan([]));
  assert.equal(result.duration, 0);
  assert.equal(result.finishDate, null);
});
