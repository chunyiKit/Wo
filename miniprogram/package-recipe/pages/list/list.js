const { pluginContext } = require('../../../utils/plugin-context');
const { view, categories, pictures } = require('../../utils/recipe');
Page({
  data: { loading: true, error: '', refreshError: '', items: [], categories: [], category: '', total: 0 },
  onLoad(query) {
    this.ctx = pluginContext(query, 'recipe'); this._loaded = false; this._loadId = 0; this._rows = [];
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    return this.load();
  },
  onShow() { if (this._loaded) return this.load(); },
  onUnload() { this.ctx.close(); },
  async onPullDownRefresh() { try { await this.load(); } finally { wx.stopPullDownRefresh(); } },
  async load() {
    if (!this.ctx.active()) return;
    const id = ++this._loadId;
    if (!this._loaded) this.setData({ loading: true, error: '' });
    try {
      const rows = await this.ctx.request('/recipes');
      if (!this.ctx.active() || id !== this._loadId) return;
      this._loaded = true;
      const old = new Map(this._rows.map((r) => [r.id, r]));
      this._rows = rows.map((r) => {
        const previous = old.get(r.id), item = view(r);
        if (previous && previous.cover_url === r.cover_url) item.cover = previous.cover;
        return item;
      });
      const cats = categories(rows);
      if (this.data.category && !cats.includes(this.data.category)) this.setData({ category: '' });
      this.setData({ loading: false, error: '', refreshError: '', categories: cats, total: rows.length }); this.render();
      // 先显示文字列表，图片加载不会替换首屏或触发刷新转圈。
      for (const row of this._rows) {
        if (row.cover_url) pictures(this.ctx, { cover_url: row.cover_url }).then((result) => {
          if (!this.ctx.active() || id !== this._loadId) return;
          row.cover = result.cover; this.render();
        });
      }
    } catch (e) {
      if (this.ctx.active() && id === this._loadId) this.setData(this._loaded
        ? { refreshError: '刷新失败，仍显示上次菜谱，点击重试' }
        : { loading: false, error: e.message || '加载失败，请重试' });
    }
  },
  render() { this.setData({ items: this._rows.filter((r) => !this.data.category || r.category === this.data.category) }); },
  onFilter(e) { this.setData({ category: e.currentTarget.dataset.category || '' }); this.render(); },
  onRetry() { return this.load(); },
  onCreate() { this.ctx.open('package-recipe/pages/edit/edit'); },
  onDetail(e) { this.ctx.open('package-recipe/pages/detail/detail', e.currentTarget.dataset.id); },
  onImageError(e) {
    const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id);
    if (row) { row.cover = ''; this.render(); }
  },
});
