const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime: baseRuntime, reply, plain, flush, input, tap } = require('./migration/runtime');
const listPath = './package-chore/pages/list/list', editPath = './package-chore/pages/edit/edit';
const chore = (extra = {}) => ({ id: 'chore', title: '洗碗', emoji: '🍽️', note: '', assigned_to: 'user', assignee_name: '家人', assignee_emoji: '🐱',
  assignee_avatar_url: '/api/v1/families/family/members/user/avatar?v=1', done: false, recurring: false, completed_at: null, ...extra });
const member = (extra = {}) => ({ user_id: 'user', display_name: '家人', avatar_emoji: '🐱', status: 'active', avatar_url: chore().assignee_avatar_url, ...extra });
const field = (name, value) => ({ ...tap({ field: name }), ...input(value) });
function runtime() {
  const r = baseRuntime(); r.wx.downloads = [];
  r.wx.downloadFile = (o) => { r.wx.downloads.push(o); if (r.wx.downloadHandler) queueMicrotask(() => r.wx.downloadHandler(o)); else queueMicrotask(() => o.success({ statusCode: 200, tempFilePath: '/tmp/avatar.jpg' })); };
  const request = r.wx.request;
  r.wx.config = { available: true, template_id: 'chore-template', status: 'none' };
  r.wx.request = (o) => {
    if (o.url.endsWith('/wechat-subscription') && o.method === 'GET') { r.requests.push(o); queueMicrotask(() => r.wx.statusHandler ? r.wx.statusHandler(o) : reply(o, r.wx.config)); }
    else request.call(r.wx, o);
  };
  r.wx.handler = (o) => reply(o, o.url.endsWith('/members') ? [member()] : [chore()]); return r;
}
test('家务分包与两页家庭路由已注册', async () => {
  const r = runtime(); assert.equal(r.load('./utils/plugin-registry').pageUrlFor('chore', 'family'), '/package-chore/pages/list/list?familyId=family');
  assert.equal(require('../app.json').subpackages.find((p) => p.name === 'chore').pages.length, 2);
  const p = r.page(listPath); await p.onLoad({}); p.onCreate(); p.onEdit(tap({ id: 'chore' })); assert.match(r.navigations[1], /familyId=family&id=chore$/);
});
test('家务筛选与统计准确，负责人显示本人标识和真实头像', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [chore(), chore({ id: 'done', done: true, recurring: true }), chore({ id: 'free', assigned_to: null, assignee_name: null, assignee_avatar_url: null })]);
  const p = r.page(listPath); await p.onLoad({}); await flush(); assert.equal(p.data.items.length, 2); assert.equal(p.data.total, 3); assert.equal(p.data.doneCount, 1); assert.equal(p.data.hasRecurring, true);
  assert.equal(p.data.items[0].assigneeLabel, '家人（我）'); assert.equal(p.data.items[0].avatar, '/tmp/avatar.jpg'); assert.equal(p.data.items[1].assigneeLabel, '未指派');
  assert.equal(r.wx.downloads.length, 1); assert.equal(r.wx.downloads[0].header.Authorization, 'Bearer test-session');
  p.onFilter(tap({ filter: 'done' })); assert.equal(p.data.items[0].id, 'done'); p.onFilter(tap({ filter: 'all' })); assert.equal(p.data.items.length, 3);
});
test('家务首屏失败可重试，静默刷新失败保留列表，乱序刷新仅接收最新结果', async () => {
  const r = runtime(), p = r.page(listPath); r.wx.handler = (o) => o.fail({}); await p.onLoad({}); assert.ok(p.data.error);
  r.wx.handler = (o) => reply(o, [chore()]); await p.onRetry(); const start = r.patches.length;
  r.wx.handler = (o) => o.fail({}); await p.onShow(); assert.equal(p.data.items[0].title, '洗碗'); assert.ok(p.data.refreshError); assert.ok(r.patches.slice(start).every((x) => x.loading !== true));
  r.wx.handler = null; const older = p.load(), newer = p.load(); reply(r.requests.filter((o) => o.url.endsWith('/chores')).at(-1), [chore({ title: '新结果' })]); await newer;
  reply(r.requests.filter((o) => o.url.endsWith('/chores')).at(-2), []); await older; assert.equal(p.data.items[0].title, '新结果');
});
test('完成与重开使用幂等接口，连点不重复，刷新失败仍保留操作结果', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); r.wx.handler = (o) => o.method === 'POST' ? reply(o, chore({ done: o.url.endsWith('/complete') })) : o.fail({});
  let pending = p.onToggle(tap({ id: 'chore' })); await p.onToggle(tap({ id: 'chore' })); await pending;
  assert.equal(r.requests.filter((o) => o.method === 'POST').length, 1); assert.equal(p.data.doneCount, 1); assert.equal(p.data.items.length, 0); assert.ok(p.data.refreshError);
  p.onFilter(tap({ filter: 'done' })); await p.onToggle(tap({ id: 'chore' })); assert.ok(r.requests.some((o) => o.url.endsWith('/reopen'))); assert.equal(p.data.openCount, 1);
});
test('每周重置确认取消不写入，确认后只重开重复家务且保留负责人', async () => {
  const r = runtime(), p = r.page(listPath); const rows = [chore({ done: true, recurring: true }), chore({ id: 'once', done: true })];
  r.wx.handler = (o) => reply(o, rows); await p.onLoad({}); let pending = p.onReset(); r.wx.modal.success({ confirm: false }); await pending; assert.equal(r.requests.length, 2);
  r.wx.handler = (o) => o.method === 'POST' ? reply(o, { reset: 1 }) : o.fail({}); pending = p.onReset(); await p.onReset(); r.wx.modal.success({ confirm: true }); await pending;
  assert.equal(r.requests.filter((o) => o.method === 'POST').length, 1); assert.equal(p._rows[0].done, false); assert.equal(p._rows[0].assigned_to, 'user'); assert.equal(p._rows[1].done, true);
});
test('新增家务校验名称备注，完整提交负责人和重复状态，连点只保存一次', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); await p.onSave(); assert.match(p.data.formError, /名称/);
  p.onInput(field('title', '  洗碗  ')); p.onInput(field('note', 'a'.repeat(501))); await p.onSave(); assert.match(p.data.formError, /500/);
  p.onInput(field('note', '  用温水 ')); p.onEmoji(tap({ emoji: '🧽' })); p.onRecurring(input(true)); p.onMember(tap({ id: 'user' }));
  r.wx.handler = null; const pending = p.onSave(); await p.onSave(); const writes = r.requests.filter((o) => o.method === 'POST'); assert.equal(writes.length, 1);
  assert.deepEqual(plain(writes[0].data), { title: '洗碗', note: '用温水', emoji: '🧽', assigned_to: 'user', recurring: true }); reply(writes[0], chore()); await pending; assert.deepEqual(r.navigations, ['back']);
});
test('成员只允许活跃家庭成员，读取和头像保持家庭鉴权边界', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [member({ avatar_url: undefined }), member({ user_id: 'left', status: 'left' })]);
  const p = r.page(editPath); await p.onLoad({}); await flush(); assert.equal(p.data.members.length, 1); assert.match(r.requests[0].url, /\/families\/family\/members$/);
  assert.equal(r.requests[0].header.Authorization, 'Bearer test-session'); assert.equal(p.data.membersError, ''); assert.equal(p.data.members[0].avatar, ''); p.onMember(tap({ id: 'left' })); assert.equal(p.data.assignedTo, null);
});
test('成员加载失败不丢草稿或静默清空负责人，可独立重试', async () => {
  const r = runtime(); r.wx.handler = (o) => o.url.endsWith('/members') ? o.fail({}) : reply(o, [chore()]); const p = r.page(editPath); await p.onLoad({ id: 'chore' });
  p.onInput(field('title', '草稿家务')); await p.onSave(); assert.match(p.data.formError, /重试加载/); assert.equal(p.data.assignedTo, 'user');
  r.wx.handler = (o) => reply(o, [member()]); await p.onRetryMembers(); assert.equal(p.data.title, '草稿家务'); assert.equal(p.data.assignedTo, 'user'); assert.equal(r.requests.filter((o) => o.url.endsWith('/chores')).length, 1);
});
test('编辑已离家负责人要求重选，暂不指派和关闭重复状态明确传 null 与 false', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, o.url.endsWith('/members') ? [member()] : [chore({ assigned_to: 'left', recurring: true })]);
  const p = r.page(editPath); await p.onLoad({ id: 'chore' }); assert.equal(p.data.assigneeUnavailable, true); await p.onSave(); assert.match(p.data.formError, /原负责人/);
  p.onMember(tap({})); p.onRecurring(input(false)); r.wx.handler = (o) => reply(o, chore()); await p.onSave(); const write = r.requests.find((o) => o.method === 'PUT'); assert.equal(write.data.assigned_to, null); assert.equal(write.data.recurring, false);
});
test('新增保存结果不明禁止盲目重传，明确失败保留草稿可重试', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); p.onInput(field('title', '测试家务')); r.wx.handler = (o) => o.fail({}); await p.onSave(); await p.onSave();
  assert.equal(r.requests.filter((o) => o.method === 'POST').length, 1); assert.equal(p.data.uncertain, true); p.onReturn(); assert.deepEqual(r.navigations, ['back']);
  const r2 = runtime(), p2 = r2.page(editPath); await p2.onLoad({}); p2.onInput(field('title', '测试家务')); r2.wx.handler = (o) => reply(o, null, 400); await p2.onSave(); assert.equal(p2.data.uncertain, false); assert.equal(p2.data.title, '测试家务');
});
test('删除取消不写入，确认期间防止保存，已被删除的 404 可返回列表', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({ id: 'chore' }); let pending = p.onDelete(); await p.onSave(); r.wx.modal.success({ confirm: false }); await pending; assert.equal(r.requests.filter((o) => o.method !== 'GET').length, 0);
  r.wx.handler = (o) => reply(o, null, 404); pending = p.onDelete(); r.wx.modal.success({ confirm: true }); await pending; assert.deepEqual(r.navigations, ['back']);
});
for (const boundary of ['logout','family','unload']) test('家务列表、头像和写入丢弃迟到结果：' + boundary, async () => {
  const r = runtime(), p = r.page(listPath); r.wx.handler = null; const pending = p.onLoad({});
  if (boundary === 'logout') r.session.setToken('next'); if (boundary === 'family') r.app.globalData.family = { id: 'other' }; if (boundary === 'unload') p.onUnload();
  const start = r.patches.length; reply(r.requests[0], [chore()]); await pending; await p.onToggle(tap({ id: 'chore' })); assert.equal(r.patches.length, start); assert.equal(r.wx.downloads.length, 0); assert.equal(r.requests.length, 2);
});
test('编辑成员与保存回包在退出后不更新或返回新账号的页面', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); p.onInput(field('title', '洗碗')); r.wx.handler = null; const pending = p.onSave(); r.session.setToken('next');
  const start = r.patches.length; reply(r.requests.at(-1), chore()); await pending; assert.equal(r.patches.length, start); assert.equal(r.navigations.length, 0);
  const r2 = runtime(), p2 = r2.page(editPath); r2.wx.handler = null; const loading = p2.onLoad({}); p2.onUnload(); const before = r2.patches.length; reply(r2.requests[0], [member()]); await loading;
  assert.equal(r2.patches.length, before); assert.equal(r2.wx.downloads.length, 0);
});
test('订阅本人下一条家务通知，点击立即授权，登记失败复用同一授权重试', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({});
  r.wx.handler = (o) => o.fail({}); let pending = p.onSubscribe(); await p.onSubscribe(); assert.equal(r.wx.subscriptionCalls, 1);
  assert.deepEqual(plain(r.wx.subscription.tmplIds), ['chore-template']); r.wx.subscription.success({ 'chore-template': 'accept' }); await pending;
  assert.equal(p.data.pendingReceipt, true); assert.match(p.data.subscriptionError, /无需重复授权/);
  const first = r.requests.find((o) => o.method === 'POST').data;
  r.wx.handler = (o) => reply(o, { status: 'armed' }); await p.onSubscribe();
  assert.equal(r.wx.subscriptionCalls, 1); assert.deepEqual(plain(r.requests.at(-1).data), plain(first)); assert.equal(p.data.canSubscribe, false); assert.equal(p.data.canCancel, true);
  r.wx.handler = (o) => reply(o, { cancelled: 1 }); await p.onCancelSubscription(); assert.equal(p.data.canCancel, false); assert.equal(p.data.canSubscribe, true);
});
test('拒绝授权、模板变化和不支持订阅时不误登记，已发送后可再次订阅', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); let pending = p.onSubscribe(); r.wx.subscription.success({ 'chore-template': 'reject' }); await pending;
  assert.equal(r.requests.filter((o) => o.method === 'POST').length, 0);
  r.wx.handler = (o) => reply(o, null, 409); pending = p.onSubscribe(); r.wx.subscription.success({ 'chore-template': 'accept' }); await pending; assert.equal(p.data.pendingReceipt, false);
  r.wx.config.status = 'sent'; await p.load(); assert.equal(p.data.canSubscribe, true);
  delete r.wx.requestSubscribeMessage; await p.onSubscribe(); assert.match(p.data.subscriptionError, /不支持/);
});
test('换号后迟到的微信授权不能为新账号登记，服务状态失败不影响家务列表', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); const pending = p.onSubscribe(); r.session.setToken('new'); const before = r.patches.length;
  r.wx.subscription.success({ 'chore-template': 'accept' }); await pending; assert.equal(r.patches.length, before); assert.equal(r.requests.filter((o) => o.method === 'POST').length, 0);
  const r2 = runtime(), p2 = r2.page(listPath); r2.wx.statusHandler = (o) => o.fail({}); await p2.onLoad({}); assert.equal(p2.data.items.length, 1); assert.match(p2.data.subscriptionError, /状态加载失败/); assert.equal(p2.data.canSubscribe, false);
});
test('手动催办连点防重，结果不明先核对，未指派或已完成不催办', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); r.wx.handler = (o) => o.fail({});
  const pending = p.onRemind(tap({ id: 'chore' })); await p.onRemind(tap({ id: 'chore' })); await pending;
  assert.match(p.data.actionError, /避免重复催办/); assert.equal(p.data.items[0].remindUncertain, true); await p.onRemind(tap({ id: 'chore' }));
  assert.equal(r.requests.filter((o) => o.method === 'POST').length, 1);
  const r2 = runtime(), p2 = r2.page(listPath); r2.wx.handler = (o) => reply(o, [chore({ assigned_to: null }), chore({ id: 'done', done: true })]); await p2.onLoad({});
  await p2.onRemind(tap({ id: 'chore' })); await p2.onRemind(tap({ id: 'done' })); assert.equal(r2.requests.filter((o) => o.method === 'POST').length, 0);
});
