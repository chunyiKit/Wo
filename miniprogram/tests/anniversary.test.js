const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime: baseRuntime, reply, plain, flush, input, tap } = require('./migration/runtime');
function runtime() {
  const r = baseRuntime();
  r.wx.subscriptionConfig = { available: false, reason: '尚未开通', subscriptions: [] };
  return r;
}
const listPath = './package-anniversary/pages/list/list';
const editPath = './package-anniversary/pages/edit/edit';
const record = (extra = {}) => ({ id: 'date', name: '结婚纪念日', emoji: '💍', event_date: '2020-10-30',
  note: '一起走过的日子', is_lunar: true, days_until: 8, notify_enabled: true, notify_days_before: 7, ...extra });

test('纪念日入口与分包注册一致，带入家庭上下文', () => {
  const r = runtime(), registry = r.load('./utils/plugin-registry');
  assert.equal(registry.pageUrlFor('anniversary', 'family'), '/package-anniversary/pages/list/list?familyId=family');
  const config = require('../app.json');
  assert.ok(config.subpackages.find((p) => p.name === 'anniversary').pages.includes('pages/edit/edit'));
});

test('日期校验与农历倒数复用服务端结果，不在客户端计算周年', () => {
  const f = runtime().load('./package-anniversary/utils/anniversary');
  for (const bad of ['2025-02-29', '2026-13-01', '2026-04-31', '1899-12-31', '2101-01-01', '']) assert.equal(f.validDate(bad), false);
  assert.equal(f.validDate('2024-02-29'), true);
  const rows = f.listView([record(), record({ id: 'today', days_until: 0 })]);
  assert.equal(rows[0].id, 'today'); assert.equal(rows[0].countdown, '就是今天 🎉');
  assert.equal(rows[1].countdown, '还有 8 天'); assert.equal(rows[1].dateLabel, '2020.10.30 · 农历');
});

test('纪念日新增编辑跳转，静默刷新失败保留旧列表', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [record()]);
  const page = r.page(listPath); await page.onLoad({ familyId: 'family' });
  page.onCreate(); page.onEdit(tap({ id: 'date' }));
  assert.match(r.navigations[1], /familyId=family&id=date/);
  const start = r.patches.length;
  r.wx.handler = (o) => o.fail({}); await page.onShow();
  assert.equal(page.data.items.length, 1); assert.ok(page.data.refreshError);
  assert.ok(r.patches.slice(start).every((p) => p.loading !== true));
  r.wx.handler = (o) => reply(o, []); await page.onPullDownRefresh();
  assert.equal(page.data.items.length, 0); assert.equal(page.data.refreshError, '');
});

test('首屏错误可重试，乱序刷新不能覆盖最新结果', async () => {
  const r = runtime(); r.wx.handler = (o) => o.fail({});
  const page = r.page(listPath); await page.onLoad({}); assert.ok(page.data.error);
  r.wx.handler = (o) => reply(o, [record()]); await page.onRetry();
  r.wx.handler = null;
  const old = page.load(), newer = page.load();
  const reads = r.requests.filter((o) => o.url.endsWith('/dates'));
  reply(reads.at(-1), [record({ name: '新的名字' })]); await newer;
  reply(reads.at(-2), []); await old;
  assert.equal(page.data.items[0].name, '新的名字');
});

for (const boundary of ['logout', 'family', 'unload']) {
  test('纪念日列表丢弃迟到响应：' + boundary, async () => {
    const r = runtime(), page = r.page(listPath), pending = page.onLoad({});
    if (boundary === 'logout') r.session.setToken('new-session');
    if (boundary === 'family') r.app.globalData.family = { id: 'other' };
    if (boundary === 'unload') page.onUnload();
    const start = r.patches.length; reply(r.requests[0], [record()]); await pending;
    assert.equal(r.patches.length, start);
  });
}

