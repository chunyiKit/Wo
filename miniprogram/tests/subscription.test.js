const test=require('node:test');const assert=require('node:assert/strict');
const {runtime:baseRuntime,reply,plain,flush,input,tap}=require('./migration/runtime');
const listPath='./package-subscription/pages/list/list',editPath='./package-subscription/pages/edit/edit';
const sub=(extra={})=>({id:'sub',name:'视频会员',amount:'30.00',emoji:'📺',cycle:'monthly',next_due:'2026-11-30',days_until:31,note:'家庭共享',notify_enabled:true,notify_days_before:3,auto_record:true,accounting_category:'subscription',exclude_from_budget:false,active:true,...extra});
const cats=()=>[{code:'subscription',label:'软件/订阅',emoji:'💳'},{code:'utilities',label:'水电',emoji:'💡'}];
const field=(name,value)=>({...tap({field:name}),...input(value)});
function runtime(){const r=baseRuntime();r.wx.handler=(o)=>reply(o,o.url.endsWith('/categories')?cats():[sub()]);return r;}
test('注册两页分包，新增编辑路由携带家庭，按用户要求不请求微信订阅',async()=>{
 const r=runtime(),p=r.page(listPath);await p.onLoad({});p.onCreate();p.onEdit(tap({id:'sub'}));assert.equal(require('../app.json').subpackages.find((x)=>x.name==='subscription').pages.length,2);
 assert.equal(r.load('./utils/plugin-registry').pageUrlFor('subscription','family'),'/package-subscription/pages/list/list?familyId=family');assert.match(r.navigations[1],/familyId=family&id=sub$/);assert.ok(r.requests.every((x)=>!x.url.includes('wechat')));assert.equal(r.wx.subscriptionCalls,undefined);
});
test('账单按近期、之后、暂停分组，周期、金额与提醒渠道正确',async()=>{
 const r=runtime();r.wx.handler=(o)=>reply(o,[-1,0,1,3,4].map((days_until)=>sub({id:String(days_until),days_until})).concat([sub({id:'paused',active:false}),sub({id:'yearly',cycle:'yearly',amount:'1234567.89',auto_record:false,notify_enabled:false})]));const p=r.page(listPath);await p.onLoad({});
 assert.deepEqual(plain(p.data.groups.map((x)=>x.label)),['近期扣费','之后的账单','已暂停']);assert.equal(p.data.activeCount,6);assert.equal(p.data.pausedCount,1);assert.equal(p.data.groups[0].items[0].dueLabel,'已过期待处理');assert.equal(p.data.groups[0].items[1].dueLabel,'今天扣费');assert.equal(p.data.groups[0].items[2].dueLabel,'明天扣费');
 const row=p.data.groups[1].items[1];assert.equal(row.amountLabel,'1,234,567.89');assert.equal(row.cycleLabel,'年');assert.equal(row.recordLabel,'自动记账已关闭');assert.match(p.data.groups[0].items[1].reminderLabel,/Wo App/);
});
test('首屏错误可重试，增改后的静默刷新失败仍显示旧账单，不回加载页',async()=>{
 const r=runtime(),p=r.page(listPath);r.wx.handler=(o)=>o.fail({});await p.onLoad({});assert.ok(p.data.error);r.wx.handler=(o)=>reply(o,[sub()]);await p.onRetry();const n=r.patches.length;r.wx.handler=(o)=>o.fail({});await p.onShow();assert.equal(p.data.total,1);assert.ok(p.data.refreshError);assert.ok(r.patches.slice(n).every((x)=>x.loading!==true));
});
test('乱序刷新只接受最新账单',async()=>{
 const r=runtime(),p=r.page(listPath);await p.onLoad({});r.wx.handler=null;const a=p.load(),b=p.load(),gets=r.requests.filter((x)=>x.url.endsWith('/subscriptions'));reply(gets.at(-1),[sub({name:'新订阅'})]);await b;reply(gets.at(-2),[]);await a;assert.equal(p.data.groups[0].items[0].name,'新订阅');
});
test('暂停启用用显式状态幂等写入，连点只提交一次，刷新失败保留新状态',async()=>{
 const r=runtime(),p=r.page(listPath);await p.onLoad({});r.wx.handler=(o)=>o.method==='PUT'?reply(o,sub({active:o.data.active})):o.fail({});const pending=p.onToggle(tap({id:'sub'}));await p.onToggle(tap({id:'sub'}));await pending;assert.equal(p.data.pausedCount,1);assert.ok(p.data.refreshError);assert.equal(r.requests.filter((x)=>x.method==='PUT').length,1);
 await p.onToggle(tap({id:'sub'}));assert.equal(p.data.activeCount,1);assert.deepEqual(plain(r.requests.filter((x)=>x.method==='PUT').map((x)=>x.data)),[{active:false},{active:true}]);
});
test('默认月付、当天、三天提醒、自动记账计预算，与 App 一致',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});const util=r.load('./package-subscription/utils/subscription'),year=Number(util.dateAfter().slice(0,4));assert.equal(p.data.date,util.dateAfter());assert.equal(p.data.cycle,'monthly');assert.equal(p.data.notifyDaysBefore,3);assert.equal(p.data.autoRecord,true);assert.equal(p.data.excludeFromBudget,false);assert.equal(p.data.dateStart,(year-1)+'-01-01');assert.equal(p.data.dateEnd,(year+5)+'-12-31');
});
test('金额按分规范化，拒绝零、负数、科学计数法、精度和范围溢出',()=>{
 const r=runtime(),u=r.load('./package-subscription/utils/subscription');for(const value of ['','0','0.00','-1','1e3','Infinity','NaN','1.001','10000000000','1,000.00'])assert.equal(u.parseAmount(value),null,value);
 assert.equal(u.parseAmount(' 0001.2 '),'1.20');assert.equal(u.parseAmount('0.01'),'0.01');assert.equal(u.parseAmount('9999999999.99'),'9999999999.99');
});
test('新增保存完整周期与记账设置，不通过浮点数发送金额，连点只创建一次',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onInput(field('name','  年度云盘  '));p.onInput(field('amount','0012.3'));p.onInput(field('note','  家庭共享  '));p.onCycle(tap({cycle:'yearly'}));p.onDate(input('2028-02-29'));p.onCategory(input(1));p.onBudget(input(false));p.onLead(input(7));p.onEmoji(tap({emoji:'☁️'}));
 r.wx.handler=(o)=>reply(o,sub());const pending=p.onSave();await p.onSave();await pending;assert.deepEqual(plain(r.requests.find((x)=>x.method==='POST').data),{name:'年度云盘',amount:'12.30',note:'家庭共享',emoji:'☁️',cycle:'yearly',next_due:'2028-02-29',notify_enabled:true,notify_days_before:7,auto_record:true,accounting_category:'utilities',exclude_from_budget:true});assert.equal(r.requests.filter((x)=>x.method==='POST').length,1);assert.deepEqual(r.navigations,['back']);
});
test('编辑保留旧提醒天数、自定义分类和预算设置，不覆盖暂停状态',async()=>{
 const r=runtime();r.wx.handler=(o)=>reply(o,o.url.endsWith('/categories')?cats().concat({code:'custom',label:'房租',emoji:'🏠'}):[sub({active:false,cycle:'yearly',amount:'100.20',notify_days_before:60,accounting_category:'custom',exclude_from_budget:true})]);const p=r.page(editPath);await p.onLoad({id:'sub'});assert.equal(p.data.amount,'100.20');assert.equal(p.data.notifyDaysBefore,60);assert.equal(p.data.leadOptions.at(-1).value,60);assert.match(p.data.categoryLabel,/房租/);
 p.onInput(field('note',''));p.onAutoRecord(input(false));p.onNotify(input(false));r.wx.handler=(o)=>reply(o,sub());await p.onSave();const body=r.requests.find((x)=>x.method==='PUT').data;assert.equal(body.note,null);assert.equal(body.accounting_category,'custom');assert.equal(body.exclude_from_budget,true);assert.equal(body.notify_days_before,60);assert.equal(body.auto_record,false);assert.equal(Object.hasOwn(body,'active'),false);
});
test('分类失败可独立重试不丢草稿，未加载时保留原设置',async()=>{
 const r=runtime();r.wx.handler=(o)=>o.url.endsWith('/categories')?o.fail({}):reply(o,[sub()]);const p=r.page(editPath);await p.onLoad({id:'sub'});p.onInput(field('name','编辑草稿'));assert.ok(p.data.categoriesError);r.wx.handler=(o)=>reply(o,cats());await p.onRetryCategories();assert.equal(p.data.name,'编辑草稿');assert.equal(p.data.categoriesError,'');assert.equal(p.data.accountingCategory,'subscription');
});
test('迟到的分类加载不会覆盖正在编辑的表单和已选择分类',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});r.wx.handler=null;const pending=p.loadCategories();p.onInput(field('amount','66.88'));p.onCategory(input(1));reply(r.requests.at(-1),cats());await pending;assert.equal(p.data.amount,'66.88');assert.equal(p.data.accountingCategory,'utilities');
});
test('原分类已不可用时阻止保存，重新选择有效分类恢复',async()=>{
 const r=runtime();r.wx.handler=(o)=>reply(o,o.url.endsWith('/categories')?cats():[sub({accounting_category:'gone'})]);const p=r.page(editPath);await p.onLoad({id:'sub'});assert.equal(p.data.categoryUnavailable,true);await p.onSave();assert.match(p.data.formError,/分类/);p.onCategory(input(0));assert.equal(p.data.categoryUnavailable,false);
});
test('新增分类校验、去重，创建成功后自动选中并保留账单草稿',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onInput(field('name','宽带'));p.onOpenCategory();p.onCategoryInput(field('categoryName','软件/订阅'));await p.onSaveCategory();assert.match(p.data.categoryError,/已存在/);p.onCategoryInput(field('categoryName','  通讯  '));p.onCategoryInput(field('categoryEmoji','🌐'));
 r.wx.handler=(o)=>reply(o,{code:'custom-1',label:'通讯',emoji:'🌐'});const pending=p.onSaveCategory();await p.onSaveCategory();await pending;assert.equal(p.data.accountingCategory,'custom-1');assert.equal(p.data.name,'宽带');assert.equal(p.data.categoryOpen,false);assert.deepEqual(plain(r.requests.find((x)=>x.method==='POST').data),{label:'通讯',emoji:'🌐'});assert.match(r.requests.find((x)=>x.method==='POST').url,/plugins\/accounting\/categories$/);
});
test('分类创建结果不明不盲目重复，刷新核对成功后选中已有结果',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onOpenCategory();p.onCategoryInput(field('categoryName','通讯'));p.onCategoryInput(field('categoryEmoji','🌐'));r.wx.handler=(o)=>o.fail({});await p.onSaveCategory();await p.onSaveCategory();assert.equal(p.data.categoryUncertain,true);assert.equal(r.requests.filter((x)=>x.method==='POST').length,1);
 r.wx.handler=(o)=>reply(o,cats().concat({code:'custom',label:'通讯',emoji:'🌐'}));await p.onRetryCategories();assert.equal(p.data.categoryOpen,false);assert.equal(p.data.accountingCategory,'custom');assert.equal(p.data.categoryUncertain,false);
});
test('关闭自动记账会关闭新增分类面板，不将主表单留在不可保存状态',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onOpenCategory();p.onAutoRecord(input(false));assert.equal(p.data.categoryOpen,false);assert.equal(p.data.autoRecord,false);assert.equal(p.data.accountingCategory,'subscription');
});
test('表单名称备注日期、金额和提醒天数校验，不丢输入',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});await p.onSave();assert.match(p.data.formError,/名称/);p.onInput(field('name','验收'));p.onInput(field('amount','0'));await p.onSave();assert.match(p.data.formError,/金额/);p.onInput(field('amount','1.23'));p.onInput(field('note','a'.repeat(201)));await p.onSave();assert.match(p.data.formError,/200/);p.onInput(field('note',''));p.setData({date:'2026-02-30'});await p.onSave();assert.match(p.data.formError,/日期/);p.onDate(input('2028-02-29'));p.setData({notifyDaysBefore:61});await p.onSave();assert.match(p.data.formError,/60/);assert.equal(p.data.name,'验收');
});
test('首屏加载失败及记录消失可重试',async()=>{
 const r=runtime(),p=r.page(editPath);r.wx.handler=(o)=>o.url.endsWith('/categories')?reply(o,cats()):o.fail({});await p.onLoad({id:'sub'});assert.ok(p.data.error);r.wx.handler=(o)=>reply(o,[]);await p.onRetry();assert.match(p.data.error,/不存在/);r.wx.handler=(o)=>reply(o,[sub()]);await p.onRetry();assert.equal(p.data.error,'');
});
test('新增保存结果不明锁定防重，明确失败可重试',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onInput(field('name','验收'));p.onInput(field('amount','1'));r.wx.handler=(o)=>o.fail({});await p.onSave();await p.onSave();assert.equal(p.data.uncertain,true);assert.equal(r.requests.filter((x)=>x.method==='POST').length,1);
 const r2=runtime(),p2=r2.page(editPath);await p2.onLoad({});p2.onInput(field('name','验收'));p2.onInput(field('amount','1'));r2.wx.handler=(o)=>reply(o,null,400);await p2.onSave();assert.equal(p2.data.uncertain,false);assert.equal(p2.data.name,'验收');
});
test('删除确认期间不能保存，取消保留记录，404 可返回',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({id:'sub'});let pending=p.onDelete();await p.onSave();r.wx.modal.success({confirm:false});await pending;assert.equal(r.requests.filter((x)=>x.method!=='GET').length,0);r.wx.handler=(o)=>reply(o,null,404);pending=p.onDelete();r.wx.modal.success({confirm:true});await pending;assert.deepEqual(r.navigations,['back']);
});
for(const boundary of ['logout','family','unload'])test('清单迟到响应遵守会话边界：'+boundary,async()=>{
 const r=runtime(),p=r.page(listPath);r.wx.handler=null;const pending=p.onLoad({});if(boundary==='logout')r.session.setToken('new');if(boundary==='family')r.app.globalData.family={id:'other'};if(boundary==='unload')p.onUnload();const n=r.patches.length;reply(r.requests[0],[sub()]);await pending;await p.onToggle(tap({id:'sub'}));assert.equal(r.patches.length,n);assert.equal(r.requests.filter((x)=>x.method==='PUT').length,0);
});
for(const boundary of ['logout','family','unload'])test('保存迟到响应遵守会话边界：'+boundary,async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onInput(field('name','验收'));p.onInput(field('amount','1'));r.wx.handler=null;const pending=p.onSave();if(boundary==='logout')r.session.setToken('new');if(boundary==='family')r.app.globalData.family={id:'other'};if(boundary==='unload')p.onUnload();const n=r.patches.length;reply(r.requests.find((x)=>x.method==='POST'),sub());await pending;assert.equal(r.patches.length,n);assert.equal(r.navigations.length,0);
});
test('离页后的分类创建结果不得更新页面或家庭',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({});p.onOpenCategory();p.onCategoryInput(field('categoryName','通讯'));r.wx.handler=null;const pending=p.onSaveCategory();p.onUnload();const n=r.patches.length;reply(r.requests.find((x)=>x.method==='POST'),{code:'custom',label:'通讯',emoji:'💳'});await pending;assert.equal(r.patches.length,n);
});
