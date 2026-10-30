const { pluginContext } = require('../../utils/plugin-context');
const { memoryMediaUrls } = require('../../utils/media-url');
const { pictures } = require('./travel');
const initial = { memoryOpen: false, memoryLoading: false, memoryError: '', memoryQuery: '', memoryRows: [], memoryHasMore: false };
function memoryPicker(page, tripCtx, selected) {
  const ctx = pluginContext({ familyId: tripCtx.familyId }, 'memory'); let rows = null, generation = 0, imageGeneration = 0, visibleCount = 100;
  const active = () => ctx.active() && tripCtx.active();
  function render(withImages = true) {
    const q = page.data.memoryQuery.trim().toLowerCase();
    const list = rows || [];
    const filtered = !q ? list : list.filter((r) => (r.location || '').toLowerCase().includes(q))
      .concat(list.filter((r) => !(r.location || '').toLowerCase().includes(q) && (r.title || '').toLowerCase().includes(q)));
    const visible = filtered.slice(0, visibleCount);
    page.setData({ memoryRows: visible, memoryHasMore: filtered.length > visibleCount });
    if (withImages) {
      const imageId = ++imageGeneration;
      loadPictures(visible, imageId);
    }
  }
  async function loadPictures(visible, id) {
    const pending = visible.filter((r) => r.photoId && !r.cover);
    if (!pending.length) return;
    const current = () => active() && page.data.memoryOpen && id === imageGeneration;
    try {
      const result = await memoryMediaUrls(ctx.familyId, pending.map((r) => r.photoId));
      if (!current()) return;
      pending.forEach((row) => { if (result.urls[row.photoId]) row.cover = result.urls[row.photoId]; }); render(false);
      // 本地盘等不支持预签名的环境，继续用带鉴权的图片下载。
      if (!result.ok) pictures(ctx, pending, current, (row, field, file) => { row[field] = file; render(false); });
    } catch (e) { /* 会话失效或图片失败时保持占位图。 */ }
  }
  async function load() {
    if (!active()) return;
    const id = ++generation; page.setData({ memoryLoading: !rows, memoryError: '' });
    try {
      const collected = [], cursors = new Set(); let cursor = '';
      do {
        const result = await ctx.requestWithMeta('/memories?limit=50' + (cursor ? '&cursor=' + encodeURIComponent(cursor) : ''));
        if (!active() || id !== generation) return;
        result.data.forEach((row) => collected.push(row)); cursor = result.meta && result.meta.cursor || '';
        if (cursor && cursors.has(cursor)) throw new Error('回忆分页异常，请重试');
        if (cursor) cursors.add(cursor);
      } while (cursor);
      rows = collected.map((r) => {
        const photo = (r.media || []).find((m) => m.kind === 'photo');
        return { id: r.id, title: r.title, location: r.location, event_date: r.event_date, cover: '', photoId: photo && photo.id || null, dateLabel: (r.event_date || '').slice(0, 10),
          image_url: photo ? '/api/v1/families/' + encodeURIComponent(ctx.familyId) + '/plugins/memory/memories/' + encodeURIComponent(r.id) + '/media/' + encodeURIComponent(photo.id) + '/raw' : null };
      });
      page.setData({ memoryLoading: false }); render();
    } catch (e) { if (active() && id === generation) page.setData({ memoryLoading: false, memoryError: e.message || '回忆加载失败，请重试' }); }
  }
  return {
    open(seed) { if (!active()) return; visibleCount = 100; page.setData({ memoryOpen: true, memoryQuery: seed || '', memoryError: '' }); if (rows) render(); else return load(); },
    load,
    input(value) { if (active()) { visibleCount = 100; page.setData({ memoryQuery: value }); render(); } },
    more() { if (active()) { visibleCount += 100; render(); } },
    pick(id) { const row = (rows || []).find((r) => r.id === id); if (active() && row) { this.close(); return selected(row); } },
    close() { generation += 1; imageGeneration += 1; if (active()) page.setData({ memoryOpen: false }); },
    dispose() { generation += 1; imageGeneration += 1; ctx.close(); },
  };
}
const handlers = {
  onMemoryQuery(e) { this.picker.input(e.detail.value); },
  onPickMemory(e) { return this.picker.pick(e.currentTarget.dataset.id); },
  onCloseMemory() { this.picker.close(); },
  onRetryMemories() { return this.picker.load(); },
  onMoreMemories() { this.picker.more(); },
  noop() {},
};
module.exports = { initial, memoryPicker, handlers };
