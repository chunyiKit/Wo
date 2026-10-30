const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime: baseRuntime, reply, plain, flush, input, tap } = require('./migration/runtime');
const listPath = './package-stock/pages/list/list', editPath = './package-stock/pages/edit/edit';
const item = (extra = {}) => ({ id: 'stock', name: '洗衣液', emoji: '🧴', qty: 1, unit: '瓶', low_at: 1, is_low: true, note: '', ...extra });
const buy = (extra = {}) => ({ id: 'buy', name: '洗衣液', emoji: '🧴', want_qty: '2 瓶', bought: false, note: '', stock_item_id: 'stock', ...extra });
function runtime() {
  const r = baseRuntime(); r.wx.handler = (o) => reply(o, o.url.endsWith('/items') ? [item()] : [buy()]); return r;
}
const field = (name, value) => ({ ...tap({ field: name }), ...input(value) });
test('囤货分包和家庭上下文路由已注册，采买可从首页直达', async () => {
  const r = runtime(); assert.equal(r.load('./utils/plugin-registry').pageUrlFor('stock', 'family'), '/package-stock/pages/list/list?familyId=family');
  assert.equal(require('../app.json').subpackages.find((p) => p.name === 'stock').pages.length, 2);
  const p = r.page(listPath); await p.onLoad({ tab: 'buy' }); p.onCreate(); p.onEdit(tap({ kind: 'buy', id: 'buy' }));
  assert.equal(p.data.tab, 'buy'); assert.match(r.navigations[0], /kind=buy/); assert.match(r.navigations[1], /kind=buy&id=buy/);
});
test('库存告急与采买状态筛选，分类与数量准确', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, o.url.endsWith('/items') ? [item(), item({ id: 'normal', qty: 3, is_low: false })]
    : [buy(), buy({ id: 'food', note: '来自菜谱「汤」' }), buy({ id: 'done', bought: true })]);
  const p = r.page(listPath); await p.onLoad({}); p.onLowFilter(tap({ low: 'yes' })); assert.equal(p.data.stocks.length, 1); assert.equal(p.data.lowCount, 1);
  assert.equal(p.data.openCount, 2); assert.equal(p.data.buys[1].source, '食材采买');
  p.onBuyFilter(tap({ filter: 'bought' })); assert.equal(p.data.buys[0].id, 'done'); p.onBuyFilter(tap({ filter: 'all' })); assert.equal(p.data.buys.length, 3);
});
test('静默刷新保留列表，首次失败可重试；迟到响应不能覆盖新结果', async () => {
  const r = runtime(), p = r.page(listPath); r.wx.handler = (o) => o.fail({}); await p.onLoad({}); assert.ok(p.data.error);
  r.wx.handler = (o) => reply(o, o.url.endsWith('/items') ? [item()] : [buy()]); await p.onRetry();
  const start = r.patches.length; r.wx.handler = (o) => o.fail({}); await p.onShow(); assert.equal(p.data.stocks.length, 1); assert.ok(p.data.refreshError);
  assert.ok(r.patches.slice(start).every((patch) => patch.loading !== true));
  r.wx.handler = null; const older = p.load(), newer = p.load(); reply(r.requests.at(-2), [item({ name: '新存量' })]); reply(r.requests.at(-1), []); await newer;
  reply(r.requests.at(-4), []); reply(r.requests.at(-3), []); await older; assert.equal(p.data.stocks[0].name, '新存量');
});
for (const boundary of ['logout', 'family', 'unload']) test('囤货列表和写入遵守会话边界：' + boundary, async () => {
  const r = runtime(); r.wx.handler = null; const p = r.page(listPath), pending = p.onLoad({});
  if (boundary === 'logout') r.session.setToken('next'); if (boundary === 'family') r.app.globalData.family = { id: 'next' }; if (boundary === 'unload') p.onUnload();
  const start = r.patches.length; reply(r.requests[0], [item()]); reply(r.requests[1], [buy()]); await pending; p.onToBuy(tap({ id: 'stock' }));
  assert.equal(r.patches.length, start); assert.equal(r.requests.length, 2);
});
test('库存数量只提交 qty，边界不越界，重复点击无并行写入', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); r.wx.handler = null;
  const pending = p.onBump(tap({ id: 'stock', delta: -1 })); await p.onBump(tap({ id: 'stock', delta: 1 }));
  assert.equal(r.requests.length, 3); assert.deepEqual(plain(r.requests[2].data), { qty: 0 });
  reply(r.requests[2], item({ qty: 0 })); await flush(); reply(r.requests[3], [item({ qty: 0 })]); reply(r.requests[4], [buy()]); await pending;
  await p.onBump(tap({ id: 'stock', delta: -1 })); assert.equal(r.requests.length, 5);
  p._stocks[0].qty = 2147483647; await p.onBump(tap({ id: 'stock', delta: 1 })); assert.equal(r.requests.length, 5);
});
test('库存补货使用服务端去重接口，不直接重复新增采买', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({});
  r.wx.handler = (o) => reply(o, o.method === 'POST' ? buy() : o.url.endsWith('/items') ? [item()] : [buy()]);
  await p.onToBuy(tap({ id: 'stock' })); await p.onToBuy(tap({ id: 'stock' })); assert.equal(p.data.openCount, 1);
  assert.ok(r.requests.filter((o) => o.method === 'POST').every((o) => /\/items\/stock\/to-buy$/.test(o.url)));
});
test('买到弹层可取消，仅标记不入库，重开不回退库存', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); p.onToggleBought(tap({ id: 'buy' })); p.onCloseRestock();
  assert.equal(r.requests.length, 2); assert.equal(p.data.restockOpen, false); p.onToggleBought(tap({ id: 'buy' }));
  r.wx.handler = (o) => reply(o, o.method === 'POST' ? buy({ bought: !o.url.endsWith('/reopen') }) : o.url.endsWith('/items') ? [item()] : [buy({ bought: true })]);
  await p.onBoughtOnly(); assert.deepEqual(plain(r.requests.find((o) => /\/bought$/.test(o.url)).data), { into_stock_qty: null });
  await p.onToggleBought(tap({ id: 'buy' })); assert.ok(r.requests.some((o) => /\/reopen$/.test(o.url))); assert.ok(!r.requests.some((o) => o.method === 'PUT'));
});
test('入库必须为正整数，同一次操作不能重复提交，刷新期间不闪屏', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); p.onToggleBought(tap({ id: 'buy' }));
  for (const invalid of ['0', '-1', '1.5', '2147483648']) { p.onQtyInput(input(invalid)); await p.onRestock(); assert.ok(p.data.restockError); }
  assert.equal(r.requests.length, 2); p.onQtyInput(input('3')); r.wx.handler = null; const start = r.patches.length;
  p._stocks[0].qty = 2147483647; await p.onRestock(); assert.match(p.data.restockError, /不能超过/); p._stocks[0].qty = 1;
  const pending = p.onRestock(); await p.onRestock(); assert.equal(r.requests.length, 3); assert.deepEqual(plain(r.requests[2].data), { into_stock_qty: 3 });
  reply(r.requests[2], buy({ bought: true })); await flush(); reply(r.requests[3], [item({ qty: 4 })]); reply(r.requests[4], [buy({ bought: true })]); await pending;
  assert.equal(p.data.stocks[0].qty, 4); assert.equal(p.data.restockOpen, false); assert.ok(r.patches.slice(start).every((patch) => patch.loading !== true));
});
test('入库网络结果不明先核对，不能盲目再次累加；明确失败仍可重试', async () => {
  const r = runtime(), p = r.page(listPath); await p.onLoad({}); p.onToggleBought(tap({ id: 'buy' }));
  r.wx.handler = (o) => o.method === 'POST' ? o.fail({}) : reply(o, o.url.endsWith('/items') ? [item()] : [buy()]); await p.onRestock();
  assert.equal(p.data.buys[0].uncertain, true); const before = r.requests.length; p.onToggleBought(tap({ id: 'buy' })); await p.onRestock(); assert.equal(r.requests.length, before);
  r.wx.handler = (o) => reply(o, o.url.endsWith('/items') ? [item({ qty: 2 })] : [buy({ bought: true })]); await p.onRetry(); assert.equal(p._uncertain.buy, undefined);
  p._buys = [buy()]; p.onToggleBought(tap({ id: 'buy' })); r.wx.handler = (o) => reply(o, null, 400); await p.onRestock();
  assert.equal(p.data.restockOpen, true); assert.ok(p.data.restockError); assert.equal(p.data.updatingId, '');
});
test('新增库存校验阈值零、清空阈值和空名称；保存防重复提交', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({}); await p.onSave(); assert.equal(r.requests.length, 0);
  p.onInput(field('name', '  米  ')); p.onInput(field('qty', '-1')); await p.onSave(); assert.match(p.data.formError, /现有数量/);
  p.onInput(field('qty', '3')); p.onInput(field('unit', '袋')); p.onInput(field('lowAt', '0')); r.wx.handler = null;
  const pending = p.onSave(); await p.onSave(); assert.equal(r.requests.length, 1); assert.deepEqual(plain(r.requests[0].data), { name: '米', emoji: '📦', note: null, qty: 3, unit: '袋', low_at: 0 });
  reply(r.requests[0], item(), 201); await pending; assert.deepEqual(r.navigations, ['back']);
  assert.equal(r.load('./package-stock/utils/stock').payload({ ...p.data, lowAt: '' }, 'stock').low_at, null);
});
test('采买编辑保留自由文本数量，不能把已删除的记录误建为新记录', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({ kind: 'buy', id: 'buy' }); p.onInput(field('wantQty', ' 一大袋 '));
  r.wx.handler = (o) => reply(o, buy()); await p.onSave(); const write = r.requests.at(-1); assert.equal(write.method, 'PUT'); assert.equal(write.data.want_qty, '一大袋'); assert.equal(write.data.qty, undefined);
  const r2 = runtime(); r2.wx.handler = (o) => reply(o, []); const missing = r2.page(editPath); await missing.onLoad({ id: 'gone' }); await missing.onSave();
  assert.ok(missing.data.error); assert.equal(r2.requests.length, 1);
});
test('删除需要确认，取消不写入；确认后404视为已删除；等待确认时禁用保存', async () => {
  const r = runtime(), p = r.page(editPath); await p.onLoad({ id: 'stock' }); let pending = p.onDelete(); await p.onSave(); r.wx.modal.success({ confirm: false }); await pending; assert.equal(r.requests.length, 1);
  r.wx.handler = (o) => reply(o, null, 404); pending = p.onDelete(); r.wx.modal.success({ confirm: true }); await pending; assert.deepEqual(r.navigations, ['back']);
});
test('首页采买横幅合并菜谱与囤货，刷新失败保留；停用或换家庭时清除', async () => {
  const r = runtime(); r.app.applyBootstrap = (d) => Object.assign(r.app.globalData, { family: d.current_family });
  r.app.loadBootstrap = async () => { const d = await r.load('./utils/request').request({ url: '/me/bootstrap' }); r.app.applyBootstrap(d); return d; };
  const bootstrap = { current_family: { id: 'family' }, installed_plugins: [{ id: 'p', plugin_id: 'stock' }] };
  r.wx.handler = (o) => reply(o, o.url.endsWith('/me/bootstrap') ? bootstrap : [buy(), buy({ id: 'food', note: '来自菜谱「汤」' })]);
  const p = r.page('./pages/home/home'); await p.onLoad(); await flush(); assert.equal(p.data.shoppingCount, 2); assert.equal(p.data.shoppingLabel, '食材采买 1 项 · 囤货采买 1 项');
  p.onShoppingTap(); assert.match(r.navigations[0], /familyId=family&tab=buy$/);
  r.wx.handler = (o) => o.url.endsWith('/me/bootstrap') ? reply(o, bootstrap) : o.fail({}); await p.load({ first: false }); await flush(); assert.equal(p.data.shoppingCount, 2);
  p.shopping.reset({ ...bootstrap, installed_plugins: [] }); assert.equal(p.data.shoppingCount, 0); p.shopping.reset({ ...bootstrap, current_family: { id: 'other' } }); assert.equal(p.data.shoppingCount, 0);
});
test('首页迟到采买结果在切换家庭或新一轮刷新后丢弃', async () => {
  const r = runtime(), p = { data: { shoppingCount: 0 }, setData(patch) { Object.assign(this.data, patch); } };
  const preview = r.load('./utils/shopping-preview').shoppingPreview(p); r.wx.handler = null;
  const data = { current_family: { id: 'family' }, installed_plugins: [{ plugin_id: 'stock' }] };
  let id = preview.begin(), pending = preview.load(data, id); id = preview.begin(); reply(r.requests.at(-1), [buy()]); await pending; assert.equal(p.data.shoppingCount, 0);
  pending = preview.load(data, id); r.app.globalData.family = { id: 'other' }; reply(r.requests.at(-1), [buy()]); await pending; assert.equal(p.data.shoppingCount, 0);
});
