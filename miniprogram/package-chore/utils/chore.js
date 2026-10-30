const EMOJIS = ['🧹','🧺','🍽️','🗑️','🧽','🛏️','🪴','🐶','🐟','🛒','👕','🚽','🍳','💡','📦','🚗','🧊'];
function view(row, userId, previous) {
  return { ...row, avatar_url: row.assignee_avatar_url, avatar: previous && previous.assignee_avatar_url === row.assignee_avatar_url ? previous.avatar : '',
    assigneeLabel: row.assignee_name ? row.assignee_name + (row.assigned_to === userId ? '（我）' : '') : '未指派' };
}
async function avatars(ctx, rows, active, received) {
  let next = 0;
  async function worker() {
    while (active() && next < rows.length) {
      const row = rows[next++]; if (!row.avatar_url || row.avatar) continue;
      try { const file = await ctx.image(row.avatar_url); if (active() && file) { row.avatar = file; received(); } } catch (e) { /* 保留 emoji。 */ }
    }
  }
  await Promise.all([worker(), worker(), worker(), worker()]);
}
module.exports = { EMOJIS, view, avatars };
