const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime: baseRuntime, reply, plain, flush, input, tap } = require('./migration/runtime');
const mapPath = './package-travel/pages/list/list', addPath = './package-travel/pages/add/add', cityPath = './package-travel/pages/city/city', viewerPath = './package-travel/pages/viewer/viewer';
const trip = (extra = {}) => ({ id: 'trip', city_name: '杭州', city_lng: 120.1536, city_lat: 30.2875, place: '西湖', caption: '迁移验收',
  ai_status: 'ready', image_url: '/api/v1/families/family/plugins/travel/trips/trip/image?v=1', created_at: '2026-10-30T03:00:00Z', memory_id: null, memory: null, ...extra });
function runtime() {
  const r = baseRuntime(); r.wx.handler = (o) => reply(o, [trip()]); r.wx.downloads = []; r.wx.uploads = [];
  r.wx.downloadFile = (o) => { r.wx.downloads.push(o); if (r.wx.downloadHandler) queueMicrotask(() => r.wx.downloadHandler(o)); else queueMicrotask(() => o.success({ statusCode: 200, tempFilePath: '/tmp/photo.jpg' })); return {}; };
  r.wx.uploadFile = (o) => { r.wx.uploads.push(o); if (r.wx.uploadHandler) queueMicrotask(() => r.wx.uploadHandler(o)); return {}; };
  r.wx.chooseMedia = (o) => { r.wx.chooser = o; }; r.wx.previewImage = (o) => { r.wx.preview = o; };
  r.wx.saveImageToPhotosAlbum = (o) => { r.wx.album = o; }; r.wx.openSetting = (o) => { r.wx.settings = o; };
  r.wx.createSelectorQuery = () => ({ select() { return this; }, fields() { return this; }, exec(fn) { fn([{ width: 346, height: 737, left: 0, top: 0 }]); } });
  return r;
}
const field = (name, value) => ({ ...tap({ field: name }), ...input(value) });
test('旅行四页分包已注册，城市和照片路由保留家庭与中文城市', async () => {
  const r = runtime(); assert.equal(r.load('./utils/plugin-registry').pageUrlFor('travel', 'family'), '/package-travel/pages/list/list?familyId=family');
  assert.equal(require('../app.json').subpackages.find((p) => p.name === 'travel').pages.length, 4);
  const p = r.page(mapPath); await p.onLoad({}); p.onCreate(); p.onCity(tap({ city: '杭州' })); assert.match(r.navigations[1], /familyId=family&city=%E6%9D%AD%E5%B7%9E$/);
  const city = r.page(cityPath); await city.onLoad({ city: '杭州' }); city.onViewer(tap({ id: 'trip' })); assert.match(r.navigations.at(-1), /city=%E6%9D%AD%E5%B7%9E&id=trip$/);
});
test('地图缩放保持焦点地理位置、限制缩放范围，复位与拖动生效', async () => {
  const r = runtime(), geometry = r.load('./package-travel/utils/map'), p = r.page(mapPath); await p.onLoad({}); p.onReady();
  assert.equal(p.width, 346); assert.equal(p.height, 737); assert.equal(p.data.mapWidth, 1000);
  const before = { ...p.state }; p.onTouchStart({ touches: [{ x: 100, y: 200 }] }); p.onTouchMove({ touches: [{ x: 130, y: 240 }] }); p.onTouchEnd({ touches: [] });
  assert.ok(Math.abs(p.state.x - before.x - 30) < 1e-8); assert.ok(Math.abs(p.state.y - before.y - 40) < 1e-8);
  p.onReset(); const anchor = { x: (100 - p.state.x) / p.state.scale, y: (200 - p.state.y) / p.state.scale };
  p.onTouchStart({ touches: [{ x: 80, y: 200 }, { x: 120, y: 200 }] }); p.onTouchMove({ touches: [{ x: 60, y: 200 }, { x: 140, y: 200 }] });
  const projected = geometry.screen(p.state, anchor); assert.ok(Math.abs(projected.x - 100) < 1e-8); assert.ok(Math.abs(projected.y - 200) < 1e-8);
  p.onTouchEnd({ touches: [] }); for (let i = 0; i < 30; i++) p.onZoom(tap({ direction: 'in' })); assert.equal(p.state.scale, p.state.base * 5);
  for (let i = 0; i < 60; i++) p.onZoom(tap({ direction: 'out' })); assert.equal(p.state.scale, p.state.base * .85);
  const labelRows = geometry.labels(geometry.fit(346, 737), 346, 737, geometry.cityPoints);
  labelRows.forEach((a, i) => labelRows.slice(i + 1).forEach((b) => {
    const x = geometry.screen(geometry.fit(346, 737), a), y = geometry.screen(geometry.fit(346, 737), b);
    assert.ok(x.x + 8 + a.name.length * 11 <= y.x + 4 || y.x + 8 + b.name.length * 11 <= x.x + 4 || x.y + 14 <= y.y - 2 || y.y + 14 <= x.y - 2);
  })); p.onUnload();
});
test('地图按城市聚合，放大展示照片；隐藏后可点亮单个城市，缩略图避让', async () => {
  const r = runtime(); r.wx.handler = (o) => reply(o, [trip(), trip({ id: 'second' })]); const p = r.page(mapPath); await p.onLoad({}); await flush(); p.onReady();
  assert.equal(p.data.cityCount, 1); assert.equal(p.data.tripCount, 2); p.draw(); assert.equal(p.data.thumbs.length, 0);
  p.onZoom(tap({ direction: 'in' })); p.onZoom(tap({ direction: 'in' })); p.draw(); assert.equal(p.data.thumbs[0].count, 2);
  p.onPhotoToggle(); p.draw(); assert.equal(p.data.thumbs.length, 0);
  const geometry = r.load('./package-travel/utils/map'), point = geometry.screen(p.state, geometry.project(120.1536, 30.2875));
  p.onTouchStart({ touches: [point] }); p.onTouchEnd({ touches: [] }); p.draw(); assert.equal(p.data.thumbs[0].name, '杭州');
  const thumbnails = geometry.thumbnails([{ ...p.visited[0], name: '甲' }, { ...p.visited[0], name: '乙' }], p.state, 346, 737, false, []);
  assert.ok(Math.abs(thumbnails[0].left - thumbnails[1].left) >= 92 || Math.abs(thumbnails[0].top - thumbnails[1].top) >= 88); p.onUnload();
});
test('地图、城市图集静默刷新不闪屏，版本变化后替换照片，生成轮询离开即停', async () => {
  for (const path of [mapPath, cityPath]) {
    const r = runtime(); r.wx.handler = (o) => reply(o, [trip({ ai_status: 'generating' })]); const p = r.page(path); await p.onLoad({ city: '杭州' }); await flush();
    assert.equal(r.timers.size, 1); const before = r.patches.length; r.wx.handler = (o) => o.fail({}); await p.load(); assert.ok(p.data.refreshError);
    assert.ok(r.patches.slice(before).every((patch) => patch.loading !== true)); p.onHide(); assert.equal(r.timers.size, 0);
    r.wx.handler = (o) => reply(o, [trip({ image_url: trip().image_url.replace('v=1', 'v=2') })]); await p.onShow(); await flush();
    assert.ok(r.wx.downloads.some((o) => o.url.endsWith('v=2'))); assert.equal(r.timers.size, 0); p.onUnload();
  }
});
test('城市图集仅显示目标城市；失败重试和乱序刷新受代次保护', async () => {
  const r = runtime(), p = r.page(cityPath); r.wx.handler = (o) => o.fail({}); await p.onLoad({ city: '杭州' }); assert.ok(p.data.error);
  r.wx.handler = null; const old = p.onRetry(), newer = p.onRetry(); reply(r.requests.at(-1), [trip(), trip({ city_name: '上海', id: 'other' })]); await newer;
  reply(r.requests.at(-2), []); await old; assert.equal(p.data.items.length, 1); assert.equal(p.data.items[0].city_name, '杭州');
});
for (const boundary of ['logout', 'family', 'unload']) test('旅行迟到的列表、照片响应遵守会话边界：' + boundary, async () => {
  const r = runtime(); r.wx.handler = null; const p = r.page(mapPath), pending = p.onLoad({});
  if (boundary === 'logout') r.session.setToken('next'); if (boundary === 'family') r.app.globalData.family = { id: 'other' }; if (boundary === 'unload') p.onUnload();
  const before = r.patches.length; reply(r.requests[0], [trip()]); await pending; p.onCreate(); assert.equal(r.patches.length, before); assert.equal(r.navigations.length, 0); assert.equal(r.wx.downloads.length, 0);
});
test('城市区县搜索、必填、上传表单和选填回忆完整提交，重复保存只上传一次', async () => {
  const r = runtime(), p = r.page(addPath); p.onLoad({}); await p.onSave(); assert.match(p.data.formError, /城市/);
  p.onOpenCities(); p.onCityQuery(input('西湖')); assert.ok(p.data.cityRows.some((row) => row.region)); p.onPickCity(tap({ key: p.data.cityRows[0].key })); await p.onSave(); assert.match(p.data.formError, /照片/);
  p.setData({ photo: '/tmp/photo.jpg', memory: { id: 'memory', title: '回忆' } }); p.onInput(field('place', '  西湖边 ')); p.onInput(field('caption', ' 一起走过 '));
  const pending = p.onSave(); await p.onSave(); assert.equal(r.wx.uploads.length, 1);
  const upload = r.wx.uploads[0]; assert.equal(upload.header.Authorization, 'Bearer test-session'); assert.equal(upload.formData.city_name, p.data.city.name);
  assert.equal(upload.formData.place, '西湖边'); assert.equal(upload.formData.caption, '一起走过'); assert.equal(upload.formData.memory_id, 'memory'); assert.ok(Number.isFinite(Number(upload.formData.city_lng)));
  upload.success({ statusCode: 201, data: JSON.stringify({ success: true, data: trip() }) }); await pending; assert.deepEqual(r.navigations, ['back']);
});
test('旅行上传网络结果不明禁止盲目重传，明确失败可保留草稿重试', async () => {
  const r = runtime(), p = r.page(addPath); p.onLoad({}); p.setData({ city: { name: '杭州', lng: 120, lat: 30 }, photo: '/tmp/photo.jpg' });
  r.wx.uploadHandler = (o) => o.fail({}); await p.onSave(); assert.equal(p.data.uncertain, true); await p.onSave(); assert.equal(r.wx.uploads.length, 1); p.onReturn(); assert.deepEqual(r.navigations, ['back']);
  const r2 = runtime(), p2 = r2.page(addPath); p2.onLoad({}); p2.setData({ city: { name: '杭州', lng: 120, lat: 30 }, photo: '/tmp/photo.jpg' });
  r2.wx.uploadHandler = (o) => o.success({ statusCode: 413, data: JSON.stringify({ success: false, error: { message: '照片超限' } }) }); await p2.onSave(); assert.equal(p2.data.uncertain, false); assert.equal(p2.data.photo, '/tmp/photo.jpg'); assert.equal(p2.data.saving, false);
});
test('选择照片区分取消、超限和迟到选择，不改原有照片', async () => {
  const r = runtime(), p = r.page(addPath); p.onLoad({}); p.setData({ photo: '/tmp/old.jpg' }); let pending = p.onPhoto(); r.wx.chooser.fail({ errMsg: 'chooseMedia:fail cancel' }); await pending; assert.equal(p.data.photo, '/tmp/old.jpg');
  pending = p.onPhoto(); assert.deepEqual(plain(r.wx.chooser.sourceType), ['album']); r.wx.chooser.success({ tempFiles: [{ size: 21 * 1024 * 1024, tempFilePath: '/tmp/big.jpg' }] }); await pending; assert.match(p.data.formError, /20 MB/);
  pending = p.onPhoto(); p.onUnload(); const before = r.patches.length; r.wx.chooser.success({ tempFiles: [{ size: 1, tempFilePath: '/tmp/new.jpg' }] }); await pending; assert.equal(r.patches.length, before);
});
test('关联选择器读取全部分页，地点命中优先于标题，搜索可找到旧页回忆', async () => {
  const r = runtime(), p = r.page(addPath); p.onLoad({});
  r.wx.handler = (o) => o.success({ statusCode: 200, data: { success: true, data: o.url.includes('cursor=older') ? [{ id: 'location', title: '老回忆', location: '西湖', event_date: '2025-01-01', media: [] }]
    : [{ id: 'title', title: '西湖照片', location: '杭州', event_date: '2026-01-01', media: [] }], meta: { cursor: o.url.includes('cursor=older') ? null : 'older' } } });
  p.setData({ place: '西湖' }); await p.onOpenMemory(); assert.deepEqual(plain(p.data.memoryRows.map((row) => row.id)), ['location', 'title']);
  assert.ok(r.requests.every((o) => o.url.includes('/plugins/memory/memories?limit=50') && o.header.Authorization === 'Bearer test-session'));
  p.onPickMemory(tap({ id: 'location' })); assert.equal(p.data.memory.id, 'location'); assert.equal(p.data.memoryOpen, false); p.onClearMemory(); assert.equal(p.data.memory, null);
});
test('回忆选择器关闭后丢弃迟到结果，重复游标可重试而非无限读取', async () => {
  const r = runtime(), p = r.page(addPath); p.onLoad({}); r.wx.handler = null; const pending = p.onOpenMemory(); p.onCloseMemory(); const before = r.patches.length; reply(r.requests[0], []); await pending; assert.equal(r.patches.length, before);
  r.wx.handler = (o) => o.success({ statusCode: 200, data: { success: true, data: [], meta: { cursor: 'same' } } }); await p.onOpenMemory(); assert.match(p.data.memoryError, /分页异常/); assert.equal(r.requests.length, 3);
});
test('回忆选择器复用批量签名直链，图片交给组件懒加载，不提前下载全部照片', async () => {
  const r = runtime(), p = r.page(addPath); p.onLoad({});
  r.wx.handler = (o) => reply(o, o.url.endsWith('/media/urls') ? { urls: { photo: 'https://signed.example/photo.jpg' }, expires_at: '2099-01-01T00:00:00Z' }
    : [{ id: 'memory', title: '测试回忆', event_date: '2026-10-30', media: [{ id: 'photo', kind: 'photo' }] }]);
  await p.onOpenMemory(); await flush(); assert.equal(p.data.memoryRows[0].cover, 'https://signed.example/photo.jpg'); assert.equal(r.wx.downloads.length, 0);
  const signing = r.requests.find((o) => /\/media\/urls$/.test(o.url)); assert.equal(signing.header.Authorization, 'Bearer test-session'); assert.deepEqual(plain(signing.data), { media_ids: ['photo'] });
});
test('照片查看、前后切换、版本刷新、回忆关联与查看复用家庭路由', async () => {
  const r = runtime(); const linked = { id: 'memory', title: '一段回忆', event_date: '2026-10-30', cover_url: null };
  r.wx.handler = (o) => reply(o, [trip(), trip({ id: 'two', image_url: trip().image_url.replace('/trip/', '/two/') })]);
  const p = r.page(viewerPath); await p.onLoad({ city: '杭州', id: 'trip' }); await flush(); p.onPreview(); assert.equal(r.wx.preview.urls.length, 2); p.onStep(tap({ delta: 1 })); assert.equal(p.data.trip.id, 'two'); p.onStep(tap({ delta: 1 })); assert.equal(p.data.current, 1);
  r.wx.handler = (o) => reply(o, o.method === 'PUT' ? trip({ id: 'two', memory_id: 'memory', memory: linked }) : [trip({ id: 'two', memory_id: 'memory', memory: linked })]);
  await p.setMemory('memory'); assert.deepEqual(plain(r.requests.find((o) => o.method === 'PUT').data), { memory_id: 'memory' }); p.onViewMemory(); assert.match(r.navigations.at(-1), /package-memory\/pages\/detail\/detail\?familyId=family&id=memory$/);
  r.wx.handler = (o) => reply(o, o.method === 'PUT' ? trip({ id: 'two' }) : [trip({ id: 'two' })]); await p.onUnlinkMemory(); assert.equal(r.requests.filter((o) => o.method === 'PUT').at(-1).data.memory_id, null);
});
test('照片保存使用鉴权临时文件，拒绝权限提示设置；换号后不保存旧照片', async () => {
  const r = runtime(), p = r.page(viewerPath); await p.onLoad({ city: '杭州', id: 'trip' }); await flush(); const pending = p.onSaveImage(); await flush(); assert.equal(r.wx.album.filePath, '/tmp/photo.jpg'); await p.onSaveImage(); r.wx.album.fail({ errMsg: 'saveImageToPhotosAlbum:fail auth deny' }); await pending;
  assert.equal(p.data.albumDenied, true); assert.equal(p.data.saving, false); p.onAlbumSettings(); assert.ok(r.wx.settings);
  const r2 = runtime(); r2.wx.downloadHandler = () => {}; const p2 = r2.page(viewerPath); await p2.onLoad({ city: '杭州', id: 'trip' }); const saving = p2.onSaveImage(); r2.session.setToken('next');
  r2.wx.downloads[0].success({ statusCode: 200, tempFilePath: '/tmp/late.jpg' }); await saving; assert.equal(r2.wx.album, undefined);
});
test('照片删除确认期间防止切换对象和保存，取消无写入，404可安全返回', async () => {
  const r = runtime(), p = r.page(viewerPath); await p.onLoad({ city: '杭州', id: 'trip' }); let pending = p.onDelete(); p.onStep(tap({ delta: 1 })); await p.onSaveImage(); assert.equal(r.wx.album, undefined); r.wx.modal.success({ confirm: false }); await pending; assert.equal(r.requests.length, 1);
  r.wx.handler = (o) => reply(o, null, 404); pending = p.onDelete(); r.wx.modal.success({ confirm: true }); await pending; assert.deepEqual(r.navigations, ['back']);
});
