const { pluginContext } = require('../../../utils/plugin-context');
const { posters, preserve } = require('../../utils/movie');
Page({
  data: { loading: true, error: '', refreshError: '', actionError: '', watched: false, items: [], wantCount: 0, watchedCount: 0, updatingId: '' },
  onLoad(query) {
    this.ctx = pluginContext(query, 'movie'); this._loaded = false; this._loadId = 0; this._rows = []; this._visible = true; this._polls = 6;
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    return this.load();
  },
  onShow() { this._visible = true; if (this._loaded) { this._polls = 6; return this.load(); } },
  onHide() { this._visible = false; clearTimeout(this._timer); },
  onUnload() { this.onHide(); this.ctx.close(); },
  async onPullDownRefresh() { this._polls = 6; try { await this.load(); } finally { wx.stopPullDownRefresh(); } },
  async load(internal = false) {
    if (!this.ctx.active() || (this.data.updatingId && !internal)) return;
    clearTimeout(this._timer); const id = ++this._loadId;
    if (!this._loaded) this.setData({ loading: true, error: '' });
    try {
      const rows = await this.ctx.request('/movies'); if (!this.ctx.active() || id !== this._loadId) return;
      this._rows = preserve(rows, this._rows, 'id'); this._loaded = true;
      this.setData({ loading: false, error: '', refreshError: '' }); this.render();
      posters(this.ctx, this._rows, () => this.ctx.active() && id === this._loadId,
        (row, cover) => { row.cover = cover; this.render(); });
    } catch (e) {
      if (this.ctx.active() && id === this._loadId) this.setData(this._loaded ? { refreshError: '刷新失败，仍显示上次片单，点击重试' }
        : { loading: false, error: e.message || '加载失败，请重试' });
    }
    if (this.ctx.active() && id === this._loadId && this._visible && this._polls > 0 && this._rows.some((r) => r.ai_status === 'pending')) {
      this._polls -= 1; this._timer = setTimeout(() => this.load(), 5000);
    }
  },
  render() { this.setData({ items: this._rows.filter((r) => r.watched === this.data.watched),
    wantCount: this._rows.filter((r) => !r.watched).length, watchedCount: this._rows.filter((r) => r.watched).length }); },
  onTab(e) { this.setData({ watched: e.currentTarget.dataset.watched === 'yes' }); this.render(); },
  onRetry() { this._polls = 6; return this.load(); },
  onCreate() { if (!this.data.updatingId) this.ctx.open('package-movie/pages/edit/edit'); },
  onEdit(e) { if (!this.data.updatingId) this.ctx.open('package-movie/pages/edit/edit', e.currentTarget.dataset.id); },
  onDiscover() { if (!this.data.updatingId) this.ctx.open('package-movie/pages/discover/discover'); },
  async change(e, enrich) {
    const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id);
    if (!this.ctx.active() || this.data.updatingId || !row) return;
    clearTimeout(this._timer); this._loadId += 1; this.setData({ updatingId: row.id, actionError: '' });
    try {
      const updated = await this.ctx.request('/movies/' + encodeURIComponent(row.id) + (enrich ? '/enrich' : ''), enrich ? 'POST' : 'PUT', enrich ? undefined : { watched: !row.watched });
      if (!this.ctx.active()) return;
      this._rows = preserve(this._rows.map((r) => r.id === row.id ? updated : r), this._rows, 'id'); this.render();
      this._polls = 6; await this.load(true);
      if (this.ctx.active()) wx.showToast({ title: enrich ? '正在重新补充' : updated.watched ? '已标记看过' : '已放回想看', icon: 'none' });
    } catch (e) { if (this.ctx.active()) this.setData({ actionError: e.message || '操作失败，请重试' }); }
    finally { if (this.ctx.active()) this.setData({ updatingId: '' }); }
  },
  onToggle(e) { return this.change(e, false); },
  onEnrich(e) { return this.change(e, true); },
  onImageError(e) { const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id); if (row) { row.cover = ''; this.render(); } },
});
