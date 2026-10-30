const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime: baseRuntime, reply, plain, flush, input, tap } = require('./migration/runtime');
const listPath = './package-calendar/pages/list/list', editPath = './package-calendar/pages/edit/edit';
const item = (extra = {}) => ({ id: 'item', title: '全家出游', note: '', emoji: '📅', event_date: '2026-10-30', next_date: '2026-10-30', days_until: 0,
  all_day: true, start_minute: null, repeat: 'none', notify_enabled: false, notify_days_before: 0, done: false, assigned_to: 'user', assignee_name: '家人', assignee_emoji: '🐱',
  assignee_avatar_url: '/api/v1/families/family/members/user/avatar?v=1', ...extra });
const member = (extra = {}) => ({ user_id: 'user', display_name: '家人', avatar_emoji: '🐱', avatar_url: item().assignee_avatar_url, status: 'active', ...extra });
const field = (name, value) => ({ ...tap({ field: name }), ...input(value) });
function runtime() {
  const r = baseRuntime(); r.wx.downloads = []; r.wx.calendarCalls = [];
  r.wx.downloadFile = (o) => { r.wx.downloads.push(o); queueMicrotask(() => o.success({ statusCode: 200, tempFilePath: '/tmp/avatar.jpg' })); };
  r.wx.addPhoneCalendar = (o) => { r.wx.calendar = o; r.wx.calendarCalls.push(o); };
  r.wx.addPhoneRepeatCalendar = (o) => { r.wx.repeatCalendar = o; r.wx.calendarCalls.push(o); };
  r.wx.openSetting = (o) => { r.wx.settings = o; };
  r.wx.config = { available: true, template_id: 'calendar-template', status: 'none' };
  const request = r.wx.request;
  r.wx.request = (o) => { if (o.url.endsWith('/wechat-subscription') && o.method === 'GET') { r.requests.push(o); queueMicrotask(() => r.wx.statusHandler ? r.wx.statusHandler(o) : reply(o, r.wx.config)); } else request.call(r.wx, o); };
  r.wx.handler = (o) => reply(o, o.url.endsWith('/members') ? [member()] : [item()]); return r;
}
test('家历两页分包注册，新增编辑路由携带家庭', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); p.onCreate(); p.onEdit(tap({ id: 'item' }));
  assert.equal(r.load('./utils/plugin-registry').pageUrlFor('calendar','family'), '/package-calendar/pages/list/list?familyId=family');
  assert.equal(require('../app.json').subpackages.find((p) => p.name === 'calendar').pages.length, 2); assert.match(r.navigations[1], /familyId=family&id=item$/);
});
test('议程按过期、今天、明天、本周、以后、无日期待办分组，已完成可折叠', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [-1,0,1,5,10].map((days_until) => item({ id: String(days_until), days_until }))
    .concat([item({ id: 'todo', event_date: null, next_date: null, days_until: null }), item({ id: 'done', done: true })]));
  const p = r.page(listPath); await p.onLoad({}); await flush(); assert.deepEqual(plain(p.data.groups.map((g) => g.label)), ['已过期','今天','明天','本周内','以后','待办（无日期）']);
  assert.equal(p.data.openCount, 6); assert.equal(p.data.doneCount, 1); assert.equal(p.data.showDone, false); p.onShowDone(); assert.equal(p.data.showDone, true);
  assert.equal(p.data.groups[0].items[0].avatar, '/tmp/avatar.jpg'); assert.equal(r.wx.downloads.length, 1); assert.equal(r.wx.downloads[0].header.Authorization, 'Bearer test-session');
});
test('首屏失败可重试，静默刷新保留议程，乱序结果不能覆盖新数据', async () => {
  const r = runtime(), p = r.page(listPath); r.wx.handler = (o) => o.fail({}); await p.onLoad({}); assert.ok(p.data.error);
  r.wx.handler = (o) => reply(o,[item()]); await p.onRetry(); const start = r.patches.length; r.wx.handler = (o) => o.fail({}); await p.onShow();
  assert.equal(p.data.groups[0].items[0].title,'全家出游'); assert.ok(p.data.refreshError); assert.ok(r.patches.slice(start).every((x) => x.loading !== true));
  r.wx.handler = null; const older = p.load(), newer = p.load(); const gets = r.requests.filter((o) => o.url.endsWith('/items')); reply(gets.at(-1),[item({ title: '新安排' })]); await newer;
  reply(gets.at(-2),[]); await older; assert.equal(p.data.groups[0].items[0].title,'新安排');
});
test('重复日程完成后使用后端下次日期，连点仅提交一次，刷新失败保留推进结果', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o,[item({ repeat: 'daily' })]); const p = r.page(listPath); await p.onLoad({});
  r.wx.handler = (o) => o.method === 'POST' ? reply(o,item({ repeat: 'daily', event_date: '2026-10-31', next_date: '2026-10-31', days_until: 1 })) : o.fail({});
  const pending = p.onToggle(tap({ id: 'item' })); await p.onToggle(tap({ id: 'item' })); await pending;
  assert.equal(r.requests.filter((o) => o.method === 'POST').length,1); assert.equal(p.data.groups[0].label,'明天'); assert.equal(p.data.doneCount,0); assert.ok(p.data.refreshError);
});
test('重复完成结果不明不盲目推进，刷新确认日期变化后恢复操作', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o,[item({ repeat: 'monthly' })]); const p = r.page(listPath); await p.onLoad({}); r.wx.handler = (o) => o.fail({});
  await p.onToggle(tap({ id: 'item' })); await p.onToggle(tap({ id: 'item' })); assert.match(p.data.actionError,/避免重复推进/); assert.equal(r.requests.filter((o) => o.method === 'POST').length,1);
  r.wx.handler = (o) => reply(o,[item({ repeat: 'monthly' })]); await p.load(); assert.equal(p.data.groups[0].items[0].completeUncertain,true);
  r.wx.handler = (o) => reply(o,[item({ repeat: 'monthly', event_date: '2026-11-30', next_date: '2026-11-30', days_until: 31 })]); await p.load(); assert.equal(p.data.groups[0].items[0].completeUncertain,false);
});
test('单次事项完成与重开使用专用接口，不影响重复日期字段', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); r.wx.handler = (o) => o.method === 'POST' ? reply(o,item({ done: o.url.endsWith('/complete') })) : o.fail({});
  await p.onToggle(tap({ id: 'item' })); assert.equal(p.data.doneCount,1); await p.onToggle(tap({ id: 'item' })); assert.equal(p.data.openCount,1); assert.ok(r.requests.some((o) => o.url.endsWith('/reopen')));
});
test('无日期待办显式清空日期、时间、重复和到期提醒，同时保留成员与备注', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); p.onInput(field('title','  买礼物  ')); p.onInput(field('note','  给家人 ')); p.onMember(tap({ id: 'user' }));
  p.onDate(input('2026-10-31')); p.onRepeat(tap({ repeat: 'monthly' })); p.onNotify(input(true)); p.onClearDate();
  r.wx.handler = (o) => reply(o,item()); await p.onSave(); const write = r.requests.find((o) => o.method === 'POST');
  assert.deepEqual(plain(write.data),{ title: '买礼物', note: '给家人', emoji: '📅', assigned_to: 'user', event_date: null, all_day: true, start_minute: null, repeat: 'none', notify_enabled: false, notify_days_before: 0 });
  assert.deepEqual(r.navigations,['back']);
});
test('编辑读取日期、时间、重复、提醒和负责人，保存定时日程完整字段', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o,o.url.endsWith('/members') ? [member()] : [item({ all_day: false, start_minute: 555, repeat: 'weekly', notify_enabled: true, notify_days_before: 30 })]);
  const p = r.page(editPath); await p.onLoad({ id: 'item' }); assert.equal(p.data.time,'09:15'); assert.equal(p.data.notifyDaysBefore,30); assert.equal(p.data.reminderDayOptions.at(-1).value,30);
  p.onDate(input('2026-11-02')); p.onTime(input('10:30')); p.onRepeat(tap({ repeat: 'daily' })); p.onNotifyDays(input(3)); r.wx.handler = (o) => reply(o,item()); await p.onSave();
  const write = r.requests.find((o) => o.method === 'PUT'); assert.equal(write.data.start_minute,630); assert.equal(write.data.notify_days_before,3); assert.equal(write.data.assigned_to,'user'); assert.equal(write.data.repeat,'daily');
});
test('表单必填、真实日期和备注长度校验，日期清除后手机日历选择关闭', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); await p.onSave(); assert.match(p.data.formError,/名称/);
  p.onInput(field('title','验收安排')); p.onInput(field('note','a'.repeat(501))); await p.onSave(); assert.match(p.data.formError,/500/);
  p.onInput(field('note','')); p.setData({ date: '2026-02-30' }); await p.onSave(); assert.match(p.data.formError,/有效日期/);
  p.onDate(input('2026-11-01')); p.onAddToPhone(input(true)); assert.equal(p.data.addToPhone,true); p.onClearDate(); assert.equal(p.data.addToPhone,false);
});
test('按用户决定，月末 29～31 日每月重复禁止手机日历导出，其他重复仍支持', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); p.onDate(input('2026-10-31')); p.onRepeat(tap({ repeat: 'monthly' })); p.onAddToPhone(input(true));
  assert.match(p.data.phoneUnavailable,/29～31/); assert.equal(p.data.addToPhone,false); p.onRepeat(tap({ repeat: 'weekly' })); assert.equal(p.data.phoneUnavailable,''); p.onAddToPhone(input(true)); assert.equal(p.data.addToPhone,true);
  p.onRepeat(tap({ repeat: 'monthly' })); p.onDate(input('2026-10-28')); assert.equal(p.data.phoneUnavailable,'');
});
test('手机日历导出在家历保存后进行，权限拒绝不重复保存，重试仅重试导出', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); p.onInput(field('title','验收日程')); p.onDate(input('2026-11-01')); p.onAllDay(input(false)); p.onTime(input('09:15')); p.onAddToPhone(input(true));
  r.wx.handler = (o) => reply(o,item()); const pending = p.onSave(); await flush(); assert.equal(r.wx.calendar.title,'验收日程'); assert.equal(r.wx.calendar.allDay,false);
  assert.equal(r.wx.calendar.startTime, new Date(2026,10,1,9,15).getTime()/1000); assert.equal(Number(r.wx.calendar.endTime)-r.wx.calendar.startTime,3600);
  r.wx.calendar.fail({ errMsg: 'addPhoneCalendar:fail auth deny' }); await pending; assert.equal(p.data.saved,true); assert.equal(p.data.calendarDenied,true); assert.match(p.data.calendarError,/家历已保存/);
  await p.onSave(); assert.equal(r.requests.filter((o) => o.method === 'POST').length,1); p.onCalendarSettings(); assert.ok(r.wx.settings);
  const again = p.onExportSaved(); r.wx.calendar.success({}); await again; assert.deepEqual(r.navigations,['back']); assert.equal(r.requests.filter((o) => o.method === 'POST').length,1);
});
test('全天重复日程导出正确的周期和一整天，接口不支持时显示原因', async () => {
  const r = runtime(), exporter = r.load('./package-calendar/utils/phone-calendar'); const form = { title: '周会', note: '', date: '2026-11-01', allDay: true, repeat: 'weekly' };
  const pending = exporter.exportCalendar(form); assert.equal(r.wx.repeatCalendar.repeatInterval,'week'); assert.equal(Number(r.wx.repeatCalendar.endTime)-r.wx.repeatCalendar.startTime,86400); r.wx.repeatCalendar.success({}); await pending;
  delete r.wx.addPhoneRepeatCalendar; assert.match(exporter.unavailable(form),/暂不支持/);
});
test('成员失败可独立重试且不丢草稿，已离家成员需重选，头像鉴权加载', async () => {
  const r = runtime(); r.wx.handler = (o) => o.url.endsWith('/members') ? o.fail({}) : reply(o,[item({ assigned_to: 'left' })]);
  const p = r.page(editPath); await p.onLoad({ id: 'item' }); p.onInput(field('title','修改草稿')); await p.onSave(); assert.match(p.data.formError,/重试加载/);
  r.wx.handler = (o) => reply(o,[member()]); await p.onRetryMembers(); await flush(); assert.equal(p.data.title,'修改草稿'); assert.equal(p.data.assigneeUnavailable,true); assert.equal(p.data.members[0].avatar,'/tmp/avatar.jpg');
  p.onMember(tap({})); assert.equal(p.data.assignedTo,null); assert.equal(p.data.assigneeUnavailable,false);
});
test('新增结果不明保留草稿且不盲目重传，明确失败可重试', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); p.onInput(field('title','验收待办')); r.wx.handler = (o) => o.fail({}); await p.onSave(); await p.onSave(); assert.equal(p.data.uncertain,true); assert.equal(r.requests.filter((o) => o.method === 'POST').length,1);
  const r2 = runtime(), p2 = r2.page(editPath); await p2.onLoad({}); p2.onInput(field('title','验收')); r2.wx.handler = (o) => reply(o,null,400); await p2.onSave(); assert.equal(p2.data.uncertain,false); assert.equal(p2.data.title,'验收');
});
test('删除取消保留记录，确认期间阻止保存，404 可返回家历', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({ id: 'item' }); let pending = p.onDelete(); await p.onSave(); r.wx.modal.success({ confirm: false }); await pending; assert.equal(r.requests.filter((o) => o.method !== 'GET').length,0);
  r.wx.handler = (o) => reply(o,null,404); pending = p.onDelete(); r.wx.modal.success({ confirm: true }); await pending; assert.deepEqual(r.navigations,['back']);
});
test('微信订阅使用家历模板，登记失败复用授权，催办结果不明不重发', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); r.wx.handler = (o) => o.fail({}); const pending = p.onSubscribe(); assert.deepEqual(plain(r.wx.subscription.tmplIds),['calendar-template']); r.wx.subscription.success({ 'calendar-template': 'accept' }); await pending; assert.equal(p.data.pendingReceipt,true);
  r.wx.handler = (o) => reply(o,{ status: 'armed' }); await p.onSubscribe(); assert.equal(r.wx.subscriptionCalls,1); assert.equal(p.data.canCancel,true);
  r.wx.handler = (o) => o.fail({}); await p.onRemind(tap({ id: 'item' })); await p.onRemind(tap({ id: 'item' })); assert.equal(r.requests.filter((o) => o.url.endsWith('/remind')).length,1);
});
test('保存期间换号不会继续导出手机日历，导出期间离页不会导航或更新页面', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); p.onInput(field('title','验收安排')); p.onDate(input('2026-11-01')); p.onAddToPhone(input(true));
  r.wx.handler = null; const pending = p.onSave(); r.session.setToken('next'); const start = r.patches.length;
  reply(r.requests.find((o) => o.method === 'POST'),item()); await pending;
  assert.equal(r.wx.calendarCalls.length,0); assert.equal(r.patches.length,start); assert.equal(r.navigations.length,0);
  const r2 = runtime(), p2 = r2.page(editPath); await p2.onLoad({}); p2.onInput(field('title','验收安排')); p2.onDate(input('2026-11-01')); p2.onAddToPhone(input(true));
  r2.wx.handler = (o) => reply(o,item()); const saving = p2.onSave(); await flush(); p2.onUnload(); const patches = r2.patches.length;
  r2.wx.calendar.success({}); await saving; assert.equal(r2.patches.length,patches); assert.equal(r2.navigations.length,0);
});
for (const boundary of ['logout','family','unload']) test('家历列表和迟到响应遵守会话边界：' + boundary, async () => {
  const r = runtime(), p = r.page(listPath); r.wx.handler = null; const pending = p.onLoad({});
  if (boundary === 'logout') r.session.setToken('next'); if (boundary === 'family') r.app.globalData.family = { id: 'other' }; if (boundary === 'unload') p.onUnload();
  const start = r.patches.length; reply(r.requests.find((o) => o.url.endsWith('/items')),[item()]); await pending; await p.onToggle(tap({ id: 'item' })); assert.equal(r.patches.length,start); assert.equal(r.wx.downloads.length,0);
});
