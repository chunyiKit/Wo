const EMOJIS = ['💞', '💍', '🎂', '👶', '🏠', '🐱', '🐶', '✈️', '🎓', '🌹', '🎉', '🌙'];
const REMINDER_DAYS = [0, 1, 3, 7];
function today() {
  const d = new Date();
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}
function validDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '') || value < '1900-01-01' || value > '2100-12-31') return false;
  const [y, m, d] = value.split('-').map(Number);
  const date = new Date(y, m - 1, d);
  return date.getFullYear() === y && date.getMonth() === m - 1 && date.getDate() === d;
}
function dateLabel(date) {
  return validDate(date) ? date.replace(/-/g, '.') : date;
}
function listView(items, config, receipts = {}) {
  // 农历与周年倒数完全采用服务端结果，与 App 保持同一口径。
  return items.slice().sort((a, b) => a.days_until - b.days_until).map((item) => {
    const sub = config && (config.subscriptions || []).find((s) => s.anniversary_id === item.id);
    const status = sub && sub.status || 'none';
    const labels = {
      armed: '已订阅本次微信提醒', sending: '正在发送本次提醒',
      sent: '本次提醒已发送', needs_authorization: '微信授权已用完或已关闭，请重新订阅',
      uncertain: '发送结果未确认，请先查看微信服务通知', failed: '本次发送失败，可重新订阅',
      cancelled: '已取消本次微信提醒', expired: '本次提醒已过期',
    };
    return Object.assign({}, item, {
    dateLabel: dateLabel(item.event_date) + (item.is_lunar ? ' · 农历' : ''),
    countdown: item.days_until === 0 ? '就是今天 🎉' : `还有 ${item.days_until} 天`,
    reminderLabel: item.notify_days_before === 0 ? '当天提醒' : `提前 ${item.notify_days_before} 天提醒`,
    occurrence: sub && sub.occurrence_date || '',
    subscriptionLabel: labels[status] || '微信需单独订阅，仅通知你一次',
    canSubscribe: !!(config && config.available && sub && !['armed', 'sending', 'sent'].includes(status)),
    canCancel: ['armed', 'sending'].includes(status),
    subscriptionAction: receipts[item.id] ? '重试登记' : '订阅本次微信提醒',
  }); });
}
module.exports = { EMOJIS, REMINDER_DAYS, today, validDate, dateLabel, listView };
