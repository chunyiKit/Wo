const { pluginContext, returnTo } = require('../../../utils/plugin-context');
const { choosePhoto } = require('../../utils/travel');
const { cities, districts } = require('../../utils/map');
const { initial, memoryPicker, handlers } = require('../../utils/memory-picker');
const allCities = cities.concat(districts).map((c, key) => ({ ...c, key }));
Page({
  ...handlers,
  data: { ...initial, city: null, cityOpen: false, cityQuery: '', cityRows: [], place: '', caption: '', memory: null, photo: '', picking: false, saving: false, uncertain: false, formError: '' },
  onLoad(query) { this.ctx = pluginContext(query, 'travel'); this._done = false; this.picker = memoryPicker(this, this.ctx, (row) => this.setData({ memory: row }));
    if (!this.ctx.active()) this.setData({ formError: '当前家庭不可用，请返回首页重试' }); },
  onUnload() { this.picker.dispose(); this.ctx.close(); },
  busy() { return this.data.saving || this.data.picking || this.data.uncertain || this._done; },
  onInput(e) { const field = e.currentTarget.dataset.field; if (!this.busy() && ['place', 'caption'].includes(field)) this.setData({ [field]: e.detail.value, formError: '' }); },
  onOpenCities() { if (!this.busy()) { this.setData({ cityOpen: true, cityQuery: '' }); this.filterCities(); } },
  onCityQuery(e) { this.setData({ cityQuery: e.detail.value }); this.filterCities(); },
  filterCities() { const q = this.data.cityQuery.trim(); this.setData({ cityRows: q ? allCities.filter((c) => c.name.includes(q)).slice(0, 80) : allCities.slice(0, 60) }); },
  onPickCity(e) { const city = allCities.find((c) => c.key === Number(e.currentTarget.dataset.key)); if (city && !this.busy()) this.setData({ city, cityOpen: false, formError: '' }); },
  onCloseCities() { this.setData({ cityOpen: false }); },
  onOpenMemory() { if (!this.busy()) return this.picker.open(this.data.place.trim() || this.data.city && this.data.city.name || ''); },
  onClearMemory() { if (!this.busy()) this.setData({ memory: null }); },
  async onPhoto() {
    if (!this.ctx.active() || this.busy()) return; this.setData({ picking: true, formError: '' });
    try { const photo = await choosePhoto(); if (this.ctx.active() && photo) this.setData({ photo }); }
    catch (e) { if (this.ctx.active()) this.setData({ formError: e.message }); }
    finally { if (this.ctx.active()) this.setData({ picking: false }); }
  },
  async onSave() {
    if (!this.ctx.active() || this.busy()) return;
    if (!this.data.city || !this.data.photo) { this.setData({ formError: !this.data.city ? '先选择城市或区县' : '先选一张旅行照片' }); return; }
    const place = this.data.place.trim(), caption = this.data.caption.trim();
    if (place.length > 60 || caption.length > 200) { this.setData({ formError: place.length > 60 ? '具体地点最多 60 个字' : '想记住的话最多 200 个字' }); return; }
    this.setData({ saving: true, formError: '' });
    const city = this.data.city, body = { city_name: city.name, city_lng: String(city.lng), city_lat: String(city.lat), place, caption };
    if (this.data.memory) body.memory_id = this.data.memory.id;
    try {
      await this.ctx.upload('/trips', this.data.photo, body);
      if (!this.ctx.active()) return; this._done = true; wx.showToast({ title: '已保存，正在生成旅行图', icon: 'none' }); returnTo('package-travel/pages/list/list', this.ctx.familyId);
    } catch (e) {
      if (!this.ctx.active()) return;
      const uncertain = !e.statusCode || e.statusCode >= 500;
      this.setData({ saving: false, uncertain, formError: uncertain ? '保存结果暂未确认，请返回地图核对，避免重复创建' : e.message || '保存失败，请重试' });
    }
  },
  onReturn() { if (this.ctx.active()) returnTo('package-travel/pages/list/list', this.ctx.familyId); },
});