test('新建纪念日校验后完整提交，重复点击只发一次，成功返回列表', async () => {
  const r = runtime(), page = r.page(editPath); await page.onLoad({});
  await page.onSave(); assert.equal(r.requests.length, 0); assert.match(page.data.formError, /名字/);
  page.onNameInput(input('  结婚纪念日  ')); page.onDateChange(input('2020-10-30'));
  page.onLunarChange(input(true)); page.onEmojiPick(tap({ emoji: '💍' }));
  page.onNoteInput(input('  备注  '));
  const pending = page.onSave(); await page.onSave(); assert.equal(r.requests.length, 1);
  assert.deepEqual(plain(r.requests[0].data), { name: '结婚纪念日', event_date: '2020-10-30', emoji: '💍', note: '备注',
    is_lunar: true, notify_enabled: false, notify_days_before: 1 });
  reply(r.requests[0], record(), 201); await pending;
  assert.deepEqual(r.navigations, ['back']); assert.equal(r.toasts[0].title, '已保存');
  await page.onSave(); assert.equal(r.requests.length, 1);
});

test('编辑预填原纪录，保存失败保留草稿，缺失纪录不能另存为新增', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [record()]);
  const page = r.page(editPath); await page.onLoad({ id: 'date' });
  assert.equal(page.data.notifyEnabled, true); assert.equal(page.data.notifyDaysBefore, 7);
  page.onNameInput(input('新名字')); r.wx.handler = (o) => o.fail({}); await page.onSave();
  assert.equal(r.requests.at(-1).method, 'PUT'); assert.match(r.requests.at(-1).url, /dates\/date$/);
  assert.equal(page.data.name, '新名字'); assert.equal(page.data.saving, false); assert.ok(page.data.formError);
  const r2 = runtime(); r2.wx.handler = (o) => reply(o, []);
  const missing = r2.page(editPath); await missing.onLoad({ id: 'missing' }); await missing.onSave();
  assert.match(missing.data.error, /不存在/); assert.equal(r2.requests.length, 1);
});

test('删除确认期间阻止保存，取消不发请求，404 视作已删除', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [record()]);
  const page = r.page(editPath); await page.onLoad({ id: 'date' });
  let pending = page.onDelete(); await page.onSave(); assert.equal(r.requests.length, 1);
  r.wx.modal.success({ confirm: false }); await pending; assert.equal(page.data.deleting, false);
  r.wx.handler = (o) => reply(o, null, 404);
  pending = page.onDelete(); r.wx.modal.success({ confirm: true }); await pending;
  assert.equal(r.requests.at(-1).method, 'DELETE'); assert.deepEqual(r.navigations, ['back']);
});

test('切换家庭或账号后旧表单不可保存，确认删除的迟到结果也不继续提交', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [record()]);
  const page = r.page(editPath); await page.onLoad({ id: 'date' });
  const pending = page.onDelete(); r.session.setToken('B');
  r.wx.modal.success({ confirm: true }); await pending; await page.onSave();
  assert.equal(r.requests.length, 1); assert.equal(r.navigations.length, 0);
});

async function subscriptionPage() {
  const r = runtime();
  r.wx.subscriptionConfig = { available: true, template_id: 'template', subscriptions: [
    { anniversary_id: 'date', occurrence_date: '2026-11-07', status: 'none' },
  ] };
  r.wx.handler = (o) => reply(o, [record()]);
  const page = r.page(listPath); await page.onLoad({});
  return { r, page };
}

test('点击立即调起一次授权面板，accept 才登记，并锁定重复点击', async () => {
  const { r, page } = await subscriptionPage(); r.wx.handler = null;
  const pending = page.onSubscribe(tap({ id: 'date' }));
  assert.equal(r.wx.subscriptionCalls, 1);
  await page.onSubscribe(tap({ id: 'date' })); assert.equal(r.wx.subscriptionCalls, 1);
  assert.deepEqual(plain(r.wx.subscription.tmplIds), ['template']);
  r.wx.subscription.success({ template: 'accept' }); await flush();
  const post = r.requests.at(-1);
  assert.equal(post.method, 'POST'); assert.match(post.url, /dates\/date\/wechat-subscription$/);
  assert.match(post.data.request_id, /^[0-9a-f-]{36}$/);
  assert.equal(post.data.occurrence_date, '2026-11-07');
  reply(post, { status: 'armed' }); await pending;
  assert.equal(page.data.items[0].canSubscribe, false); assert.equal(page.data.items[0].canCancel, true);
});

