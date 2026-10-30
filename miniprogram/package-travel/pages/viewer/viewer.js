const { pluginContext, confirm } = require('../../../utils/plugin-context');
const { preserve, pictures } = require('../../utils/travel');
const { initial, memoryPicker, handlers } = require('../../utils/memory-picker');
Page({
  ...handlers,
  data: { ...initial, loading: true, error: '', refreshError: '', actionError: '', items: [], current: 0, total: 0, trip: null, updating: false, saving: false, albumDenied: false },
  onLoad(query) {
    this.ctx = pluginContext(query, 'travel'); this.id = query && query.id || ''; this.city = query && query.city || ''; this._rows = []; this._loaded = false; this._loadId = 0; this._visible = true;
    this.picker = memoryPicker(this, this.ctx, (row) => this.setMemory(row.id));
    if (!this.ctx.active() || !this.id || !this.city) { this.setData({ loading: false, error: '当前旅行记录不可用，请返回图集重试' }); return; } return this.load();
  },
  onShow() { this._visible = true; if (this._loaded) return this.load(); },
  onHide() { this._visible = false; clearTimeout(this._timer); },
  onUnload() { this.onHide(); this.picker.dispose(); this.ctx.close(); },
  busy() { return this.data.updating || this.data.saving; },
  async load(internal = false) {
    if (!this.ctx.active()) return;
    if (this.busy() && !internal) {
      clearTimeout(this._timer);
      if (this._visible && this._rows.some((r) => r.ai_status === 'generating')) this._timer = setTimeout(() => this.load(), 5000);
      return;
    }
    clearTimeout(this._timer); const id = ++this._loadId;
    if (!this._loaded) this.setData({ loading: true, error: '' });
    try {
      const rows = await this.ctx.request('/trips'); if (!this.ctx.active() || id !== this._loadId) return;
      const selected = this.data.trip && this.data.trip.id || this.id;
      this._rows = preserve(rows.filter((r) => r.city_name === this.city), this._rows);
      if (!this._rows.length) { this.setData({ loading: false, error: '这段旅行可能已被删除，请返回图集刷新', trip: null, total: 0 }); return; }
      if (!this._loaded && !this._rows.some((r) => r.id === this.id)) throw new Error('这段旅行已不存在，请返回图集刷新');
      const current = Math.max(0, this._rows.findIndex((r) => r.id === selected)); this._loaded = true;
      this.setData({ loading: false, error: '', refreshError: '', current }); this.render();
      pictures(this.ctx, this._rows, () => this.ctx.active() && id === this._loadId, (row, field, file) => { row[field] = file; this.render(); });
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData(this._loaded ? { refreshError: '刷新失败，仍显示上次照片，点击重试' } : { loading: false, error: e.message || '加载失败，请重试' }); }
    if (this.ctx.active() && id === this._loadId && this._visible && this._rows.some((r) => r.ai_status === 'generating')) this._timer = setTimeout(() => this.load(), 5000);
  },
  render() { this.setData({ items: this._rows, total: this._rows.length, trip: this._rows[this.data.current] || null }); },
  onRetry() { return this.load(); },
  onChange(e) { const current = Number(e.detail.current); if (!this.busy() && current >= 0 && current < this._rows.length) { this.setData({ current, actionError: '', albumDenied: false }); this.render(); } },
  onStep(e) { this.onChange({ detail: { current: this.data.current + Number(e.currentTarget.dataset.delta) } }); },
  onPreview() { const trip = this.data.trip;
    if (!this.ctx.active() || !trip || !trip.cover || this.busy()) return;
    wx.previewImage({ current: trip.cover, urls: this._rows.filter((r) => r.cover).map((r) => r.cover) });
  },
  onOpenMemory() { const row = this.data.trip; if (!this.busy() && row) return this.picker.open(row.place || row.city_name); },
  onUnlinkMemory() { return this.setMemory(null); },
  async setMemory(memoryId) {
    const trip = this.data.trip; if (!this.ctx.active() || !trip || this.busy()) return;
    this._loadId += 1; clearTimeout(this._timer); this.setData({ updating: true, actionError: '' });
    try {
      const row = await this.ctx.request('/trips/' + encodeURIComponent(trip.id) + '/memory', 'PUT', { memory_id: memoryId });
      if (!this.ctx.active()) return;
      this._rows = preserve(this._rows.map((r) => r.id === row.id ? row : r), this._rows); this.render();
      await this.load(true); if (this.ctx.active()) wx.showToast({ title: memoryId ? '已关联回忆' : '已取消关联', icon: 'none' });
    } catch (e) { if (this.ctx.active()) this.setData({ actionError: e.message || '关联失败，请重试' }); }
    finally { if (this.ctx.active()) this.setData({ updating: false }); }
  },
  onViewMemory() {
    const trip = this.data.trip; if (!this.ctx.active() || this.busy() || !trip || !trip.memory) return;
    this.ctx.open('package-memory/pages/detail/detail', trip.memory.id);
  },
  async onRegenerate() {
    const trip = this.data.trip; if (!this.ctx.active() || this.busy() || !trip || trip.ai_status !== 'failed') return;
    this._loadId += 1; clearTimeout(this._timer); this.setData({ updating: true, actionError: '' });
    try { await this.ctx.request('/trips/' + encodeURIComponent(trip.id) + '/retry', 'POST'); if (this.ctx.active()) await this.load(true); }
    catch (e) { if (this.ctx.active()) this.setData({ actionError: e.message || '重试失败，请稍后再试' }); }
    finally { if (this.ctx.active()) this.setData({ updating: false }); }
  },
  async onSaveImage() {
    const trip = this.data.trip; if (!this.ctx.active() || this.busy() || !trip) return;
    this.setData({ saving: true, actionError: '', albumDenied: false });
    try {
      const filePath = trip.cover || await this.ctx.image(trip.image_url); if (!this.ctx.active()) return;
      if (!filePath) throw new Error('照片尚未加载，请稍后再试');
      await new Promise((resolve, reject) => wx.saveImageToPhotosAlbum({ filePath, success: resolve,
        fail(e) { const err = new Error(/auth deny|auth denied|authorize|permission/i.test(e.errMsg || '') ? '需要相册权限，请在设置中允许保存后重试' : /cancel/.test(e.errMsg || '') ? '已取消保存' : '保存失败，请稍后再试'); err.denied = /auth deny|auth denied|authorize|permission/i.test(e.errMsg || ''); reject(err); } }));
      if (this.ctx.active()) wx.showToast({ title: '已保存到相册', icon: 'success' });
    } catch (e) { if (this.ctx.active()) this.setData({ actionError: e.message || '下载失败，请重试', albumDenied: !!e.denied }); }
    finally { if (this.ctx.active()) this.setData({ saving: false }); }
  },
  onAlbumSettings() { if (this.ctx.active() && this.data.albumDenied) wx.openSetting({}); },
  async onDelete() {
    const trip = this.data.trip; if (!this.ctx.active() || this.busy() || !trip) return;
    this.setData({ updating: true, actionError: '' });
    const yes = await confirm({ title: '删除这段旅行', content: '删除后无法恢复。关联的回忆会保留。', confirmText: '删除', confirmColor: '#c0492b' });
    if (!this.ctx.active()) return; if (!yes) { this.setData({ updating: false }); return; }
    try {
      try { await this.ctx.request('/trips/' + encodeURIComponent(trip.id), 'DELETE'); } catch (e) { if (e.statusCode !== 404) throw e; }
      if (!this.ctx.active()) return; wx.showToast({ title: '已删除', icon: 'success' });
      const url = '/package-travel/pages/city/city?familyId=' + encodeURIComponent(this.ctx.familyId) + '&city=' + encodeURIComponent(this.city);
      wx.navigateBack({ fail() { wx.redirectTo({ url }); } });
    } catch (e) { if (this.ctx.active()) this.setData({ updating: false, actionError: e.message || '删除失败，请重试' }); }
  },
  onImageError(e) { const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id); if (row) { row.cover = ''; this.render(); } },
});
