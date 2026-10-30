function view(row) {
  return { ...row, cover: '', memoryCover: '', statusLabel: row.ai_status === 'generating' ? '正在生成旅行图…'
    : row.ai_status === 'failed' ? '生成失败，保留上传照片' : '旅行图已生成', dateLabel: (row.created_at || '').slice(0, 10) };
}
function preserve(rows, previous) {
  return rows.map((r) => { const result = view(r), old = previous.find((p) => p.id === r.id);
    if (old && old.image_url === r.image_url) result.cover = old.cover;
    if (old && old.memory && r.memory && old.memory.cover_url === r.memory.cover_url) result.memoryCover = old.memoryCover;
    return result;
  });
}
async function pictures(ctx, rows, active, received) {
  let next = 0;
  async function worker() {
    while (active() && next < rows.length) {
      const row = rows[next++];
      for (const field of ['cover', 'memoryCover']) {
        const path = field === 'cover' ? row.image_url : row.memory && row.memory.cover_url;
        if (!active() || !path || row[field]) continue;
        try { const file = await ctx.image(path); if (active() && file) received(row, field, file); } catch (e) { /* 失败保留占位图。 */ }
      }
    }
  }
  await Promise.all([worker(), worker(), worker(), worker()]);
}
function grouped(rows) {
  const cities = [];
  rows.forEach((r) => { let city = cities.find((c) => c.name === r.city_name);
    if (!city) { city = { name: r.city_name, lng: r.city_lng, lat: r.city_lat, trips: [], cover: r.cover, status: r.ai_status }; cities.push(city); }
    city.trips.push(r);
  });
  return cities;
}
function openCity(ctx, name) {
  if (ctx.active()) wx.navigateTo({ url: '/package-travel/pages/city/city?familyId=' + encodeURIComponent(ctx.familyId) + '&city=' + encodeURIComponent(name) });
}
function choosePhoto() {
  return new Promise((resolve, reject) => wx.chooseMedia({ count: 1, mediaType: ['image'], sourceType: ['album'], sizeType: ['compressed'],
    success(r) { const f = r.tempFiles && r.tempFiles[0]; if (!f) { resolve(null); return; }
      if (f.size > 20 * 1024 * 1024) { reject(new Error('照片不能超过 20 MB')); return; } resolve(f.tempFilePath); },
    fail(e) { if (/cancel/.test(e.errMsg || '')) resolve(null); else reject(new Error('选择照片失败，请检查相册权限')); },
  }));
}
module.exports = { view, preserve, pictures, grouped, openCity, choosePhoto };
