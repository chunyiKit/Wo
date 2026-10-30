const EMOJIS = ['📦', '🧻', '🧴', '🧼', '🪥', '🍚', '🥛', '🥚', '🍎', '🍅', '☕', '🛒'];
const MAX_COUNT = 2147483647;
function count(text, label, optional = false) {
  if (optional && String(text).trim() === '') return null;
  const n = String(text).trim() === '' ? 0 : Number(text);
  if (!Number.isInteger(n) || n < 0 || n > MAX_COUNT) throw new Error(label + '请填 0—2147483647 的整数');
  return n;
}
function payload(data, kind) {
  const name = data.name.trim(), note = data.note.trim();
  if (!name || name.length > 64) throw new Error('请输入名称，最多 64 个字');
  if (note.length > 500) throw new Error('备注最多 500 个字');
  const body = { name, emoji: data.emoji, note: note || null };
  if (kind === 'buy') {
    const want = data.wantQty.trim(); if (want.length > 32) throw new Error('想买多少最多 32 个字');
    body.want_qty = want || null;
  } else {
    const unit = data.unit.trim(); if (unit.length > 16) throw new Error('单位最多 16 个字');
    Object.assign(body, { qty: count(data.qty, '现有数量'), unit: unit || null, low_at: count(data.lowAt, '告急阈值', true) });
  }
  return body;
}
function stockView(row) {
  return { ...row, qtyLabel: row.qty + (row.unit ? ' ' + row.unit : ''),
    lowLabel: row.low_at == null ? '未设告急阈值' : '剩余 ≤ ' + row.low_at + (row.unit ? ' ' + row.unit : '') + ' 时告急' };
}
function buyView(row) { return { ...row, source: (row.note || '').startsWith('来自菜谱') ? '食材采买' : '囤货采买' }; }
function openEditor(ctx, kind, id) {
  if (!ctx.active()) return;
  wx.navigateTo({ url: '/package-stock/pages/edit/edit?familyId=' + encodeURIComponent(ctx.familyId) + '&kind=' + kind + (id ? '&id=' + encodeURIComponent(id) : ''),
    fail() { wx.showToast({ title: '打开失败，请重试', icon: 'none' }); } });
}
module.exports = { EMOJIS, MAX_COUNT, count, payload, stockView, buyView, openEditor };
