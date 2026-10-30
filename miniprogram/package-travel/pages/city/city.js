const { pluginContext } = require('../../../utils/plugin-context');
const { preserve, pictures } = require('../../utils/travel');
Page({
  data: { loading: true, error: '', refreshError: '', city: '', items: [] },
  onLoad(query) {
    this.ctx = pluginContext(query, 'travel'); this.city = query && query.city || ''; this._rows = []; this._loaded = false; this._loadId = 0; this._visible = true;
    this.setData({ city: this.city }); wx.setNavigationBarTitle({ title: this.city || '城市图集' });
    if (!this.ctx.active() || !this.city) { this.setData({ loading: false, error: '当前城市或家庭不可用，请返回地图重试' }); return; } return this.load();
  },
  onShow() { this._visible = true; if (this._loaded) return this.load(); },
  onHide() { this._visible = false; clearTimeout(this._timer); },
  onUnload() { this.onHide(); this.ctx.close(); },
  async onPullDownRefresh() { try { await this.load(); } finally { wx.stopPullDownRefresh(); } },
  async load() {
    if (!this.ctx.active()) return; clearTimeout(this._timer); const id = ++this._loadId;
    if (!this._loaded) this.setData({ loading: true, error: '' });
    try {
      const rows = await this.ctx.request('/trips'); if (!this.ctx.active() || id !== this._loadId) return;
      this._rows = preserve(rows.filter((r) => r.city_name === this.city), this._rows); this._loaded = true; this.setData({ loading: false, error: '', refreshError: '', items: this._rows });
      pictures(this.ctx, this._rows, () => this.ctx.active() && id === this._loadId, (row, field, file) => { row[field] = file; this.setData({ items: this._rows }); });
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData(this._loaded ? { refreshError: '刷新失败，仍显示已有图集，点击重试' } : { loading: false, error: e.message || '加载失败，请重试' }); }
    if (this.ctx.active() && id === this._loadId && this._visible && this._rows.some((r) => r.ai_status === 'generating')) this._timer = setTimeout(() => this.load(), 5000);
  },
  onRetry() { return this.load(); },
  onViewer(e) { const id = e.currentTarget.dataset.id;
    if (this.ctx.active() && this._rows.some((r) => r.id === id)) wx.navigateTo({ url: '/package-travel/pages/viewer/viewer?familyId=' + encodeURIComponent(this.ctx.familyId) + '&city=' + encodeURIComponent(this.city) + '&id=' + encodeURIComponent(id) });
  },
  onImageError(e) { const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id); if (row) { row.cover = ''; this.setData({ items: this._rows }); } },
});
