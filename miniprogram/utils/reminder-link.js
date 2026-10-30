// 服务通知先经过登录引导，再校验所属家庭并打开对应插件。
const { request } = require('./request');
const { snapshot, isCurrent, assertCurrent } = require('./session');
const { pageUrlFor } = require('./plugin-registry');
let pending = null;
let opening = false;
let navigationVersion = 0;

function remember(query) {
  if (query && ['anniversary', 'chore', 'calendar', 'expiry', 'pet', 'plant'].includes(query.plugin) && /^[0-9a-f-]{36}$/i.test(query.familyId || '')) {
    if (query.plugin === 'pet' && query.petId && !/^[0-9a-f-]{36}$/i.test(query.petId)) return;
    pending = { familyId: query.familyId, plugin: query.plugin, petId: query.plugin === 'pet' ? query.petId : null };
  }
}
function isOpening() { return opening; }
function cancelOpening() { pending = null; navigationVersion += 1; }
async function openPending(active = () => true) {
  if (!pending || opening || !active()) return;
  const target = pending, scope = snapshot(), app = getApp();
  const version = navigationVersion;
  const valid = () => active() && isCurrent(scope) && version === navigationVersion;
  const family = (app.globalData.families || []).find((f) => f.id === target.familyId);
  if (!family) {
    pending = null;
    wx.showToast({ title: '这个提醒所属的家庭已不可用', icon: 'none' }); return;
  }
  opening = true;
  try {
    if (!app.globalData.family || app.globalData.family.id !== family.id) {
      await request({ sessionScope: scope, url: '/families/' + encodeURIComponent(family.id) + '/switch', method: 'POST' });
      assertCurrent(scope);
      if (!valid()) return;
      await app.loadBootstrap();
      assertCurrent(scope);
    }
    if (!valid() || !app.globalData.family || app.globalData.family.id !== family.id) return;
    await new Promise((resolve, reject) => wx.navigateTo({
      url: target.plugin === 'pet' && target.petId
        ? '/package-pet/pages/detail/detail?familyId=' + encodeURIComponent(family.id) + '&petId=' + encodeURIComponent(target.petId)
        : pageUrlFor(target.plugin, family.id), success: resolve, fail: reject,
    }));
    if (pending === target) pending = null;
  } catch (e) {
    if (valid()) wx.showToast({ title: '打开提醒失败，可下拉刷新重试', icon: 'none' });
    else if (pending === target) pending = null;
  } finally { opening = false; }
}
module.exports = { remember, openPending, isOpening, cancelOpening };
