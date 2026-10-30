const EMOJIS = ['📅','📌','🩺','🎂','✈️','🛒','💰','🎓','🏠','🚗','🎉','📞','💊','🐶','⚽','🍽️','📝'];
const REPEATS = [{ value: 'none', label: '不重复' }, { value: 'daily', label: '每天' }, { value: 'weekly', label: '每周' }, { value: 'monthly', label: '每月' }];
const pad = (value) => String(value).padStart(2, '0');
function today() { const d = new Date(Date.now() + 8 * 3600000); return d.getUTCFullYear() + '-' + pad(d.getUTCMonth() + 1) + '-' + pad(d.getUTCDate()); }
function validDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return false;
  const p = value.split('-').map(Number), d = new Date(Date.UTC(p[0], p[1] - 1, p[2]));
  return d.getUTCFullYear() === p[0] && d.getUTCMonth() === p[1] - 1 && d.getUTCDate() === p[2];
}
function minute(value) { if (!/^\d{2}:\d{2}$/.test(value || '')) return null; const parts = value.split(':').map(Number); return parts[0] < 24 && parts[1] < 60 ? parts[0] * 60 + parts[1] : null; }
function view(row, userId, previous) {
  const when = row.next_date || row.event_date;
  return { ...row, avatar_url: row.assignee_avatar_url, avatar: previous && previous.assignee_avatar_url === row.assignee_avatar_url ? previous.avatar : '',
    assigneeLabel: row.assignee_name ? row.assignee_name + (row.assigned_to === userId ? '（我）' : '') : '未指派',
    dateLabel: when ? when.replace(/-/g, '/') : '待办 · 无日期',
    timeLabel: when ? row.all_day || row.start_minute == null ? '全天' : pad(Math.floor(row.start_minute / 60)) + ':' + pad(row.start_minute % 60) : '',
    repeatLabel: REPEATS.find((r) => r.value === row.repeat)?.label || '',
    bucket: !when ? '待办（无日期）' : row.days_until < 0 ? '已过期' : row.days_until === 0 ? '今天' : row.days_until === 1 ? '明天' : row.days_until <= 7 ? '本周内' : '以后' };
}
async function avatars(ctx, rows, active, received) {
  let next = 0;
  async function worker() { while (active() && next < rows.length) { const row = rows[next++]; if (!row.avatar_url || row.avatar) continue;
    try { const file = await ctx.image(row.avatar_url); if (active() && file) { row.avatar = file; received(); } } catch (e) { /* 保留 emoji。 */ }
  } }
  await Promise.all([worker(), worker(), worker(), worker()]);
}
module.exports = { EMOJIS, REPEATS, today, validDate, minute, view, avatars };
