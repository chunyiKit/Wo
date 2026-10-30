// 每个插件页面固定家庭与会话；离开、换号或切换家庭后停止读写。
const { request } = require('./request');
const { snapshot, isCurrent, staleSessionError } = require('./session');

function pluginContext(query, pluginId) {
  const family = getApp().globalData.family;
  const familyId = (query && query.familyId) || (family && family.id) || '';
  const scope = snapshot();
  let alive = true;
  const active = () => {
    const current = getApp().globalData.family;
    return alive && isCurrent(scope) && !!familyId && !!current && current.id === familyId;
  };
  return {
    familyId, active,
    close() { alive = false; },
    request(path, method = 'GET', data) {
      if (!active()) return Promise.reject(staleSessionError());
      return request({ sessionScope: scope,
        url: `/families/${encodeURIComponent(familyId)}/plugins/${pluginId}${path}`, method, data });
    },
    open(path, id) {
      if (!active()) return;
      const url = `/${path}?familyId=${encodeURIComponent(familyId)}` + (id ? '&id=' + encodeURIComponent(id) : '');
      wx.navigateTo({ url, fail() { wx.showToast({ title: '打开失败，请重试', icon: 'none' }); } });
    },
  };
}

function confirm(options) {
  return new Promise((resolve) => wx.showModal(Object.assign({}, options, {
    success: (r) => resolve(!!r.confirm), fail: () => resolve(false),
  })));
}

function returnTo(path, familyId) {
  const url = `/${path}?familyId=${encodeURIComponent(familyId)}`;
  wx.navigateBack({ fail() { wx.redirectTo({ url }); } });
}

module.exports = { pluginContext, confirm, returnTo };
