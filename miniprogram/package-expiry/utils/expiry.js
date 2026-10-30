const KINDS = [
  ['id_card','身份证','🪪'],['passport','护照','📘'],['visa','签证','🛂'],['driver_license','驾照','🚗'],['vehicle_inspection','车辆年检','🔧'],['insurance','保险','🛡️'],['contract','合同','📝'],['membership','会员卡','🎫'],['household','房产/户口','🏠'],['other','其他','📄']
].map(([value,label,emoji]) => ({ value,label,emoji }));
const EMOJIS = ['🪪','📘','🛂','🚗','🔧','🛡️','📝','🎫','🏠','📄','📅','💳','🏥','🎓','🐶','✈️'];
function dateAfter(days = 0) { const d = new Date(Date.now() + 8 * 3600000 + days * 86400000); return d.getUTCFullYear() + '-' + String(d.getUTCMonth()+1).padStart(2,'0') + '-' + String(d.getUTCDate()).padStart(2,'0'); }
function validDate(value) { if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return false; const p=value.split('-').map(Number),d=new Date(Date.UTC(p[0],p[1]-1,p[2])); return d.getUTCFullYear()===p[0] && d.getUTCMonth()===p[1]-1 && d.getUTCDate()===p[2]; }
function kindFor(value) { return KINDS.find((k) => k.value === value) || KINDS[KINDS.length-1]; }
function view(row) { const d = row.days_until, tone = !row.active ? 'paused' : d <= 0 ? 'danger' : d <= 14 ? 'warning' : '';
  return { ...row, kindLabel: kindFor(row.kind).label, dateLabel: row.expire_on.replace(/-/g,'/'), tone,
    dueLabel: !row.active ? '已暂停' : d < 0 ? '已过期 ' + (-d) + ' 天' : d === 0 ? '今天到期' : d === 1 ? '明天到期' : d + ' 天后到期',
    reminderLabel: row.notify_enabled ? row.notify_days_before ? '提前 ' + row.notify_days_before + ' 天提醒' : '到期当天提醒' : '仅过期时提醒一次',
    bucket: !row.active ? '已暂停' : d <= 14 ? '近期需要留意' : '在有效期内' };
}
module.exports = { KINDS, EMOJIS, dateAfter, validDate, kindFor, view };
