const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime: baseRuntime, reply, plain, flush, input, tap } = require('./migration/runtime');
const listPath = './package-recipe/pages/list/list', editPath = './package-recipe/pages/edit/edit', detailPath = './package-recipe/pages/detail/detail';
const recipe = (extra = {}) => ({ id: 'recipe', name: '番茄炒蛋', emoji: '🍅', category: '午餐', minutes: 15, difficulty: 1,
  servings: 2, note: '少放盐', ingredients: [{ name: '番茄', amount: '2 个' }, { name: '鸡蛋', amount: '3 个' }], steps: ['炒蛋', '放番茄'],
  creator_name: '家人', creator_emoji: '🐱', creator_avatar_url: null, cover_url: null, ...extra });
function runtime() {
  const r = baseRuntime(); r.wx.handler = (o) => reply(o, o.url.endsWith('/tags') ? ['午餐', '晚餐'] : recipe());
  r.wx.downloads = []; r.wx.downloadFile = (o) => { r.wx.downloads.push(o); return {}; };
  r.wx.uploadFile = (o) => { r.requests.push(o); if (r.wx.uploadHandler) queueMicrotask(() => r.wx.uploadHandler(o)); return {}; };
  return r;
}
const field = (name, value) => ({ ...tap({ field: name }), ...input(value) });
test('菜谱分包注册，家庭上下文路由一致', () => {
  const r = runtime(); assert.equal(r.load('./utils/plugin-registry').pageUrlFor('recipe', 'family'), '/package-recipe/pages/list/list?familyId=family');
  assert.equal(require('../app.json').subpackages.find((p) => p.name === 'recipe').pages.length, 3);
});
test('菜谱列表分类筛选、增改返回静默刷新，失败保留已加载数据', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [recipe(), recipe({ id: 'other', category: '晚餐' })]);
  const p = r.page(listPath); await p.onLoad({}); p.onFilter(tap({ category: '晚餐' })); assert.equal(p.data.items[0].id, 'other');
  p.onCreate(); p.onDetail(tap({ id: 'other' })); assert.match(r.navigations[1], /familyId=family&id=other/);
  const start = r.patches.length; r.wx.handler = (o) => o.fail({}); await p.onShow();
  assert.equal(p.data.items.length, 1); assert.ok(p.data.refreshError); assert.ok(r.patches.slice(start).every((x) => x.loading !== true));
  r.wx.handler = (o) => reply(o, []); await p.onPullDownRefresh(); assert.equal(p.data.category, ''); assert.equal(p.data.total, 0);
});
test('菜谱首次失败可重试，迟到的旧刷新不能覆盖最新列表', async () => {
  const r = runtime(); r.wx.handler = (o) => o.fail({}); const p = r.page(listPath); await p.onLoad({}); assert.ok(p.data.error);
  r.wx.handler = null; const older = p.load(), newer = p.onRetry(); reply(r.requests.at(-1), [recipe({ name: '新菜' })]); await newer;
  reply(r.requests.at(-2), []); await older; assert.equal(p.data.items[0].name, '新菜');
});
for (const boundary of ['logout', 'family', 'unload']) test('菜谱列表与图片响应遵守会话边界：' + boundary, async () => {
  const r = runtime(); r.wx.handler = null; const p = r.page(listPath), pending = p.onLoad({});
  if (boundary === 'logout') r.session.setToken('next'); if (boundary === 'family') r.app.globalData.family = { id: 'next' }; if (boundary === 'unload') p.onUnload();
  const start = r.patches.length; reply(r.requests[0], [recipe()]); await pending; assert.equal(start, r.patches.length);
});
test('封面与真实头像带鉴权下载，外站、跨家庭、编码绕路不携带 token', async () => {
  const r = runtime(), ctx = r.load('./utils/plugin-context').pluginContext({}, 'recipe');
  for (const path of ['https://evil.test/image', '/api/v1/families/other/members/user/avatar?v=1', '/api/v1/families/family/%2E%2E/other', '/api/v1/families/family/../other']) assert.equal(await ctx.image(path), '');
  assert.equal(r.wx.downloads.length, 0);
  const path = '/api/v1/families/family/members/user/avatar?v=2', pending = ctx.image(path), duplicate = ctx.image(path);
  assert.equal(r.wx.downloads.length, 1); assert.equal(r.wx.downloads[0].header.Authorization, 'Bearer test-session');
  r.wx.downloads[0].success({ statusCode: 200, tempFilePath: '/tmp/avatar.png' }); assert.equal(await pending, '/tmp/avatar.png'); await duplicate;
  const late = ctx.image(path.replace('v=2', 'v=3')); ctx.close(); r.wx.downloads[1].success({ statusCode: 200, tempFilePath: '/tmp/late.png' }); await assert.rejects(late);
});
test('详情展示真实作者头像和封面，图片不阻塞文本首屏，失败回退 emoji', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, recipe({ cover_url: '/api/v1/families/family/plugins/recipe/recipes/recipe/cover?v=2', creator_avatar_url: '/api/v1/families/family/members/user/avatar?v=3' }));
  const p = r.page(detailPath); await p.onLoad({ id: 'recipe' }); assert.equal(p.data.loading, false); assert.equal(p.data.recipe.cover, '');
  assert.equal(r.wx.downloads.length, 2); r.wx.downloads[0].success({ statusCode: 200, tempFilePath: '/tmp/cover.png' }); r.wx.downloads[1].success({ statusCode: 200, tempFilePath: '/tmp/avatar.png' }); await flush();
  assert.equal(p.data.recipe.avatar, '/tmp/avatar.png'); p.onImageError(tap({ field: 'avatar' })); assert.equal(p.data.recipe.avatar, '');
});
test('编辑新增字段与动态行完整保存，校验数字边界和空菜名', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); await flush(); const before = r.requests.length;
  await p.onSave(); assert.equal(r.requests.length, before); assert.match(p.data.formError, /菜名/);
  p.onFieldInput(field('name', '  番茄炒蛋 ')); p.onFieldInput(field('minutes', '-1')); await p.onSave(); assert.match(p.data.formError, /时长/);
  p.onFieldInput(field('minutes', '15')); p.onFieldInput(field('servings', '100')); await p.onSave(); assert.match(p.data.formError, /份量/);
  p.onFieldInput(field('servings', '2')); p.onCategory(tap({ category: '午餐' }));
  p.onArrayInput({ ...tap({ kind: 'ingredients', key: p.data.ingredients[0].key, field: 'name' }), ...input(' 番茄 ') });
  p.onAddRow(tap({ kind: 'steps' })); p.onArrayInput({ ...tap({ kind: 'steps', key: p.data.steps[1].key, field: 'text' }), ...input(' 炒熟 ' ) });
  r.wx.handler = null; const pending = p.onSave(); await p.onSave(); assert.equal(r.requests.length, before + 1);
  assert.deepEqual(plain(r.requests.at(-1).data.ingredients), [{ name: '番茄', amount: '' }]); assert.deepEqual(plain(r.requests.at(-1).data.steps), ['炒熟']);
  reply(r.requests.at(-1), recipe(), 201); await pending; assert.deepEqual(r.navigations, ['back']);
});
test('新菜谱封面上传失败后重试 PUT 同一 id，不再重复新增', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); p.onFieldInput(field('name', '新菜')); p.setData({ pendingCover: '/tmp/photo.jpg' });
  r.wx.uploadHandler = (o) => o.fail({}); await p.onSave(); assert.equal(p.id, 'recipe'); assert.match(p.data.formError, /菜谱已保存/); assert.equal(p.data.saving, false);
  r.wx.uploadHandler = (o) => o.success({ statusCode: 200, data: JSON.stringify({ success: true, data: recipe() }) }); await p.onSave();
  const writes = r.requests.filter((o) => o.method === 'POST' || o.method === 'PUT'); assert.equal(writes.filter((o) => o.method === 'POST').length, 1); assert.equal(writes.at(-1).method, 'PUT');
  assert.ok(r.requests.some((o) => /\/cover$/.test(o.url) && o.header.Authorization === 'Bearer test-session')); assert.deepEqual(r.navigations, ['back']);
});
test('编辑保留原字段、移除封面，标签新建与长按删除需要确认', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, o.url.includes('/tags') ? ['午餐', '新分类'] : recipe({ cover_url: '/api/v1/families/family/plugins/recipe/recipes/recipe/cover?v=1' }));
  const p = r.page(editPath); await p.onLoad({ id: 'recipe' }); await flush(); assert.equal(p.data.ingredients.length, 2); p.onClearCover();
  p.onFieldInput(field('newTag', '新分类')); await p.onAddTag(); assert.equal(p.data.category, '新分类');
  const deleting = p.onDeleteTag(tap({ category: '新分类' })); assert.match(r.wx.modal.content, /不受影响/); r.wx.modal.success({ confirm: true }); await deleting;
  assert.equal(p.data.category, ''); assert.ok(r.requests.some((o) => o.method === 'DELETE' && /tags\?name=/.test(o.url)));
  await p.onSave(); assert.ok(r.requests.some((o) => o.method === 'DELETE' && /\/cover$/.test(o.url)));
});
test('选择封面区分拍照和相册，取消不改已保存封面', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({});
  r.wx.showActionSheet = (o) => { r.wx.action = o; }; r.wx.chooseMedia = (o) => { r.wx.chooser = o; };
  let pending = p.onPickCover(); r.wx.action.success({ tapIndex: 1 }); await flush(); assert.deepEqual(plain(r.wx.chooser.sourceType), ['album']);
  r.wx.chooser.success({ tempFiles: [{ tempFilePath: '/tmp/new.jpg' }] }); await pending; assert.equal(p.data.pendingCover, '/tmp/new.jpg');
  pending = p.onPickCover(); r.wx.action.fail({ errMsg: 'showActionSheet:fail cancel' }); await pending; assert.equal(p.data.pendingCover, '/tmp/new.jpg'); assert.equal(p.data.picking, false);
});
test('迟到的分类加载不能覆盖刚添加成功的新标签', async () => {
  const r = runtime(); r.wx.handler = null; const p = r.page(editPath); await p.onLoad({});
  const old = r.requests[0]; p.onFieldInput(field('newTag', '新分类'));
  const pending = p.onAddTag(); reply(r.requests.at(-1), ['新分类']); await pending;
  reply(old, ['旧分类']); await flush(); assert.deepEqual(plain(p.data.tags), ['新分类']);
});
test('详情删除先确认，取消无写入，404 可返回列表', async () => {
  const r = runtime(), p = r.page(detailPath); await p.onLoad({ id: 'recipe' }); let pending = p.onDelete();
  r.wx.modal.success({ confirm: false }); await pending; assert.equal(r.requests.length, 1);
  r.wx.handler = (o) => reply(o, null, 404); pending = p.onDelete(); p.onEdit(); r.wx.modal.success({ confirm: true }); await pending; assert.deepEqual(r.navigations, ['back']);
});
test('食材加入采买默认全选，可取消；部分成功仅重试明确失败项', async () => {
  const r = runtime(), p = r.page(detailPath); await p.onLoad({ id: 'recipe' }); p.onOpenBuy(); assert.equal(p.data.buyCount, 2);
  p.onToggleAll(); assert.equal(p.data.buyCount, 0); p.onToggleAll();
  r.wx.handler = (o) => reply(o, null, o.data.name === '番茄' ? 201 : 400); await p.onConfirmBuy(); assert.equal(p.data.buyCount, 1); assert.ok(p.data.buyError);
  const bought = r.requests.filter((o) => /stock\/buys$/.test(o.url)); assert.equal(bought.length, 2); assert.equal(bought[0].data.want_qty, '2 个');
  r.wx.handler = (o) => reply(o, {}, 201); await p.onConfirmBuy(); assert.equal(r.requests.at(-1).data.name, '鸡蛋'); assert.equal(p.data.buyOpen, false);
});
test('采买网络结果不明不盲目重发，离开页面后丢弃响应', async () => {
  const r = runtime(), p = r.page(detailPath); await p.onLoad({ id: 'recipe' }); p.onOpenBuy(); r.wx.handler = (o) => o.fail({}); await p.onConfirmBuy();
  assert.equal(p.data.buyUncertain, true); const count = r.requests.length; await p.onConfirmBuy(); assert.equal(r.requests.length, count);
  p.onCloseBuy(); p.onOpenBuy(); r.wx.handler = null; const pending = p.onConfirmBuy(); await p.onConfirmBuy(); const start = r.patches.length; p.onUnload();
  for (const o of r.requests.slice(count)) reply(o, {}, 201); await pending; assert.equal(r.patches.length, start);
});
