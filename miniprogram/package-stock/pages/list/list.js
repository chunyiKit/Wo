const { pluginContext } = require('../../../utils/plugin-context');
const { MAX_COUNT, count, stockView, buyView, openEditor } = require('../../utils/stock');
Page({
  data: { loading: true, error: '', refreshError: '', actionError: '', tab: 'stock', lowOnly: false, buyFilter: 'open',
    stocks: [], buys: [], stockCount: 0, lowCount: 0, openCount: 0, buyCount: 0, updatingId: '',
    restockOpen: false, restockItem: null, intoQty: '1', restockError: '', maxCount: MAX_COUNT },
  onLoad(query) {
    this.ctx = pluginContext(query, 'stock'); this._loaded = false; this._loadId = 0; this._stocks = []; this._buys = []; this._uncertain = {};
    this.setData({ tab: query && query.tab === 'buy' ? 'buy' : 'stock' });
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    return this.load();
  },
  onShow() { if (this._loaded) return this.load(); },
  onUnload() { this.ctx.close(); },
  async onPullDownRefresh() { try { await this.load(); } finally { wx.stopPullDownRefresh(); } },
  async load(internal = false) {
    if (!this.ctx.active() || (this.data.updatingId && !internal)) return;
    const id = ++this._loadId; if (!this._loaded) this.setData({ loading: true, error: '' });
    try {
      const results = await Promise.all([this.ctx.request('/items'), this.ctx.request('/buys')]);
      if (!this.ctx.active() || id !== this._loadId) return;
      this._stocks = results[0]; this._buys = results[1]; this._loaded = true;
      this._buys.forEach((b) => { if (b.bought) delete this._uncertain[b.id]; });
      this.setData({ loading: false, error: '', refreshError: '' }); this.render();
    } catch (e) {
      if (this.ctx.active() && id === this._loadId) this.setData(this._loaded ? { refreshError: '刷新失败，仍显示上次清单，点击重试' }
        : { loading: false, error: e.message || '加载失败，请重试' });
    }
  },
  render() {
    this.setData({ stockCount: this._stocks.length, lowCount: this._stocks.filter((r) => r.is_low).length,
      openCount: this._buys.filter((r) => !r.bought).length, buyCount: this._buys.length,
      stocks: this._stocks.filter((r) => !this.data.lowOnly || r.is_low).map(stockView),
      buys: this._buys.filter((r) => this.data.buyFilter === 'all' || r.bought === (this.data.buyFilter === 'bought'))
        .map((r) => ({ ...buyView(r), uncertain: !!this._uncertain[r.id] })) });
  },
  onRetry() { return this.load(); },
  onTab(e) { if (!this.data.updatingId) this.setData({ tab: e.currentTarget.dataset.tab === 'buy' ? 'buy' : 'stock' }); },
  onLowFilter(e) { this.setData({ lowOnly: e.currentTarget.dataset.low === 'yes' }); this.render(); },
  onBuyFilter(e) { const value = e.currentTarget.dataset.filter; if (['all', 'open', 'bought'].includes(value)) { this.setData({ buyFilter: value }); this.render(); } },
  onCreate() { if (!this.data.updatingId) openEditor(this.ctx, this.data.tab === 'buy' ? 'buy' : 'stock'); },
  onEdit(e) { if (!this.data.updatingId) openEditor(this.ctx, e.currentTarget.dataset.kind, e.currentTarget.dataset.id); },
  upsert(kind, row) {
    const key = kind === 'stock' ? '_stocks' : '_buys';
    const index = this[key].findIndex((r) => r.id === row.id);
    if (index < 0) this[key].unshift(row); else this[key][index] = row;
    this.render();
  },
  async mutate(id, path, method, body, kind, message, restocking = false) {
    if (!this.ctx.active() || this.data.updatingId) return;
    this._loadId += 1; this.setData({ updatingId: id, actionError: '', restockError: '' });
    try {
      const row = await this.ctx.request(path, method, body);
      if (!this.ctx.active()) return;
      this.upsert(kind, row); this.setData({ restockOpen: false });
      wx.showToast({ title: message, icon: 'none' }); await this.load(true);
    } catch (e) {
      if (!this.ctx.active()) return;
      if (restocking && (!e.statusCode || e.statusCode >= 500)) {
        this._uncertain[id] = true; this.render(); this.setData({ restockOpen: false, actionError: '入库结果暂未确认，请刷新并核对库存，避免重复入库' });
        await this.load(true);
      } else this.setData({ actionError: e.message || '操作失败，请重试', restockError: this.data.restockOpen ? e.message || '操作失败，请重试' : '' });
    } finally { if (this.ctx.active()) this.setData({ updatingId: '' }); }
  },
  onBump(e) {
    const id = e.currentTarget.dataset.id, row = this._stocks.find((r) => r.id === id), delta = Number(e.currentTarget.dataset.delta);
    if (!row || ![-1, 1].includes(delta) || row.qty + delta < 0 || row.qty + delta > MAX_COUNT) return;
    return this.mutate(id, '/items/' + encodeURIComponent(id), 'PUT', { qty: row.qty + delta }, 'stock', '数量已更新');
  },
  onToBuy(e) {
    const id = e.currentTarget.dataset.id;
    if (!this._stocks.some((r) => r.id === id)) return;
    return this.mutate(id, '/items/' + encodeURIComponent(id) + '/to-buy', 'POST', undefined, 'buy', '已加入采买清单');
  },
  onToggleBought(e) {
    if (!this.ctx.active() || this.data.updatingId) return;
    const id = e.currentTarget.dataset.id, row = this._buys.find((r) => r.id === id);
    if (!row || this._uncertain[id]) return;
    if (row.bought) return this.mutate(id, '/buys/' + encodeURIComponent(id) + '/reopen', 'POST', undefined, 'buy', '已重新标为待买');
    this.setData({ restockOpen: true, restockItem: row, intoQty: '1', restockError: '' });
  },
  onQtyInput(e) { if (!this.data.updatingId) this.setData({ intoQty: e.detail.value, restockError: '' }); },
  onCloseRestock() { if (!this.data.updatingId) this.setData({ restockOpen: false }); },
  onBoughtOnly() { return this.finishBought(false); },
  onRestock() { return this.finishBought(true); },
  finishBought(intoStock) {
    const row = this.data.restockItem; if (!row || !this.data.restockOpen || this._uncertain[row.id]) return;
    let qty = null;
    if (intoStock) {
      try {
        qty = count(this.data.intoQty, '入库数量'); if (!qty) throw new Error('入库数量至少为 1');
        const target = this._stocks.find((s) => s.id === row.stock_item_id);
        if (target && target.qty + qty > MAX_COUNT) throw new Error('入库后数量不能超过 2147483647');
      }
      catch (e) { this.setData({ restockError: e.message }); return; }
    }
    return this.mutate(row.id, '/buys/' + encodeURIComponent(row.id) + '/bought', 'POST', { into_stock_qty: qty }, 'buy', intoStock ? '已买到并入库' : '已标记买到', intoStock);
  },
  noop() {},
});
