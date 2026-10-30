const { context, location, back } = require('../../utils/plant');
const { resolveRegion, savedRegion } = require('../../utils/region');
const { confirm } = require('../../../utils/plugin-context');

Page({
  data: {
    loading: true, error: '', formError: '', regionValue: [], regionChanged: false,
    hasLocation: false, selectedLocation: null, selectedName: '', queryName: '', regionNote: '',
    savedLocation: null, savedName: '', placements: [], newPlacement: '', saving: false,
  },
  onLoad(q) {
    this.ctx = context(q);
    this._ready = false;
    this._done = false;
    this._loadId = 0;
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用' }); return; }
    return this.load();
  },
  onUnload() { this.ctx.close(); },
  busy() { return this._done || this.data.saving || this._confirming; },
  onRetry() { return this.load(); },
  async load() {
    if (!this.ctx.active() || this.busy()) return;
    const n = ++this._loadId;
    this.setData({ loading: true, error: '' });
    try {
      const r = await this.ctx.request('/settings');
      if (!this.ctx.active() || n !== this._loadId) return;
      this._original = r;
      const region = savedRegion(r);
      this._selection = region || (location(r) ? { latitude: r.latitude, longitude: r.longitude, label: r.location_label || 'App 已保存的天气位置', note: '沿用 App 保存的天气位置，也可重新选择地区。' } : null);
      this.setData({ loading: false, placements: r.placements.slice(), regionValue: region ? region.values : [], regionChanged: false });
      this._ready = true;
      this.derive();
    } catch (e) {
      if (this.ctx.active() && n === this._loadId) this.setData({ loading: false, error: e.message || '加载失败，请重试' });
    }
  },
  derive() {
    const selected = this._selection, original = this._original;
    this.setData({
      hasLocation: !!location(selected), selectedLocation: location(selected),
      selectedName: selected ? selected.label : '尚未选择天气地区',
      queryName: selected ? selected.queryName || selected.label : '',
      regionNote: selected ? selected.note : '',
      savedLocation: location(original), savedName: location(original) ? original.location_label || 'App 已保存的天气位置' : '家庭尚未保存天气地区',
    });
  },
  onRegionChange(e) {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    const region = resolveRegion(e.detail.value);
    if (!region) { this.setData({ formError: '地区选择无效，请重新选择省、市、区县' }); return; }
    this._selection = region;
    this.setData({ regionValue: region.values, regionChanged: true, formError: '' });
    this.derive();
  },
  onClearRegion() {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    this._selection = null;
    this.setData({ regionValue: [], regionChanged: true, formError: '' });
    this.derive();
  },
  onInput(e) {
    if (!this.busy() && e.currentTarget.dataset.field === 'newPlacement') this.setData({ newPlacement: e.detail.value, formError: '' });
  },
  onAddPlacement() {
    if (this.busy()) return;
    const name = this.data.newPlacement.trim();
    if (!name || name.length > 24 || this.data.placements.includes(name) || this.data.placements.length >= 30) {
      this.setData({ formError: '位置标签须为 1～24 字，不能重复，最多 30 个' }); return;
    }
    this.setData({ placements: this.data.placements.concat(name), newPlacement: '', formError: '' });
  },
  async onRemovePlacement(e) {
    if (!this.ctx.active() || this.busy()) return;
    const value = e.currentTarget.dataset.value;
    if (!this.data.placements.includes(value)) return;
    if (this.data.placements.length <= 1) { this.setData({ formError: '请至少保留一个摆放位置' }); return; }
    this._confirming = true;
    const yes = await confirm({ title: '移除摆放候选', content: '移除「' + value + '」只影响候选列表，已保存植物的位置不会改变。', confirmText: '移除' });
    this._confirming = false;
    if (this.ctx.active() && yes) this.setData({ placements: this.data.placements.filter((v) => v !== value) });
  },
  async onSave() {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    const body = { placements: this.data.placements };
    if (this.data.regionChanged) Object.assign(body, this._selection ? {
      latitude: this._selection.latitude, longitude: this._selection.longitude, location_label: this._selection.label,
    } : { latitude: null, longitude: null, location_label: null });
    this.setData({ saving: true, formError: '' });
    try {
      await this.ctx.request('/settings', 'PUT', body);
      if (!this.ctx.active()) return;
      this._done = true;
      wx.showToast({ title: '已保存默认环境', icon: 'success' });
      back(this.ctx);
    } catch (e) {
      if (this.ctx.active()) this.setData({ saving: false, formError: e.message || '保存失败，请重试，当前设置已保留' });
    }
  },
});
