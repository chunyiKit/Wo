const EMOJIS = ['🍳', '🍅', '🥗', '🍜', '🍚', '🍲', '🥩', '🐟', '🍤', '🥟', '🍞', '🍰'];
const CATEGORIES = ['早餐', '午餐', '晚餐', '汤羹', '烘焙', '小食'];
const DIFFICULTIES = ['简单', '中等', '有点难'];
const TINTS = ['#fce4d4', '#e8d4a8', '#f0c4b4', '#d6dcc8', '#e8dcc8'];
function view(row) {
  let hash = 0;
  for (const c of row.name || '') hash = (hash * 31 + c.charCodeAt(0)) | 0;
  return Object.assign({}, row, { cover: '', avatar: '', tint: TINTS[Math.abs(hash) % TINTS.length],
    timeLabel: row.minutes > 0 ? row.minutes + ' 分钟' : '未填时长',
    difficultyLabel: DIFFICULTIES[row.difficulty - 1] || DIFFICULTIES[0],
    ingredients: (row.ingredients || []).map((i, index) => ({ ...i, index })),
    steps: (row.steps || []).map((text, index) => ({ text, index })) });
}
function categories(rows) {
  const present = Array.from(new Set(rows.map((r) => r.category).filter(Boolean)));
  return CATEGORIES.filter((c) => present.includes(c)).concat(present.filter((c) => !CATEGORIES.includes(c)));
}
async function pictures(ctx, row) {
  const result = await Promise.all([
    row.cover_url ? ctx.image(row.cover_url).catch(() => '') : '',
    row.creator_avatar_url ? ctx.image(row.creator_avatar_url).catch(() => '') : '',
  ]);
  return { cover: result[0], avatar: result[1] };
}
function payload(data) {
  const name = data.name.trim(), note = data.note.trim();
  if (!name || name.length > 64) throw new Error('请输入菜名，最多 64 个字');
  const minutes = data.minutes.trim() === '' ? 0 : Number(data.minutes);
  const servings = data.servings.trim() === '' ? null : Number(data.servings);
  if (!Number.isInteger(minutes) || minutes < 0 || minutes > 1440) throw new Error('时长请填 0—1440 的整数');
  if (servings !== null && (!Number.isInteger(servings) || servings < 1 || servings > 99)) throw new Error('份量请填 1—99 的整数');
  if (note.length > 500) throw new Error('小贴士最多 500 个字');
  if (data.category.length > 16) throw new Error('分类最多 16 个字');
  const ingredients = data.ingredients.filter((i) => i.name.trim()).map((i) => ({ name: i.name.trim(), amount: i.amount.trim() }));
  if (ingredients.some((i) => i.name.length > 32 || i.amount.length > 32)) throw new Error('食材和用量各最多 32 个字');
  return { name, emoji: data.emoji, category: data.category, minutes, servings, difficulty: data.difficulty,
    note: note || null, ingredients, steps: data.steps.map((s) => s.text.trim()).filter(Boolean) };
}
module.exports = { EMOJIS, CATEGORIES, DIFFICULTIES, view, categories, pictures, payload };
