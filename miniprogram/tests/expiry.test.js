const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime: baseRuntime, reply, plain, flush, input, tap } = require('./migration/runtime');
const listPath='./package-expiry/pages/list/list', editPath='./package-expiry/pages/edit/edit';
const item=(extra={}) => ({ id:'item', name:'护照续期', kind:'passport', emoji:'📘', expire_on:'2026-11-29', days_until:30, note:'准备材料', notify_enabled:true, notify_days_before:30, active:true, ...extra });
const field=(name,value) => ({ ...tap({ field:name }), ...input(value) });
function runtime() { const r=baseRuntime(); r.wx.config={ available:true,template_id:'expiry-template',status:'none' };
  const request=r.wx.request; r.wx.request=(o) => { if(o.url.endsWith('/wechat-subscription') && o.method==='GET') { r.requests.push(o);queueMicrotask(() => r.wx.statusHandler ? r.wx.statusHandler(o) : reply(o,r.wx.config)); } else request.call(r.wx,o); };
  r.wx.handler=(o) => reply(o,[item()]); return r; }
test('到期管家两页分包与新增编辑路由携带家庭，通知跳转具备入口',async()=>{
  const r=runtime(),p=r.page(listPath);await p.onLoad({});p.onCreate();p.onEdit(tap({id:'item'}));
  assert.equal(r.load('./utils/plugin-registry').pageUrlFor('expiry','family'),'/package-expiry/pages/list/list?familyId=family');
  assert.equal(require('../app.json').subpackages.find((p)=>p.name==='expiry').pages.length,2);assert.match(r.navigations[1],/familyId=family&id=item$/);
});
test('按近期、有效期内与暂停分组，正确显示过期、当天与明天状态',async()=>{
  const r=runtime();r.wx.handler=(o)=>reply(o,[-3,0,1,14,15].map((days_until)=>item({id:String(days_until),days_until})).concat(item({id:'paused',active:false,days_until:-30})));
  const p=r.page(listPath);await p.onLoad({});assert.deepEqual(plain(p.data.groups.map((g)=>g.label)),['近期需要留意','在有效期内','已暂停']);
  assert.equal(p.data.activeCount,5);assert.equal(p.data.pausedCount,1);const rows=p.data.groups[0].items;
  assert.equal(rows[0].dueLabel,'已过期 3 天');assert.equal(rows[1].dueLabel,'今天到期');assert.equal(rows[2].dueLabel,'明天到期');assert.equal(rows[3].tone,'warning');assert.equal(p.data.groups[2].items[0].dueLabel,'已暂停');
});
test('首屏错误重试与静默刷新保留旧清单，不回首屏加载',async()=>{
  const r=runtime(),p=r.page(listPath);r.wx.handler=(o)=>o.fail({});await p.onLoad({});assert.ok(p.data.error);r.wx.handler=(o)=>reply(o,[item()]);await p.onRetry();
  const n=r.patches.length;r.wx.handler=(o)=>o.fail({});await p.onShow();assert.ok(p.data.refreshError);assert.equal(p.data.total,1);assert.ok(r.patches.slice(n).every((x)=>x.loading!==true));
});
test('并发刷新仅新结果生效，通知状态失败不遮挡清单',async()=>{
  const r=runtime(),p=r.page(listPath);await p.onLoad({});r.wx.handler=null;const a=p.load(),b=p.load(),requests=r.requests.filter((o)=>o.url.endsWith('/items'));
  reply(requests.at(-1),[item({name:'新护照'})]);await b;reply(requests.at(-2),[]);await a;assert.equal(p.data.groups[0].items[0].name,'新护照');
  r.wx.handler=(o)=>reply(o,[item()]);r.wx.statusHandler=(o)=>o.fail({});await p.load();assert.ok(p.data.subscriptionError);assert.equal(p.data.total,1);
});
test('暂停启用发送幂等显式状态，连点仅写一次，后台刷新失败仍保留结果',async()=>{
  const r=runtime(),p=r.page(listPath);await p.onLoad({});r.wx.handler=(o)=>o.method==='PUT'?reply(o,item({active:o.data.active})):o.fail({});
  const a=p.onToggle(tap({id:'item'}));await p.onToggle(tap({id:'item'}));await a;assert.equal(r.requests.filter((o)=>o.method==='PUT').length,1);assert.equal(p.data.pausedCount,1);assert.ok(p.data.refreshError);
  await p.onToggle(tap({id:'item'}));assert.equal(p.data.activeCount,1);assert.deepEqual(plain(r.requests.filter((o)=>o.method==='PUT').map((o)=>o.data)),[{active:false},{active:true}]);
});
test('新增默认护照、30天提醒和日期范围，与 App 一致',async()=>{
  const r=runtime(),p=r.page(editPath);await p.onLoad({});const util=r.load('./package-expiry/utils/expiry');const year=Number(util.dateAfter().slice(0,4));
  assert.equal(p.data.date,util.dateAfter(30));assert.equal(p.data.kind,'passport');assert.equal(p.data.notifyDaysBefore,30);assert.equal(p.data.dateStart,(year-5)+'-01-01');assert.equal(p.data.dateEnd,(year+30)+'-12-31');
});
test('切换类型跟随默认emoji，自定义图标保持不变，全部十种类型可选',async()=>{
  const r=runtime(),p=r.page(editPath);await p.onLoad({});assert.equal(p.data.kinds.length,10);p.onKind(tap({kind:'vehicle_inspection'}));assert.equal(p.data.emoji,'🔧');
  p.onEmoji(tap({emoji:'✈️'}));p.onKind(tap({kind:'insurance'}));assert.equal(p.data.emoji,'✈️');assert.equal(p.data.kind,'insurance');p.onKind(tap({kind:'invalid'}));assert.equal(p.data.kind,'insurance');
});
test('新增保存完整字段、清理空白，禁止连点重复创建',async()=>{
  const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onInput(field('name','  车辆保险  '));p.onInput(field('note','  办理地点  '));p.onKind(tap({kind:'insurance'}));p.onDate(input('2026-12-31'));p.onLead(input(2));
  r.wx.handler=(o)=>reply(o,item());const a=p.onSave();await p.onSave();await a;const req=r.requests.find((o)=>o.method==='POST');
  assert.deepEqual(plain(req.data),{name:'车辆保险',note:'办理地点',kind:'insurance',emoji:'🛡️',expire_on:'2026-12-31',notify_enabled:true,notify_days_before:15});assert.equal(r.requests.filter((o)=>o.method==='POST').length,1);assert.deepEqual(r.navigations,['back']);
});
test('编辑保留非预设提醒天数和自定义emoji，不覆盖暂停状态，空备注可清除',async()=>{
  const r=runtime();r.wx.handler=(o)=>reply(o,[item({active:false,notify_days_before:365,emoji:'🎓'})]);const p=r.page(editPath);await p.onLoad({id:'item'});
  assert.equal(p.data.notifyDaysBefore,365);assert.equal(p.data.leadOptions.at(-1).value,365);assert.equal(p.data.emoji,'🎓');p.onInput(field('note',''));p.onNotify(input(false));r.wx.handler=(o)=>reply(o,item());await p.onSave();
  const req=r.requests.find((o)=>o.method==='PUT');assert.equal(req.data.note,null);assert.equal(req.data.notify_enabled,false);assert.equal(req.data.notify_days_before,365);assert.equal(Object.hasOwn(req.data,'active'),false);
});
test('名称备注、真实日期与提醒范围校验，保留草稿',async()=>{
  const r=runtime(),p=r.page(editPath);await p.onLoad({});await p.onSave();assert.match(p.data.formError,/名称/);p.onInput(field('name','a'.repeat(41)));await p.onSave();assert.match(p.data.formError,/40/);
  p.onInput(field('name','护照'));p.onInput(field('note','a'.repeat(201)));await p.onSave();assert.match(p.data.formError,/200/);p.onInput(field('note',''));p.setData({date:'2026-02-30'});await p.onSave();assert.match(p.data.formError,/有效/);
  p.onDate(input('2028-02-29'));p.setData({notifyDaysBefore:366});await p.onSave();assert.match(p.data.formError,/365/);assert.equal(p.data.name,'护照');assert.equal(r.requests.filter((o)=>o.method==='POST').length,0);
});
test('编辑加载错误可重试，记录不存在有明确提示',async()=>{
  const r=runtime(),p=r.page(editPath);r.wx.handler=(o)=>o.fail({});await p.onLoad({id:'item'});assert.ok(p.data.error);r.wx.handler=(o)=>reply(o,[]);await p.onRetry();assert.match(p.data.error,/不存在/);
  r.wx.handler=(o)=>reply(o,[item()]);await p.onRetry();assert.equal(p.data.error,'');assert.equal(p.data.name,'护照续期');
});
test('新增结果不明锁定防重复，明确失败保留草稿可重试',async()=>{
  const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onInput(field('name','验收护照'));r.wx.handler=(o)=>o.fail({});await p.onSave();await p.onSave();assert.equal(p.data.uncertain,true);assert.equal(r.requests.filter((o)=>o.method==='POST').length,1);
  const r2=runtime(),p2=r2.page(editPath);await p2.onLoad({});p2.onInput(field('name','验收'));r2.wx.handler=(o)=>reply(o,null,400);await p2.onSave();assert.equal(p2.data.uncertain,false);assert.equal(p2.data.name,'验收');
});
test('删除取消保留记录，确认期间不能保存，404仍能安全返回',async()=>{
  const r=runtime(),p=r.page(editPath);await p.onLoad({id:'item'});let pending=p.onDelete();await p.onSave();r.wx.modal.success({confirm:false});await pending;assert.equal(r.requests.filter((o)=>o.method!=='GET').length,0);
  r.wx.handler=(o)=>reply(o,null,404);pending=p.onDelete();r.wx.modal.success({confirm:true});await pending;assert.deepEqual(r.navigations,['back']);
});
test('订阅使用到期专用模板，登记失败复用授权，再取消',async()=>{
  const r=runtime(),p=r.page(listPath);await p.onLoad({});r.wx.handler=(o)=>o.fail({});const pending=p.onSubscribe();assert.deepEqual(plain(r.wx.subscription.tmplIds),['expiry-template']);r.wx.subscription.success({'expiry-template':'accept'});await pending;assert.equal(p.data.pendingReceipt,true);
  r.wx.handler=(o)=>reply(o,{status:'armed'});await p.onSubscribe();assert.equal(r.wx.subscriptionCalls,1);assert.equal(p.data.canCancel,true);r.wx.handler=(o)=>reply(o,{cancelled:1});await p.onCancelSubscription();assert.equal(p.data.canSubscribe,true);
});
for(const boundary of ['logout','family','unload']) test('列表迟到响应遵守会话边界：'+boundary,async()=>{
  const r=runtime(),p=r.page(listPath);r.wx.handler=null;const pending=p.onLoad({});if(boundary==='logout')r.session.setToken('next');if(boundary==='family')r.app.globalData.family={id:'other'};if(boundary==='unload')p.onUnload();
  const n=r.patches.length;reply(r.requests.find((o)=>o.url.endsWith('/items')),[item()]);await pending;await p.onToggle(tap({id:'item'}));assert.equal(r.patches.length,n);assert.equal(r.requests.filter((o)=>o.method==='PUT').length,0);
});
for(const boundary of ['logout','family','unload']) test('保存迟到响应遵守会话边界：'+boundary,async()=>{
  const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onInput(field('name','验收护照'));r.wx.handler=null;const pending=p.onSave();if(boundary==='logout')r.session.setToken('next');if(boundary==='family')r.app.globalData.family={id:'other'};if(boundary==='unload')p.onUnload();
  const n=r.patches.length;reply(r.requests.find((o)=>o.method==='POST'),item());await pending;assert.equal(r.patches.length,n);assert.equal(r.navigations.length,0);
});
