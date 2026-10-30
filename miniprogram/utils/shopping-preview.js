const { request } = require('./request');
const { snapshot, isCurrent } = require('./session');

// 首页采买提示独立管理会话与请求顺序，列表和照片加载不会阻塞它。
function shoppingPreview(page) {
  const app = getApp(), scope = snapshot();
  let alive = true, epoch = 0, familyId = '';
  const active = () => alive && isCurrent(scope);
  function reset(data) {
    const family = data.current_family;
    const nextId = family ? family.id : '';
    if (nextId !== familyId || !(data.installed_plugins || []).some((p) => p.plugin_id === 'stock' && p.enabled !== false)) {
      familyId = nextId;
      page.setData({ shoppingCount: 0, shoppingLabel: '' });
    }
  }
  return {
    begin() { return ++epoch; },
    close() { alive = false; epoch += 1; },
    reset(data) { if (active()) reset(data); },
    async load(data, id) {
      if (!active() || id !== epoch) return;
      reset(data);
      if (!data.current_family || !(data.installed_plugins || []).some((p) => p.plugin_id === 'stock' && p.enabled !== false)) return;
      const requestedFamily = data.current_family.id;
      try {
        const rows = await request({ sessionScope: scope,
          url: '/families/' + encodeURIComponent(requestedFamily) + '/plugins/stock/buys?bought=false' });
        if (!active() || id !== epoch || !app.globalData.family || app.globalData.family.id !== requestedFamily) return;
        const open = rows.filter((r) => !r.bought);
        const food = open.filter((r) => (r.note || '').startsWith('来自菜谱')).length;
        const labels = [];
        if (food) labels.push('食材采买 ' + food + ' 项');
        if (open.length - food) labels.push('囤货采买 ' + (open.length - food) + ' 项');
        familyId = requestedFamily;
        page.setData({ shoppingCount: open.length, shoppingLabel: labels.join(' · ') });
      } catch (e) { /* 同家庭静默刷新失败时保留已有采买提示。 */ }
    },
    open() {
      const family = app.globalData.family;
      if (!active() || !family || family.id !== familyId || !page.data.shoppingCount) return;
      wx.navigateTo({ url: '/package-stock/pages/list/list?familyId=' + encodeURIComponent(family.id) + '&tab=buy',
        fail() { wx.showToast({ title: '打开失败，请重试', icon: 'none' }); } });
    },
  };
}
module.exports = { shoppingPreview };
