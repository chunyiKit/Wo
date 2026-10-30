function view(row) {
  const rated = typeof row.tmdb_rating === 'number' && row.tmdb_rating > 0;
  return { ...row, cover: '', ratingLabel: rated ? '★ ' + row.tmdb_rating.toFixed(1) + ' TMDB' : '',
    statusLabel: row.ai_status === 'pending' ? '正在补充简介与海报…' : row.ai_status === 'failed' ? '补充失败' : '',
    year: row.release_date && row.release_date.slice(0, 4) || '' };
}
function payload(data, editing) {
  const title = data.title.trim(), note = data.note.trim();
  if (!title || title.length > 80) throw new Error('请填写片名，最多 80 个字');
  if (note.length > 500) throw new Error('备注最多 500 个字');
  const body = { title, note: note || null }; if (editing) body.watched = !!data.watched;
  return body;
}
// 同时最多下载四张，文字内容先呈现；页面和刷新代次失效后不再启动图片请求。
async function posters(ctx, rows, active, received) {
  let next = 0;
  async function worker() {
    while (active() && next < rows.length) {
      const row = rows[next++]; if (!row.poster_url || row.cover) continue;
      try { const cover = await ctx.image(row.poster_url); if (active() && cover) received(row, cover); } catch (e) { /* 回退电影占位图。 */ }
    }
  }
  await Promise.all([worker(), worker(), worker(), worker()]);
}
function preserve(rows, previous, key) {
  return rows.map((row) => { const result = view(row), old = previous.find((r) => r[key] === row[key]);
    if (old && old.poster_url === row.poster_url) result.cover = old.cover; return result; });
}
module.exports = { view, payload, posters, preserve };
