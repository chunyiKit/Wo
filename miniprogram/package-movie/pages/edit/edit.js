const { pluginContext, confirm, returnTo } = require('../../../utils/plugin-context');
const { payload, view } = require('../../utils/movie');
Page({
  data: { loading: true, error: '', editing: false, title: '', note: '', watched: false, movie: null, saving: false, deleting: false, formError: '' },
  onLoad(query) {
    this.ctx = pluginContext(query, 'movie'); this.id = query && query.id || ''; this._ready = false; this._done = false; this._loadId = 0;
    this.setData({ editing: !!this.id }); wx.setNavigationBarTitle({ title: this.id ? '编辑电影' : '新增电影' });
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
        const rows = await this.ctx.request('/movies'); if (!this.ctx.active() || id !== this._loadId) return;
        const row = rows.find((r) => r.id === this.id); if (!row) throw new Error('这部电影已不存在，请返回片单刷新');
        this.setData({ title: row.title, note: row.note || '', watched: row.watched, movie: view(row) });
        if (row.poster_url) this.ctx.image(row.poster_url).then((cover) => {
          if (this.ctx.active() && id === this._loadId) this.setData({ 'movie.cover': cover });
        }).catch(() => {});
      }
      this._ready = true; this.setData({ loading: false });
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData({ loading: false, error: e.message || '加载失败，请重试' }); }
  },
  onRetry() { return this.load(); },
  onInput(e) { const field = e.currentTarget.dataset.field; if (!this.busy() && ['title', 'note'].includes(field)) this.setData({ [field]: e.detail.value, formError: '' }); },
  onWatched(e) { if (!this.busy()) this.setData({ watched: !!e.detail.value }); },
  onImageError() { if (this.data.movie) this.setData({ 'movie.cover': '' }); },
  async onSave() {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    let body; try { body = payload(this.data, !!this.id); } catch (e) { this.setData({ formError: e.message }); return; }
    this.setData({ saving: true, formError: '' });
    try {
      await this.ctx.request('/movies' + (this.id ? '/' + encodeURIComponent(this.id) : ''), this.id ? 'PUT' : 'POST', body);
      if (!this.ctx.active()) return; this._done = true; wx.showToast({ title: '已保存', icon: 'success' }); returnTo('package-movie/pages/list/list', this.ctx.familyId);
    } catch (e) { if (this.ctx.active()) this.setData({ saving: false, formError: e.message || '保存失败，请重试' }); }
  },
  async onDelete() {
    if (!this.ctx.active() || !this._ready || !this.id || this.busy()) return;
    this.setData({ deleting: true });
    const yes = await confirm({ title: '删除电影', content: '确定删除「' + this.data.title + '」吗？删除后无法恢复。', confirmText: '删除', confirmColor: '#c0492b' });
    if (!this.ctx.active()) return; if (!yes) { this.setData({ deleting: false }); return; }
    try {
      try { await this.ctx.request('/movies/' + encodeURIComponent(this.id), 'DELETE'); } catch (e) { if (e.statusCode !== 404) throw e; }
      if (!this.ctx.active()) return; this._done = true; wx.showToast({ title: '已删除', icon: 'success' }); returnTo('package-movie/pages/list/list', this.ctx.familyId);
    } catch (e) { if (this.ctx.active()) this.setData({ deleting: false, formError: e.message || '删除失败，请重试' }); }
  },
});