for (const result of ['reject', 'ban', 'filter']) {
  test('微信返回 ' + result + ' 不登记授权，不影响纪念日', async () => {
    const { r, page } = await subscriptionPage(); const before = r.requests.length;
    const pending = page.onSubscribe(tap({ id: 'date' }));
    r.wx.subscription.success({ template: result }); await pending;
    assert.equal(r.requests.length, before); assert.equal(page.data.items.length, 1);
    assert.equal(page.data.subscribingId, '');
  });
}

test('授权成功但登记断网时重用同一幂等键重试，不再消耗授权', async () => {
  const { r, page } = await subscriptionPage(); r.wx.handler = (o) => o.fail({});
  let pending = page.onSubscribe(tap({ id: 'date' }));
  r.wx.subscription.success({ template: 'accept' }); await pending;
  const first = plain(r.requests.at(-1).data);
  assert.equal(page.data.items[0].subscriptionAction, '重试登记');
  assert.match(page.data.subscriptionError, /无需重复授权/);
  r.wx.handler = (o) => reply(o, { status: 'armed' });
  await page.onSubscribe(tap({ id: 'date' }));
  assert.equal(r.wx.subscriptionCalls, 1);
  assert.deepEqual(plain(r.requests.at(-1).data), first);
  assert.equal(page.data.items[0].canCancel, true);
});

for (const boundary of ['logout', 'family', 'unload']) {
  test('微信授权面板等待期间 ' + boundary + '，不能登记迟到授权', async () => {
    const { r, page } = await subscriptionPage(); const before = r.requests.length;
    const pending = page.onSubscribe(tap({ id: 'date' }));
    if (boundary === 'logout') r.session.setToken('B');
    if (boundary === 'family') r.app.globalData.family = { id: 'different' };
    if (boundary === 'unload') page.onUnload();
    r.wx.subscription.success({ template: 'accept' }); await pending;
    assert.equal(r.requests.length, before);
  });
}

test('总开关关闭的错误清晰可见，不假报订阅成功', async () => {
  const { r, page } = await subscriptionPage();
  const pending = page.onSubscribe(tap({ id: 'date' }));
  r.wx.subscription.fail({ errCode: 20004 }); await pending;
  assert.match(page.data.subscriptionError, /总开关已关闭/);
  assert.equal(r.requests.filter((o) => o.method === 'POST').length, 0);
});

test('取消本次提醒需要确认，取消后刷新仍保留列表', async () => {
  const { r, page } = await subscriptionPage();
  page.setSubscription('date', 'armed');
  r.wx.handler = (o) => reply(o, o.method === 'DELETE' ? { cancelled: 1 } : [record()]);
  r.wx.subscriptionConfig.subscriptions[0].status = 'cancelled';
  const start = r.patches.length;
  const pending = page.onCancelSubscription(tap({ id: 'date' }));
  r.wx.modal.success({ confirm: true }); await pending;
  assert.equal(page.data.items[0].canSubscribe, true);
  assert.ok(r.patches.slice(start).every((p) => p.loading !== true));
});

test('表单开启提醒时完整保存提前天数，随后列表才能订阅', async () => {
  const r = runtime(), page = r.page(editPath); await page.onLoad({});
  page.onNameInput(input('结婚纪念日')); page.onNotifyChange(input(true));
  page.onReminderPick(tap({ day: 3 }));
  r.wx.handler = (o) => reply(o, record()); await page.onSave();
  assert.equal(r.requests[0].data.notify_enabled, true);
  assert.equal(r.requests[0].data.notify_days_before, 3);
});
