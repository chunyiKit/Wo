const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime: baseRuntime, reply, plain, flush, input, tap } = require('./migration/runtime');
const listPath = './package-movie/pages/list/list', editPath = './package-movie/pages/edit/edit', discoverPath = './package-movie/pages/discover/discover';
const movie = (extra = {}) => ({ id: 'movie', title: '电影测试', note: '一家人一起看', watched: false, ai_status: 'ready', tmdb_rating: 8.45, intro: '简介', poster_url: null, ...extra });
const discovered = (extra = {}) => ({ tmdb_id: 10, title: '片库测试', overview: '完整简介', tmdb_rating: 8.45, release_date: '2026-01-02', poster_url: null, already_added: false, ...extra });
function runtime() {
  const r = baseRuntime(); r.wx.handler = (o) => reply(o, o.url.endsWith('/discover/genres') ? [{ id: 18, name: '剧情' }, { id: 35, name: '喜剧' }]
    : o.url.includes('/discover?') ? [discovered()] : [movie()]);
  r.wx.downloads = []; r.wx.downloadFile = (o) => { r.wx.downloads.push(o); return {}; }; return r;
}
const field = (name, value) => ({ ...tap({ field: name }), ...input(value) });
test('电影三页分包已注册，家庭上下文贯穿片库和编辑路由', async () => {
  const r = runtime(); assert.equal(r.load('./utils/plugin-registry').pageUrlFor('movie', 'family'), '/package-movie/pages/list/list?familyId=family');
  assert.equal(require('../app.json').subpackages.find((p) => p.name === 'movie').pages.length, 3);
  const p = r.page(listPath); await p.onLoad({}); p.onCreate(); p.onEdit(tap({ id: 'movie' })); p.onDiscover();
  assert.match(r.navigations[1], /familyId=family&id=movie$/); assert.match(r.navigations[2], /discover\?familyId=family$/);
});
test('片单想看看过筛选，静默刷新失败保留旧列表，首屏可重试', async () => {
  const r = runtime(), p = r.page(listPath); r.wx.handler = (o) => o.fail({}); await p.onLoad({}); assert.ok(p.data.error);
  r.wx.handler = (o) => reply(o, [movie(), movie({ id: 'watched', watched: true })]); await p.onRetry();
  p.onTab(tap({ watched: 'yes' })); assert.equal(p.data.items[0].id, 'watched'); assert.equal(p.data.wantCount, 1);
  const start = r.patches.length; r.wx.handler = (o) => o.fail({}); await p.onShow(); assert.equal(p.data.items.length, 1); assert.ok(p.data.refreshError);
  assert.ok(r.patches.slice(start).every((patch) => patch.loading !== true));
});
test('补充轮询有限次、仅静默更新；隐藏和卸载时停止', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [movie({ ai_status: 'pending' })]); const p = r.page(listPath); await p.onLoad({});
  let polls = 0; const start = r.patches.length;
  while (r.timers.size) { const entry = r.timers.entries().next().value; r.timers.delete(entry[0]); assert.equal(entry[1].delay, 5000); await entry[1].fn(); if (++polls > 6) assert.fail('轮询未按预算停止'); }
  assert.equal(polls, 6); assert.ok(r.patches.slice(start).every((patch) => patch.loading !== true)); await p.onShow(); assert.equal(r.timers.size, 1);
  p.onHide(); assert.equal(r.timers.size, 0); await p.onShow(); p.onUnload(); assert.equal(r.timers.size, 0);
});
test('片单乱序与跨页面响应不能覆盖新结果', async () => {
  const r = runtime(); r.wx.handler = null; const p = r.page(listPath), older = p.onLoad({}), newer = p.onRetry();
  reply(r.requests[1], [movie({ title: '最新' })]); await newer; reply(r.requests[0], []); await older; assert.equal(p.data.items[0].title, '最新');
  const pending = p.load(); p.onUnload(); const before = r.patches.length; reply(r.requests.at(-1), []); await pending; assert.equal(r.patches.length, before);
});
test('看过切换与补充重试防重复写入，不改片名备注', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); r.wx.handler = null;
  const pending = p.onToggle(tap({ id: 'movie' })); await p.onToggle(tap({ id: 'movie' })); assert.equal(r.requests.length, 2); assert.deepEqual(plain(r.requests[1].data), { watched: true });
  reply(r.requests[1], movie({ watched: true })); await flush(); reply(r.requests[2], [movie({ watched: true })]); await pending;
  assert.equal(p.data.wantCount, 0); p.onTab(tap({ watched: 'yes' })); assert.equal(p.data.items.length, 1);
  r.wx.handler = (o) => reply(o, o.method === 'POST' ? movie({ ai_status: 'pending' }) : [movie({ ai_status: 'pending' })]); await p.onEnrich(tap({ id: 'movie' }));
  assert.ok(r.requests.some((o) => o.method === 'POST' && /\/enrich$/.test(o.url))); assert.equal(r.timers.size, 1); p.onUnload();
});
test('海报严格校验当前家庭和代理查询参数，图片失败回退，版本未变保留旧图', async () => {
  const r = runtime(), ctx = r.load('./utils/plugin-context').pluginContext({}, 'movie');
  for (const path of ['https://evil.test/1.jpg', '/api/v1/families/other/plugins/movie/discover/poster?path=%2Fabc.jpg',
    '/api/v1/families/family/plugins/movie/discover/poster?path=https%3A%2F%2Fevil.test',
    '/api/v1/families/family/plugins/movie/discover/poster?path=%2F..%2Fabc.jpg',
    '/api/v1/families/family/plugins/movie/discover/poster?path=%2Fabc.jpg&next=evil',
    '/api/v1/families/family/plugins/movie/discover/poster?path=%2Fabc.svg']) assert.equal(await ctx.image(path), '');
  const good = '/api/v1/families/family/plugins/movie/discover/poster?path=%2Fabc-123.jpg'; const downloaded = ctx.image(good);
  assert.equal(r.wx.downloads.length, 1); assert.equal(r.wx.downloads[0].header.Authorization, 'Bearer test-session'); r.wx.downloads[0].success({ statusCode: 200, tempFilePath: '/tmp/poster.jpg' }); assert.equal(await downloaded, '/tmp/poster.jpg');
  const recipeCtx = r.load('./utils/plugin-context').pluginContext({}, 'recipe'); assert.equal(await recipeCtx.image(good), '');
  r.wx.handler = (o) => reply(o, [movie({ poster_url: '/api/v1/families/family/plugins/movie/movies/movie/poster?v=1' })]);
  const p = r.page(listPath); await p.onLoad({}); assert.equal(p.data.loading, false); r.wx.downloads[1].success({ statusCode: 200, tempFilePath: '/tmp/saved.jpg' }); await flush();
  const start = r.patches.length; await p.onShow(); assert.equal(p.data.items[0].cover, '/tmp/saved.jpg');
  assert.ok(r.patches.slice(start).every((patch) => !patch.items || patch.items[0].cover === '/tmp/saved.jpg'));
  p.onImageError(tap({ id: 'movie' })); assert.equal(p.data.items[0].cover, '');
});
test('海报并发限制为四张，页面失效后不启动后续下载', async () => {
  const r = runtime(), ctx = r.load('./utils/plugin-context').pluginContext({}, 'movie'); let active = true;
  const rows = Array.from({ length: 8 }, (_, i) => movie({ id: String(i), poster_url: '/api/v1/families/family/plugins/movie/movies/' + i + '/poster?v=1' }));
  const pending = r.load('./package-movie/utils/movie').posters(ctx, rows, () => active, () => assert.fail('失效后不应回写'));
  assert.equal(r.wx.downloads.length, 4); active = false; r.wx.downloads.forEach((o) => o.success({ statusCode: 200, tempFilePath: '/tmp/p.jpg' })); await pending; assert.equal(r.wx.downloads.length, 4);
});
test('电影新增校验、保存防重，新增不携带看过状态', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); await p.onSave(); assert.ok(p.data.formError); assert.equal(r.requests.length, 0);
  p.onInput(field('title', '  新电影 ')); p.onInput(field('note', 'x'.repeat(501))); await p.onSave(); assert.match(p.data.formError, /500/);
  p.onInput(field('note', '  周末一起看 ')); r.wx.handler = null; const pending = p.onSave(); await p.onSave(); assert.equal(r.requests.length, 1);
  assert.deepEqual(plain(r.requests[0].data), { title: '新电影', note: '周末一起看' }); reply(r.requests[0], movie(), 201); await pending; assert.deepEqual(r.navigations, ['back']);
});
test('编辑完整简介、看过状态与清空备注可保存；丢失记录不能新增', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({ id: 'movie' }); assert.equal(p.data.movie.ratingLabel, '★ 8.4 TMDB'); assert.equal(p.data.movie.intro, '简介');
  p.onInput(field('note', '')); p.onWatched(input(true)); r.wx.handler = (o) => reply(o, movie()); await p.onSave(); assert.deepEqual(plain(r.requests.at(-1).data), { title: '电影测试', note: null, watched: true }); assert.equal(r.requests.at(-1).method, 'PUT');
  const r2 = runtime(); r2.wx.handler = (o) => reply(o, []); const p2 = r2.page(editPath); await p2.onLoad({ id: 'gone' }); await p2.onSave(); assert.ok(p2.data.error); assert.equal(r2.requests.length, 1);
});
test('删除先确认，取消无写入，确认等待时禁止保存；404视为已删除', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({ id: 'movie' }); let pending = p.onDelete(); await p.onSave(); r.wx.modal.success({ confirm: false }); await pending; assert.equal(r.requests.length, 1);
  pending = p.onDelete(); r.wx.handler = (o) => reply(o, null, 404); r.wx.modal.success({ confirm: true }); await pending; assert.deepEqual(r.navigations, ['back']);
});
test('片库类型多选与排序按参数发送，旧筛选结果及旧翻页响应被丢弃', async () => {
  const r = runtime(), p = r.page(discoverPath); await p.onLoad({}); await flush(); r.wx.handler = null;
  const more = p.onMore(); const filter = p.onGenre(tap({ id: 18 })); assert.match(r.requests.at(-1).url, /page=1&genres=18$/);
  reply(r.requests.at(-1), [discovered({ title: '剧情' })]); await filter; reply(r.requests.at(-2), [discovered({ tmdb_id: 20 })]); await more; assert.equal(p.data.items.length, 1);
  const old = p.onGenre(tap({ id: 35 })), newest = p.onSort(tap({ sort: 'rating' })); assert.match(r.requests.at(-1).url, /sort=rating&page=1&genres=18,35$/);
  reply(r.requests.at(-1), [discovered({ title: '最新高分' })]); await newest; reply(r.requests.at(-2), []); await old; assert.equal(p.data.items[0].title, '最新高分');
});
test('片库分页去重、加载更多失败可重试，空页与500页封顶停止', async () => {
  const r = runtime(), p = r.page(discoverPath); await p.onLoad({}); r.wx.handler = (o) => reply(o, [discovered(), discovered({ tmdb_id: 20 })]); await p.onReachBottom(); assert.equal(p.data.items.length, 2);
  r.wx.handler = (o) => o.fail({}); await p.onMore(); assert.ok(p.data.moreError); assert.equal(p.data.items.length, 2);
  r.wx.handler = (o) => reply(o, []); await p.onMore(); assert.equal(p.data.hasMore, false); const before = r.requests.length; await p.onReachBottom(); assert.equal(r.requests.length, before);
  p._page = 499; p.setData({ hasMore: true }); r.wx.handler = (o) => reply(o, [discovered({ tmdb_id: 30 })]); await p.onMore(); assert.equal(p.data.hasMore, false);
});
test('片库类型失败不阻塞浏览；刷新失败保留旧结果，首次失败可重试', async () => {
  const r = runtime(), p = r.page(discoverPath); r.wx.handler = (o) => o.url.endsWith('/genres') ? o.fail({}) : reply(o, [discovered()]); await p.onLoad({}); await flush(); assert.ok(p.data.genreError); assert.equal(p.data.items.length, 1);
  const before = r.patches.length; r.wx.handler = (o) => o.fail({}); await p.onPullDownRefresh(); assert.ok(p.data.refreshError); assert.equal(p.data.items.length, 1); assert.ok(r.patches.slice(before).every((patch) => patch.loading !== true));
  const r2 = runtime(), p2 = r2.page(discoverPath); r2.wx.handler = (o) => o.fail({}); await p2.onLoad({}); assert.ok(p2.data.error); r2.wx.handler = (o) => reply(o, [discovered()]); await p2.onRetry(); assert.equal(p2.data.items.length, 1);
});
test('片库详情、取消、加入防重复，服务端已添加结果可正确更新角标', async () => {
  const r = runtime(), p = r.page(discoverPath); await p.onLoad({}); p.onDetail(tap({ id: 10 })); assert.equal(p.data.detail.year, '2026'); p.onCloseDetail(); assert.equal(r.requests.length, 2);
  p.onDetail(tap({ id: 10 })); r.wx.handler = null; const pending = p.onAdd(); await p.onAdd(); p.onCloseDetail(); assert.ok(p.data.detail); assert.equal(r.requests.length, 3); assert.deepEqual(plain(r.requests.at(-1).data), { tmdb_id: 10 });
  reply(r.requests.at(-1), movie(), 201); await pending; assert.equal(p.data.detail, null); assert.equal(p.data.items[0].already_added, true);
  p.onDetail(tap({ id: 10 })); await p.onAdd(); assert.equal(r.requests.length, 3);
  p._rows[0].already_added = false; p.onDetail(tap({ id: 10 })); r.wx.handler = (o) => o.success({ statusCode: 400, data: { success: false, error: { message: '这部已经在片单里了' } } }); await p.onAdd(); assert.equal(p.data.items[0].already_added, true);
});
for (const boundary of ['logout', 'family', 'unload']) test('片库图片、迟到结果与写入遵守会话边界：' + boundary, async () => {
  const r = runtime(); r.wx.handler = null; const p = r.page(discoverPath), pending = p.onLoad({});
  if (boundary === 'logout') r.session.setToken('other'); if (boundary === 'family') r.app.globalData.family = { id: 'other' }; if (boundary === 'unload') p.onUnload();
  const before = r.patches.length; reply(r.requests[0], []); reply(r.requests[1], [discovered()]); await pending; assert.equal(r.patches.length, before); await p.onAdd(); assert.equal(r.requests.length, 2);
});
