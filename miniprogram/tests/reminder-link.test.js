const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime, reply, flush } = require('./migration/runtime');
const fid = '019000a0-1100-7000-8000-000000000111';

test('消息链接只接受指定插件和家庭，已登录本人可打开所属家庭', async () => {
  const r = runtime(), link = r.load('./utils/reminder-link');
  r.app.globalData.family = { id: fid }; r.app.globalData.families = [{ id: fid }];
  for (const q of [{ plugin: 'unknown', familyId: fid }, { plugin: 'anniversary', familyId: '../other' }]) {
    link.remember(q); await link.openPending(() => true);
  }
  assert.equal(r.navigations.length, 0);
  link.remember({ plugin: 'anniversary', familyId: fid });
  await link.openPending(() => true); await link.openPending(() => true);
  assert.deepEqual(r.navigations, ['/package-anniversary/pages/list/list?familyId=' + fid]);
});

test('家务微信通知经过家庭校验打开家务分包，其他插件不能借用跳转', async () => {
  const r = runtime(), link = r.load('./utils/reminder-link'); r.app.globalData.family = { id: fid }; r.app.globalData.families = [{ id: fid }];
  link.remember({ plugin: 'chore', familyId: fid }); await link.openPending();
  assert.deepEqual(r.navigations, ['/package-chore/pages/list/list?familyId=' + fid]);
  link.remember({ plugin: 'movie', familyId: fid }); await link.openPending(); assert.equal(r.navigations.length, 1);
});

test('点击提醒时家庭已切换，校验成员身份后切回对应家庭再打开', async () => {
  const r = runtime(), link = r.load('./utils/reminder-link');
  r.app.globalData.families = [{ id: fid }];
  r.app.loadBootstrap = async () => { r.app.globalData.family = { id: fid }; };
  r.wx.handler = (o) => reply(o, { id: fid });
  link.remember({ plugin: 'anniversary', familyId: fid });
  await link.openPending(() => true);
  assert.equal(r.requests.length, 1); assert.match(r.requests[0].url, /\/switch$/);
  assert.equal(r.navigations.length, 1);
});

test('提醒所属家庭不可访问时只提示，不切换或暴露旧内容', async () => {
  const r = runtime(), link = r.load('./utils/reminder-link');
  link.remember({ plugin: 'anniversary', familyId: fid }); await link.openPending(() => true);
  assert.equal(r.requests.length, 0); assert.equal(r.navigations.length, 0);
  assert.match(r.toasts[0].title, /家庭已不可用/);
});

test('消息链接切家庭期间换号，不向新账号打开旧页面', async () => {
  const r = runtime(), link = r.load('./utils/reminder-link');
  r.app.globalData.families = [{ id: fid }];
  link.remember({ plugin: 'anniversary', familyId: fid });
  const pending = link.openPending(() => true);
  r.session.setToken('B'); reply(r.requests[0], { id: fid }); await pending;
  assert.equal(r.navigations.length, 0); assert.equal(link.isOpening(), false);
});

test('切家庭期间用户离开首页，停止后续跳转', async () => {
  const r = runtime(), link = r.load('./utils/reminder-link');
  r.app.globalData.families = [{ id: fid }];
  link.remember({ plugin: 'anniversary', familyId: fid });
  const pending = link.openPending(); link.cancelOpening();
  reply(r.requests[0], { id: fid }); await pending;
  assert.equal(r.navigations.length, 0);
});

for (const plugin of ['anniversary', 'chore', 'calendar', 'expiry', 'pet', 'plant']) test('服务通知经实际启动页登录引导与首页加载后打开插件：' + plugin, async () => {
  const r = runtime();
  r.app.getToken = () => 'test-session';
  r.app.refresh = async () => {};
  r.app.applyBootstrap = (data) => Object.assign(r.app.globalData, {
    family: data.current_family, families: data.families, plugins: data.installed_plugins,
  });
  r.app.loadBootstrap = async () => {
    const data = await r.load('./utils/request').request({ url: '/me/bootstrap' });
    r.app.applyBootstrap(data); return data;
  };
  r.wx.switchTab = (o) => r.navigations.push(o.url);
  const index = r.page('./pages/index/index');
  const petId = '019000a0-1100-7000-8000-000000000222';
  await index.onLoad({ plugin, familyId: fid, ...(plugin === 'pet' ? { petId } : {}) });
  assert.equal(r.navigations[0], '/pages/home/home');
  r.wx.handler = (o) => reply(o, { current_family: { id: fid }, families: [{ id: fid }], installed_plugins: [] });
  const home = r.page('./pages/home/home'); await home.onLoad(); await flush();
  assert.equal(r.navigations[1], plugin === 'pet'
    ? '/package-pet/pages/detail/detail?familyId=' + fid + '&petId=' + petId
    : '/package-' + plugin + '/pages/list/list?familyId=' + fid);
});
test('宠物照护通知校验家庭后直达对应宠物，拒绝非法宠物参数',async()=>{const r=runtime(),link=r.load('./utils/reminder-link');r.app.globalData.family={id:fid};r.app.globalData.families=[{id:fid}];const petId='019000a0-1100-7000-8000-000000000222';link.remember({plugin:'pet',familyId:fid,petId:'../other'});await link.openPending();assert.equal(r.navigations.length,0);link.remember({plugin:'pet',familyId:fid,petId});await link.openPending();assert.deepEqual(r.navigations,['/package-pet/pages/detail/detail?familyId='+fid+'&petId='+petId]);});
