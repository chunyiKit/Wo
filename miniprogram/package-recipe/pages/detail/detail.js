const { pluginContext, confirm, returnTo } = require('../../../utils/plugin-context');
const { view, pictures } = require('../../utils/recipe');
Page({
  data: { loading: true, error: '', refreshError: '', recipe: null, deleting: false,
    buyOpen: false, buyBusy: false, buyOptions: [], buyCount: 0, buyError: '', buyUncertain: false },
  onLoad(query) {
    this.ctx = pluginContext(query, 'recipe'); this.stock = pluginContext(query, 'stock');
    this.id = query && query.id; this._loaded = false; this._loadId = 0;
    if (!this.ctx.active() || !this.id) { this.setData({ loading: false, error: '菜谱不可用，请返回列表重试' }); return; }
    return this.load();
  },
  onShow() { if (this._loaded) return this.load(); },
  onUnload() { this.ctx.close(); this.stock.close(); },
  async load() {
    if (!this.ctx.active() || this.data.deleting || this.data.buyBusy) return;
    const id = ++this._loadId;
    if (!this._loaded) this.setData({ loading: true, error: '' });
    try {
      const row = view(await this.ctx.request('/recipes/' + encodeURIComponent(this.id)));
      if (!this.ctx.active() || id !== this._loadId) return;
      this._loaded = true; this.setData({ loading: false, error: '', refreshError: '', recipe: row });
      wx.setNavigationBarTitle({ title: row.name });
      pictures(this.ctx, row).then((result) => {
        if (this.ctx.active() && id === this._loadId) this.setData({ recipe: Object.assign({}, row, result) });
      });
    } catch (e) {
      if (this.ctx.active() && id === this._loadId) this.setData(this._loaded
        ? { refreshError: e.message || '刷新失败，点击重试' } : { loading: false, error: e.message || '加载失败，请重试' });
    }
  },
  onRetry() { return this.load(); },
  onEdit() { if (!this.data.deleting && !this.data.buyBusy) this.ctx.open('package-recipe/pages/edit/edit', this.id); },
  onImageError(e) { const field = e.currentTarget.dataset.field; if (['cover', 'avatar'].includes(field)) this.setData({ ['recipe.' + field]: '' }); },
  async onDelete() {
    if (!this.ctx.active() || !this._loaded || this.data.deleting || this.data.buyBusy) return;
    this.setData({ deleting: true }); this._loadId += 1;
    const yes = await confirm({ title: '删除菜谱', content: '确定删除「' + this.data.recipe.name + '」吗？删除后无法恢复。', confirmText: '删除', confirmColor: '#c0492b' });
    if (!this.ctx.active()) return;
    if (!yes) { this.setData({ deleting: false }); return; }
    try {
      try { await this.ctx.request('/recipes/' + encodeURIComponent(this.id), 'DELETE'); }
      catch (e) { if (e.statusCode !== 404) throw e; }
      if (!this.ctx.active()) return;
      wx.showToast({ title: '已删除', icon: 'success' }); returnTo('package-recipe/pages/list/list', this.ctx.familyId);
    } catch (e) { if (this.ctx.active()) this.setData({ deleting: false, refreshError: e.message || '删除失败，请重试' }); }
  },
  onOpenBuy() {
    if (!this.ctx.active() || this.data.deleting || this.data.buyBusy || !this.data.recipe) return;
    const options = this.data.recipe.ingredients.map((i, index) => ({ ...i, index, selected: true }));
    this.setData({ buyOpen: true, buyOptions: options, buyCount: options.length, buyError: '', buyUncertain: false });
  },
  onCloseBuy() { if (!this.data.buyBusy) this.setData({ buyOpen: false }); },
  onToggleBuy(e) {
    if (this.data.buyBusy || this.data.buyUncertain) return;
    const index = Number(e.currentTarget.dataset.index);
    const options = this.data.buyOptions.map((i) => i.index === index && !i.added ? { ...i, selected: !i.selected } : i);
    this.setData({ buyOptions: options, buyCount: options.filter((i) => i.selected && !i.added).length });
  },
  onToggleAll() {
    if (this.data.buyBusy || this.data.buyUncertain) return;
    const available = this.data.buyOptions.filter((i) => !i.added), all = available.every((i) => i.selected);
    const options = this.data.buyOptions.map((i) => i.added ? i : { ...i, selected: !all });
    this.setData({ buyOptions: options, buyCount: options.filter((i) => i.selected && !i.added).length });
  },
  async onConfirmBuy() {
    if (!this.ctx.active() || this.data.buyBusy || this.data.buyUncertain || !this.data.buyCount) return;
    this.setData({ buyBusy: true, buyError: '' });
    const selected = this.data.buyOptions.filter((i) => i.selected && !i.added), note = '来自菜谱「' + this.data.recipe.name + '」';
    const results = await Promise.all(selected.map(async (i) => {
      try { await this.stock.request('/buys', 'POST', { name: i.name, emoji: '🛒', want_qty: i.amount || null, note }); return { index: i.index, ok: true }; }
      catch (e) { return { index: i.index, ok: false, uncertain: !e.statusCode || e.statusCode >= 500 }; }
    }));
    if (!this.ctx.active()) return;
    const good = new Set(results.filter((r) => r.ok).map((r) => r.index)), failed = results.length - good.size;
    const options = this.data.buyOptions.map((i) => good.has(i.index) ? { ...i, added: true, selected: false } : i);
    const uncertain = results.some((r) => r.uncertain);
    this.setData({ buyBusy: false, buyOptions: options, buyCount: options.filter((i) => i.selected && !i.added).length, buyUncertain: uncertain,
      buyOpen: failed > 0, buyError: failed ? uncertain ? '部分请求结果未确认，请先核对采买清单，避免重复添加' : '部分食材添加失败，可重试剩余食材' : '' });
    wx.showToast({ title: failed ? '已加入 ' + good.size + ' 项，另有 ' + failed + ' 项待核对' : '已加入采买清单（' + good.size + ' 项）', icon: 'none' });
  },
  noop() {},
});
