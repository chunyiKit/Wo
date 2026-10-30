const { pluginContext, confirm, returnTo } = require('../../../utils/plugin-context');
const { EMOJIS, payload } = require('../../utils/stock');
Page({
  data: { loading: true, error: '', isStock: true, editing: false, saving: false, deleting: false, formError: '',
    name: '', emoji: '📦', qty: '0', unit: '', lowAt: '', wantQty: '', note: '', emojis: EMOJIS },
  onLoad(query) {
    this.ctx = pluginContext(query, 'stock'); this.kind = query && query.kind === 'buy' ? 'buy' : 'stock'; this.id = query && query.id || '';
    this.resource = this.kind === 'stock' ? '/items' : '/buys'; this._ready = false; this._done = false; this._loadId = 0;
    this.setData({ isStock: this.kind === 'stock', editing: !!this.id, emoji: this.kind === 'stock' ? '📦' : '🛒' });
    wx.setNavigationBarTitle({ title: (this.id ? '编辑' : '新增') + (this.kind === 'stock' ? '囤货' : '采买') });
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    return this.load();
  },
  onUnload() { this.ctx.close(); },
  busy() { return this.data.saving || this.data.deleting || this._done; },
  async load() {
    if (!this.ctx.active() || this.busy()) return;
    const id = ++this._loadId; this.setData({ loading: true, error: '' });
    try {
      if (this.id) {
        const rows = await this.ctx.request(this.resource);
        if (!this.ctx.active() || id !== this._loadId) return;
        const row = rows.find((r) => r.id === this.id); if (!row) throw new Error('这条记录已不存在，请返回清单刷新');
        this.setData({ name: row.name, emoji: row.emoji, note: row.note || '', qty: String(row.qty == null ? 0 : row.qty),
          unit: row.unit || '', lowAt: row.low_at == null ? '' : String(row.low_at), wantQty: row.want_qty || '' });
      }
      this._ready = true; this.setData({ loading: false });
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData({ loading: false, error: e.message || '加载失败，请重试' }); }
  },
  onRetry() { return this.load(); },
  onInput(e) {
    const field = e.currentTarget.dataset.field;
    if (!this.busy() && ['name', 'qty', 'unit', 'lowAt', 'wantQty', 'note'].includes(field)) this.setData({ [field]: e.detail.value, formError: '' });
  },
  onEmoji(e) { if (!this.busy() && EMOJIS.includes(e.currentTarget.dataset.emoji)) this.setData({ emoji: e.currentTarget.dataset.emoji }); },
  async onSave() {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    let body; try { body = payload(this.data, this.kind); } catch (e) { this.setData({ formError: e.message }); return; }
    this.setData({ saving: true, formError: '' });
    try {
      await this.ctx.request(this.resource + (this.id ? '/' + encodeURIComponent(this.id) : ''), this.id ? 'PUT' : 'POST', body);
      if (!this.ctx.active()) return;
      this._done = true; wx.showToast({ title: '已保存', icon: 'success' }); returnTo('package-stock/pages/list/list', this.ctx.familyId);
    } catch (e) { if (this.ctx.active()) this.setData({ saving: false, formError: e.message || '保存失败，请重试' }); }
  },
  async onDelete() {
    if (!this.ctx.active() || !this._ready || !this.id || this.busy()) return;
    this.setData({ deleting: true });
    const yes = await confirm({ title: this.data.isStock ? '删除囤货' : '删除采买', content: '确定删除「' + this.data.name + '」吗？删除后无法恢复。', confirmText: '删除', confirmColor: '#c0492b' });
    if (!this.ctx.active()) return;
    if (!yes) { this.setData({ deleting: false }); return; }
    try {
      try { await this.ctx.request(this.resource + '/' + encodeURIComponent(this.id), 'DELETE'); }
      catch (e) { if (e.statusCode !== 404) throw e; }
      if (!this.ctx.active()) return;
      this._done = true; wx.showToast({ title: '已删除', icon: 'success' }); returnTo('package-stock/pages/list/list', this.ctx.familyId);
    } catch (e) { if (this.ctx.active()) this.setData({ deleting: false, formError: e.message || '删除失败，请重试' }); }
  },
});
