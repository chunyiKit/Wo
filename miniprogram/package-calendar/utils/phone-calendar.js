const { validDate, minute } = require('./calendar');
function unavailable(form) {
  if (!form.date) return '先设置日期后，可存入手机日历';
  if (form.repeat === 'monthly' && Number(form.date.slice(8)) > 28) return '微信不支持导出每月 29～31 日的重复事件，家历内重复和微信提醒仍可使用';
  const method = form.repeat === 'none' ? 'addPhoneCalendar' : 'addPhoneRepeatCalendar';
  return typeof wx[method] === 'function' ? '' : '当前微信版本暂不支持存入手机日历';
}
function exportCalendar(form) {
  const reason = unavailable(form); if (reason) return Promise.reject(new Error(reason));
  if (!validDate(form.date)) return Promise.reject(new Error('日程日期无效'));
  const p = form.date.split('-').map(Number), startMinute = form.allDay ? 0 : minute(form.time);
  if (startMinute == null) return Promise.reject(new Error('请选择有效时间'));
  const start = new Date(p[0], p[1] - 1, p[2], Math.floor(startMinute / 60), startMinute % 60);
  const end = form.allDay ? new Date(p[0], p[1] - 1, p[2] + 1) : new Date(start.getTime() + 3600000);
  const options = { title: form.title, description: form.note || '', startTime: Math.floor(start.getTime() / 1000), endTime: String(Math.floor(end.getTime() / 1000)), allDay: form.allDay };
  if (form.repeat !== 'none') options.repeatInterval = { daily: 'day', weekly: 'week', monthly: 'month' }[form.repeat];
  const method = form.repeat === 'none' ? 'addPhoneCalendar' : 'addPhoneRepeatCalendar';
  return new Promise((resolve, reject) => wx[method]({ ...options, success: resolve, fail(e) {
    const denied = /auth deny|auth denied|authorize|permission/i.test(e.errMsg || '');
    const error = new Error(denied ? '需要日历权限，请允许后重试' : /cancel/.test(e.errMsg || '') ? '已取消存入手机日历' : '存入手机日历失败，请稍后重试'); error.denied = denied; reject(error);
  } }));
}
module.exports = { unavailable, exportCalendar };
