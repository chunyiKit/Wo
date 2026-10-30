const { pluginContext } = require('../../../utils/plugin-context');
const { preserve, pictures, grouped, openCity } = require('../../utils/travel');
const map = require('../../utils/map');
Page({
  data: { loading: true, error: '', refreshError: '', mapError: '', cityCount: 0, tripCount: 0, thumbs: [], photoHidden: false, cityOpen: false, cities: [],
    mapWidth: map.WIDTH, mapHeight: map.HEIGHT, dots: map.cityPoints, districtDots: [], labels: [], visitedDots: [], leaders: [], scale: 1, inverse: 1, mapX: 0, mapY: 0 },
  onLoad(query) {
    this.ctx = pluginContext(query, 'travel'); this._rows = []; this._loaded = false; this._loadId = 0; this._visible = true; this._revealed = [];
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; } return this.load();
  },
  onReady() { this.initMap(); },
  onShow() { this._visible = true; if (this._loaded) return this.load(); },
  onHide() { this._visible = false; clearTimeout(this._timer); },
  onUnload() { this.onHide(); this.ctx.close(); clearTimeout(this._frame); this.state = null; },
  initMap() {
    if (!this.ctx.active()) return;
    wx.createSelectorQuery().select('#travel-map').fields({ size: true, rect: true }).exec((result) => {
      if (!this.ctx.active()) return; const r = result[0];
      if (!r || !r.width || !r.height) { this.setData({ mapError: '地图加载失败，请重试' }); return; }
      this.width = r.width; this.height = r.height; this.rect = r;
      this.state = map.fit(r.width, r.height); this.setData({ mapError: '' }); this.draw();
    });
  },
  async load() {
    if (!this.ctx.active()) return; clearTimeout(this._timer); const id = ++this._loadId;
    if (!this._loaded) this.setData({ loading: true, error: '' });
    try {
      const rows = await this.ctx.request('/trips'); if (!this.ctx.active() || id !== this._loadId) return;
      this._rows = preserve(rows, this._rows); this._loaded = true; this.updateCities(); this.setData({ loading: false, error: '', refreshError: '' });
      pictures(this.ctx, this._rows, () => this.ctx.active() && id === this._loadId, (row, field, file) => { row[field] = file; this.updateCities(); });
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData(this._loaded ? { refreshError: '刷新失败，仍显示已有旅行，点击重试' } : { loading: false, error: e.message || '加载失败，请重试' }); }
    if (this.ctx.active() && id === this._loadId && this._visible && this._rows.some((r) => r.ai_status === 'generating')) this._timer = setTimeout(() => this.load(), 5000);
  },
  updateCities() { this.visited = grouped(this._rows); this.setData({ cityCount: this.visited.length, tripCount: this._rows.length, cities: this.visited.map((c) => ({ name: c.name, count: c.trips.length, cover: c.cover })) }); this.scheduleDraw(); },
  scheduleDraw() { if (!this.state || this._frame != null) return; this._frame = setTimeout(() => { this._frame = null; if (this.ctx.active()) this.draw(); }, 16); },
  draw() {
    if (!this.state) return;
    const thumbs = map.thumbnails(this.visited || [], this.state, this.width, this.height, this.data.photoHidden, this._revealed);
    const districtDots = this.state.scale >= this.state.base * 3.5 ? map.districtPoints.filter((p) => { const s = map.screen(this.state, p); return s.x >= 0 && s.x <= this.width && s.y >= 0 && s.y <= this.height; }) : [];
    const labelRows = this.state.scale >= this.state.base * 1.25 ? map.cityPoints.concat(districtDots) : [];
    const leaders = thumbs.map((c) => { const x = map.clamp(c.dotX, c.left, c.left + 84), y = map.clamp(c.dotY, c.top, c.top + 80);
      return { name: c.name, x: c.dotX, y: c.dotY, width: Math.hypot(x - c.dotX, y - c.dotY), angle: Math.atan2(y - c.dotY, x - c.dotX) * 180 / Math.PI }; });
    this.setData({ scale: this.state.scale, inverse: 1 / this.state.scale, mapX: this.state.x, mapY: this.state.y, districtDots,
      labels: map.labels(this.state, this.width, this.height, labelRows), visitedDots: (this.visited || []).map((c) => ({ name: c.name, ...map.project(c.lng, c.lat) })), leaders,
      thumbs: thumbs.map((c) => ({ name: c.name, left: c.left, top: c.top, cover: c.cover, count: c.count, status: c.status })) });
  },
  onRetry() { return this.load(); },
  onMapRetry() { this.initMap(); },
  onCreate() { this.ctx.open('package-travel/pages/add/add'); },
  onCity(e) { openCity(this.ctx, e.currentTarget.dataset.city); },
  onCities() { this.setData({ cityOpen: !this.data.cityOpen }); },
  onCloseCities() { this.setData({ cityOpen: false }); },
  onPhotoToggle() { this.setData({ photoHidden: !this.data.photoHidden }); this._revealed = []; this.scheduleDraw(); },
  onZoom(e) { if (!this.state) return; this.state = map.zoom(this.state, { x: this.width / 2, y: this.height / 2 }, e.currentTarget.dataset.direction === 'out' ? 1 / 1.3 : 1.3); this.scheduleDraw(); },
  onReset() { if (this.state) { this.state = map.fit(this.width, this.height); this.scheduleDraw(); } },
  touch(t) { return Number.isFinite(t.x) ? { x: t.x, y: t.y } : { x: t.clientX - (this.rect.left || 0), y: t.clientY - (this.rect.top || 0) }; },
  gesture(touches) {
    const a = this.touch(touches[0]), b = touches[1] ? this.touch(touches[1]) : a, focal = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    return { count: touches.length, focal, distance: touches.length > 1 ? Math.hypot(a.x - b.x, a.y - b.y) : 0 };
  },
  onTouchStart(e) {
    if (!this.state || !e.touches.length) return;
    const g = this.gesture(e.touches); this._gesture = { ...g, scale: this.state.scale, anchor: { x: (g.focal.x - this.state.x) / this.state.scale, y: (g.focal.y - this.state.y) / this.state.scale }, moved: false };
  },
  onTouchMove(e) {
    if (!this._gesture || !e.touches.length) return;
    if (e.touches.length !== this._gesture.count) { this.onTouchStart(e); this._gesture.moved = true; return; }
    const g = this.gesture(e.touches), start = this._gesture;
    const scale = map.clamp(start.scale * (g.distance && start.distance ? g.distance / start.distance : 1), this.state.base * .85, this.state.base * 5);
    if (Math.hypot(g.focal.x - start.focal.x, g.focal.y - start.focal.y) > 4 || Math.abs(scale - start.scale) > .01) start.moved = true;
    this.state = { ...this.state, scale, x: g.focal.x - start.anchor.x * scale, y: g.focal.y - start.anchor.y * scale }; this.scheduleDraw();
  },
  onTouchEnd(e) {
    const g = this._gesture; this._gesture = null;
    if (e.touches && e.touches.length) { this.onTouchStart(e); this._gesture.moved = true; return; }
    if (!g || g.moved || !this.data.photoHidden) return;
    let best = 26, hit = null; (this.visited || []).forEach((city) => { const p = map.screen(this.state, map.project(city.lng, city.lat)), distance = Math.hypot(p.x - g.focal.x, p.y - g.focal.y); if (distance < best) { best = distance; hit = city; } });
    if (hit) { this._revealed = this._revealed.includes(hit.name) ? this._revealed.filter((n) => n !== hit.name) : this._revealed.concat(hit.name); this.scheduleDraw(); }
  },
  onTouchCancel() { this._gesture = null; },
  onImageError(e) { const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id || r.city_name === e.currentTarget.dataset.city); if (row) { row.cover = ''; this.updateCities(); } },
  noop() {},
});
