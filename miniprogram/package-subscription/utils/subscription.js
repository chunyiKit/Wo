const EMOJIS = ['💳','📺','🎵','☁️','🎮','📰','🏠','📱','🚗','💡','🌐','🏋️','📚','🍿','🐱','💧'];
const CYCLES = [{ value:'monthly',label:'按月' },{ value:'yearly',label:'按年' }];
function dateAfter(days = 0) { const d = new Date(Date.now() + 8 * 3600000 + days * 86400000); return d.getUTCFullYear() + '-' + String(d.getUTCMonth()+1).padStart(2,'0') + '-' + String(d.getUTCDate()).padStart(2,'0'); }
function validDate(value) { if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return false; const p=value.split('-').map(Number),d=new Date(Date.UTC(p[0],p[1]-1,p[2])); return d.getUTCFullYear()===p[0] && d.getUTCMonth()===p[1]-1 && d.getUTCDate()===p[2]; }
function parseAmount(value) { const text=String(value == null ? '' : value).trim(); if (!/^\d{1,10}(?:\.\d{1,2})?$/.test(text)) return null;
  const [whole,fraction='']=text.split('.'), cents=Number(whole)*100+Number((fraction+'00').slice(0,2));
  if (!Number.isSafeInteger(cents) || cents<=0) return null; return (cents/100).toFixed(2); }
function money(value) { const n=Number(value); if (!Number.isFinite(n)) return '—'; const parts=n.toFixed(2).split('.');return parts[0].replace(/\B(?=(\d{3})+(?!\d))/g,',')+'.'+parts[1]; }
function view(row) { const d=row.days_until;return { ...row, amountLabel:money(row.amount), cycleLabel:row.cycle==='yearly'?'年':'月', dateLabel:row.next_due.replace(/-/g,'/'),
    tone:!row.active?'paused':d<0?'danger':d<=3?'warning':'', bucket:!row.active?'已暂停':d<=3?'近期扣费':'之后的账单',
    dueLabel:!row.active?'已暂停':d<0?'已过期待处理':d===0?'今天扣费':d===1?'明天扣费':d+' 天后扣费',
    reminderLabel:row.notify_enabled ? row.notify_days_before ? '提前 '+row.notify_days_before+' 天通过 Wo App 提醒' : '到期当天通过 Wo App 提醒' : '扣费前提醒已关闭',
    recordLabel:row.auto_record ? '到期自动记账 · '+(row.exclude_from_budget?'不计入预算':'计入月预算') : '自动记账已关闭' }; }
module.exports={EMOJIS,CYCLES,dateAfter,validDate,parseAmount,money,view};
