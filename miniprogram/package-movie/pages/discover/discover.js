const { pluginContext } = require('../../../utils/plugin-context');
const { posters, preserve } = require('../../utils/movie');
Page({
  data: { loading: true, error: '', refreshError: '', filtering: false, loadingMore: false, moreError: '', hasMore: true,
    genreError: '', genres: [], sort: 'popular', items: [], detail: null, adding: false, detailError: '' },
  onLoad(query) {
    this.ctx = pluginContext(query, 'movie'); this._rows = []; this._genres = []; this._selected = []; this._page = 0; this._loadId = 0; this._loaded = false;
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    this.loadGenres(); return this.load();
  },
  onShow() { if (this._loaded) return this.load(); },
  onUnload() { this.ctx.close(); },
  async onPullDownRefresh() { try { await this.load(); } finally { wx.stopPullDownRefresh(); } },
  onReachBottom() { return this.load(false); },
  async loadGenres() {
    if (!this.ctx.active()) return;
    try {
      const rows = await this.ctx.request('/discover/genres'); if (!this.ctx.active()) return;
      this._genres = rows; this.setData({ genreError: '' }); this.renderGenres();
    } catch (e) { if (this.ctx.active()) this.setData({ genreError: '类型加载失败，点击重试；仍可浏览全部电影' }); }
  },
  renderGenres() { this.setData({ genres: this._genres.map((g) => ({ ...g, selected: this._selected.includes(g.id) })) }); },
  query(page) { return '/discover?sort=' + this.data.sort + '&page=' + page + (this._selected.length ? '&genres=' + this._selected.join(',') : ''); },
  async load(reset = true) {
    if (!this.ctx.active() || this.data.adding || (!reset && (this.data.loading || this.data.filtering || this.data.loadingMore || !this.data.hasMore))) return;
    const id = reset ? ++this._loadId : this._loadId, page = reset ? 1 : this._page + 1;
    if (reset) this.setData({ loading: !this._loaded, filtering: this._loaded, error: '', refreshError: '', loadingMore: false, moreError: '', detail: null });
    else this.setData({ loadingMore: true, moreError: '' });
    try {
      const rows = await this.ctx.request(this.query(page)); if (!this.ctx.active() || id !== this._loadId) return;
      const mapped = preserve(rows, this._rows, 'tmdb_id');
      if (reset) this._rows = mapped;
      else { const existing = new Set(this._rows.map((r) => r.tmdb_id)); this._rows = this._rows.concat(mapped.filter((r) => !existing.has(r.tmdb_id))); }
      this._page = page; this._loaded = true;
      this.setData({ loading: false, filtering: false, loadingMore: false, hasMore: rows.length > 0 && page < 500, items: this._rows });
      posters(this.ctx, this._rows, () => this.ctx.active() && id === this._loadId,
        (row, cover) => { row.cover = cover; this.setData({ items: this._rows }); if (this.data.detail && this.data.detail.tmdb_id === row.tmdb_id) this.setData({ 'detail.cover': cover }); });
    } catch (e) {
      if (!this.ctx.active() || id !== this._loadId) return;
      if (!reset) this.setData({ loadingMore: false, moreError: '加载更多失败，点击重试' });
      else this.setData(this._loaded ? { filtering: false, refreshError: '刷新失败，仍显示上次结果，点击重试' } : { loading: false, error: e.message || '片库加载失败，请重试' });
    }
  },
  onRetry() { return this.load(); },
  onMore() { return this.load(false); },
  onGenre(e) {
    if (this.data.adding) return;
    const id = Number(e.currentTarget.dataset.id); if (!this._genres.some((g) => g.id === id)) return;
    this._selected = this._selected.includes(id) ? this._selected.filter((g) => g !== id) : this._selected.concat(id);
    this.renderGenres(); return this.load();
  },
  onClearGenres() { if (!this.data.adding) { this._selected = []; this.renderGenres(); return this.load(); } },
  onSort(e) { const value = e.currentTarget.dataset.sort; if (!this.data.adding && ['popular', 'rating', 'newest'].includes(value) && value !== this.data.sort) { this.setData({ sort: value }); return this.load(); } },
  onDetail(e) {
    if (this.data.adding || this.data.filtering) return;
    const row = this._rows.find((r) => r.tmdb_id === Number(e.currentTarget.dataset.id));
    if (row) this.setData({ detail: row, detailError: '' });
  },
  onCloseDetail() { if (!this.data.adding) this.setData({ detail: null, detailError: '' }); },
  async onAdd() {
    const row = this.data.detail; if (!this.ctx.active() || !row || row.already_added || this.data.adding) return;
    this.setData({ adding: true, detailError: '' });
    try {
      await this.ctx.request('/movies/from_tmdb', 'POST', { tmdb_id: row.tmdb_id }); if (!this.ctx.active()) return;
      this.markAdded(row.tmdb_id); wx.showToast({ title: '已加入想看', icon: 'success' });
    } catch (e) {
      if (!this.ctx.active()) return;
      if (e.statusCode === 400 && /已经在片单/.test(e.message)) this.markAdded(row.tmdb_id);
      else this.setData({ detailError: !e.statusCode || e.statusCode >= 500 ? '加入结果暂未确认，请刷新片库核对后再试' : e.message || '加入失败，请重试' });
    } finally { if (this.ctx.active()) this.setData({ adding: false }); }
  },
  markAdded(id) { this._rows.forEach((r) => { if (r.tmdb_id === id) r.already_added = true; }); this.setData({ items: this._rows, detail: null, detailError: '' }); },
  onImageError(e) {
    const id = Number(e.currentTarget.dataset.id), row = this._rows.find((r) => r.tmdb_id === id);
    if (row) { row.cover = ''; this.setData({ items: this._rows }); if (this.data.detail && this.data.detail.tmdb_id === id) this.setData({ 'detail.cover': '' }); }
  },
  noop() {},
});
