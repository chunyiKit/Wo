const test=require('node:test');const assert=require('node:assert/strict');const {runtime:baseRuntime,reply,plain,flush,input,tap}=require('./migration/runtime');
const mainPath='./package-retirement/pages/dashboard/dashboard',editPath='./package-retirement/pages/edit/edit',planPath='./package-retirement/pages/plan/plan',ledgerPath='./package-retirement/pages/ledger/ledger';
const acct=(extra={})=>({id:'acc',name:'存款账户',kind:'deposit',emoji:'🏦',balance:'1000.00',monthly_income:'10.00',income_day:10,creator_name:'家人',creator_emoji:'🐱',creator_avatar_url:'/api/v1/families/family/members/user/avatar?v=1',...extra});
const debt=(extra={})=>({id:'debt',name:'房贷',kind:'mortgage',emoji:'🏠',balance:'100.00',monthly_payment:'1.00',payment_day:5,active:true,from_account_id:'acc',creator_name:'家人',creator_emoji:'🐱',creator_avatar_url:acct().creator_avatar_url,...extra});
const plan=(extra={})=>({retire_date:null,savings_goal:null,goal_basis:'net_worth',surplus_basis:'income_debt_expense',...extra});
const dash=(extra={})=>({total_deposit:'1000.00',total_fund:'0.00',total_assets:'1000.00',total_debt:'100.00',net_worth:'900.00',current:'900.00',monthly_income:'10.00',monthly_debt:'1.00',monthly_expense:'2.00',monthly_surplus:'7.00',retire_date:null,savings_goal:null,goal_basis:'net_worth',surplus_basis:'income_debt_expense',days_to_retire:null,months_to_retire:null,goal_reached:false,remaining:null,months_to_goal:null,required_monthly:null,monthly_gap:null,accounting_installed:true,...extra});
const entry=(extra={})=>({id:'entry',kind:'income',amount:'10.00',note:'月收入',period:'2026-10',created_at:'2026-10-30T16:05:00Z',...extra});
const field=(name,value)=>({...tap({field:name}),...input(value)});
function runtime(){const r=baseRuntime();r.wx.downloads=[];r.wx.downloadFile=(o)=>{r.wx.downloads.push(o);queueMicrotask(()=>o.success({statusCode:200,tempFilePath:'/tmp/avatar.jpg'}));};r.wx.handler=(o)=>reply(o,o.url.endsWith('/accounts')?[acct()]:o.url.endsWith('/debts')?[debt()]:o.url.endsWith('/dashboard')?dash():o.url.endsWith('/plan')?plan():[entry()]);return r;}
test('四页分包及总览、资产、负债、计划和流水路由都携带正确家庭',async()=>{
 const r=runtime(),p=r.page(mainPath);await p.onLoad({});p.onTab(tap({tab:'accounts'}));p.onCreate();p.onTab(tap({tab:'debts'}));p.onCreate();p.onEdit(tap({id:'debt',kind:'debt'}));p.onPlan();p.onLedger();
 assert.equal(require('../app.json').subpackages.find((x)=>x.name==='retirement').pages.length,4);assert.match(r.navigations[0],/familyId=family&kind=account$/);assert.match(r.navigations[1],/familyId=family&kind=debt$/);assert.match(r.navigations[2],/kind=debt&id=debt$/);assert.match(r.navigations[3],/plan\/plan\?familyId=family$/);assert.match(r.navigations[4],/ledger\/ledger\?familyId=family$/);assert.ok(r.requests.every((x)=>!x.url.includes('wechat')));
});
test('总览使用后端预测与口径，盈余红、缺口绿，未设置计划有明确状态',()=>{
 const r=runtime(),u=r.load('./package-retirement/utils/retirement');let d=u.dashboard(dash());assert.equal(d.countdown,'未设退休日期');assert.equal(d.hasGoal,false);
 d=u.dashboard(dash({retire_date:'2030-01-01',days_to_retire:1000,months_to_retire:39,savings_goal:'1000',monthly_gap:'-2.50',months_to_goal:18}));assert.equal(d.countdown,'还有 3 年 3 个月');assert.equal(d.reachLabel,'按当前每月结余，还需 1 年 6 个月 达标');assert.equal(d.progress,90);assert.equal(d.gapTone,'shortfall');assert.equal(d.gapAmount,'−¥2.50');
 assert.equal(u.dashboard(dash({savings_goal:'1000',monthly_gap:'1'})).gapTone,'surplus');assert.equal(u.dashboard(dash({savings_goal:'1',current:'100'})).percent,999);assert.equal(u.dashboard(dash({savings_goal:'1',current:'-1'})).progress,0);assert.equal(u.dashboard(dash({retire_date:'2020-01-01',days_to_retire:-2})).countdown,'🎉 可以退休啦');
});
test('资产负债展示真实记录人头像且鉴权去重，关联账户名称正确',async()=>{
 const r=runtime(),p=r.page(mainPath);await p.onLoad({});await flush();assert.equal(p.data.accounts[0].avatar,'/tmp/avatar.jpg');assert.equal(p.data.debts[0].avatar,'/tmp/avatar.jpg');assert.equal(r.wx.downloads.length,1);assert.equal(r.wx.downloads[0].header.Authorization,'Bearer test-session');assert.equal(p.data.debts[0].sourceLabel,'存款账户');assert.equal(p.data.depositCount,1);assert.equal(p.data.activeDebtCount,1);
});
test('首屏失败重试与静默刷新保持原页面和所选标签，乱序响应不回退',async()=>{
 const r=runtime(),p=r.page(mainPath);r.wx.handler=(o)=>o.fail({});await p.onLoad({});assert.ok(p.data.error);r.wx.handler=(o)=>reply(o,o.url.endsWith('/accounts')?[acct()]:o.url.endsWith('/debts')?[debt()]:dash());await p.onRetry();p.onTab(tap({tab:'accounts'}));const n=r.patches.length;r.wx.handler=(o)=>o.fail({});await p.onShow();assert.equal(p.data.tab,'accounts');assert.ok(p.data.refreshError);assert.equal(p.data.accounts.length,1);assert.ok(r.patches.slice(n).every((x)=>x.loading!==true));
 r.wx.handler=null;const a=p.load(),b=p.load(),gets=r.requests.slice(-6);for(const o of gets.slice(3))reply(o,o.url.endsWith('/accounts')?[acct({name:'新账户'})]:o.url.endsWith('/debts')?[]:dash());await b;for(const o of gets.slice(0,3))reply(o,o.url.endsWith('/dashboard')?dash():[]);await a;assert.equal(p.data.accounts[0].name,'新账户');
});
test('金额精确格式化与校验覆盖负余额、零、空值和 12 位整数上限',()=>{
 const r=runtime(),u=r.load('./package-retirement/utils/retirement');assert.equal(u.parseMoney(''),'0.00');assert.equal(u.parseMoney('-0.01',true),'-0.01');assert.equal(u.parseMoney('-1'),null);assert.equal(u.parseMoney('999999999999.99'),'999999999999.99');for(const x of ['1e3','NaN','Infinity','1.001','1000000000000'])assert.equal(u.parseMoney(x),null);
 assert.equal(u.yuan('999999999999.99'),'¥999,999,999,999.99');assert.equal(u.yuan('-0.01'),'−¥0.01');assert.equal(u.yuan('1.20',true),'+¥1.20');
});
test('新增账户默认入账日与类型正确，空收入按零、负余额保留，连点仅保存一次',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({kind:'account'});assert.equal(p.data.day,10);p.onInput(field('name','  公积金验收  '));p.onInput(field('balance','-1.2'));p.onKind(tap({kind:'fund'}));p.onDay(input(27));r.wx.handler=(o)=>reply(o,acct());const pending=p.onSave();await p.onSave();await pending;assert.deepEqual(plain(r.requests.find((x)=>x.method==='POST').data),{name:'公积金验收',kind:'fund',emoji:'🏛️',balance:'-1.20',monthly_income:'0.00',income_day:28});assert.equal(r.requests.filter((x)=>x.method==='POST').length,1);assert.deepEqual(r.navigations,['back']);
});
test('新增负债保留来源、暂停开关、扣款日及月供，类型图标联动',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({kind:'debt'});assert.equal(p.data.day,5);p.onInput(field('name','车贷验收'));p.onInput(field('balance','100'));p.onInput(field('payment','1.23'));p.onKind(tap({kind:'car'}));p.onSource(input(1));p.onActive(input(false));r.wx.handler=(o)=>reply(o,debt());await p.onSave();assert.deepEqual(plain(r.requests.find((x)=>x.method==='POST').data),{name:'车贷验收',kind:'car',emoji:'🚗',balance:'100.00',monthly_payment:'1.23',payment_day:5,from_account_id:'acc',active:false});
});
test('关联账户请求失败保留原设置和草稿，不静默解除，重试后可保存',async()=>{
 const r=runtime();r.wx.handler=(o)=>o.url.endsWith('/accounts')?o.fail({}):reply(o,[debt()]);const p=r.page(editPath);await p.onLoad({kind:'debt',id:'debt'});p.onInput(field('name','负债草稿'));await p.onSave();assert.equal(p.data.fromId,'acc');assert.match(p.data.formError,/关联账户/);r.wx.handler=(o)=>reply(o,[acct()]);await p.onRetrySources();assert.equal(p.data.name,'负债草稿');assert.equal(p.data.sourceUnavailable,false);assert.equal(p.data.sourceLabel,'🏦 存款账户');
});
test('来源已不存在时需明确重选或解除，解除后可保存，不复用其他家庭账户',async()=>{
 const r=runtime();r.wx.handler=(o)=>reply(o,o.url.endsWith('/accounts')?[]:[debt()]);const p=r.page(editPath);await p.onLoad({kind:'debt',id:'debt'});assert.equal(p.data.sourceUnavailable,true);await p.onSave();assert.match(p.data.formError,/关联账户/);p.onClearSource();assert.equal(p.data.fromId,null);assert.equal(p.data.sourceUnavailable,false);r.wx.handler=(o)=>reply(o,debt());await p.onSave();assert.equal(r.requests.find((x)=>x.method==='PUT').data.from_account_id,null);
});
test('编辑读取账户余额和收入，负债读取启用状态，保存不创建新记录',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({kind:'account',id:'acc'});assert.equal(p.data.balance,'1000.00');assert.equal(p.data.income,'10.00');p.onInput(field('income','20'));r.wx.handler=(o)=>reply(o,acct());await p.onSave();assert.equal(r.requests.find((x)=>x.method==='PUT').data.monthly_income,'20.00');assert.equal(r.requests.filter((x)=>x.method==='POST').length,0);
});
test('编辑加载错误可重试，记录消失有明确提示',async()=>{
 const r=runtime(),p=r.page(editPath);r.wx.handler=(o)=>o.fail({});await p.onLoad({kind:'account',id:'acc'});assert.ok(p.data.error);r.wx.handler=(o)=>reply(o,[]);await p.onRetry();assert.match(p.data.error,/不存在/);r.wx.handler=(o)=>reply(o,[acct()]);await p.onRetry();assert.equal(p.data.error,'');
});
test('校验名称、负债负金额与月供精度、日期日范围，不丢草稿',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({kind:'debt'});await p.onSave();assert.match(p.data.formError,/名称/);p.onInput(field('name','验收'));p.onInput(field('balance','-1'));await p.onSave();assert.match(p.data.formError,/金额/);p.onInput(field('balance','1'));p.onInput(field('payment','0.001'));await p.onSave();assert.match(p.data.formError,/金额/);p.onInput(field('payment','0.01'));p.setData({day:29});await p.onSave();assert.match(p.data.formError,/28/);assert.equal(p.data.name,'验收');
});
test('新建结果不明锁定避免重复，删除确认可取消且 404 安全返回',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({kind:'account'});p.onInput(field('name','验收'));r.wx.handler=(o)=>o.fail({});await p.onSave();await p.onSave();assert.equal(p.data.uncertain,true);assert.equal(r.requests.filter((x)=>x.method==='POST').length,1);
 const r2=runtime(),p2=r2.page(editPath);await p2.onLoad({kind:'account',id:'acc'});let pending=p2.onDelete();await p2.onSave();r2.wx.modal.success({confirm:false});await pending;assert.equal(r2.requests.filter((x)=>x.method!=='GET').length,0);r2.wx.handler=(o)=>reply(o,null,404);pending=p2.onDelete();r2.wx.modal.success({confirm:true});await pending;assert.deepEqual(r2.navigations,['back']);
});
test('退休计划读取服务端设置，明确清空日期和目标，保留两个计算口径',async()=>{
 const r=runtime();r.wx.handler=(o)=>reply(o,plan({retire_date:'2036-01-01',savings_goal:'1000000'}));const p=r.page(planPath);await p.onLoad({});assert.equal(p.data.date,'2036-01-01');assert.equal(p.data.goal,'1000000');p.onClearDate();p.onGoal(input(''));p.onBasis(tap({field:'goalBasis',value:'deposit_only'}));p.onBasis(tap({field:'surplusBasis',value:'income_only'}));r.wx.handler=(o)=>reply(o,plan());await p.onSave();assert.deepEqual(plain(r.requests.find((x)=>x.method==='PUT').data),{retire_date:null,savings_goal:null,goal_basis:'deposit_only',surplus_basis:'income_only'});
});
test('计划金额日期校验，保存失败保留草稿，幂等 PUT 可重试',async()=>{
 const r=runtime(),p=r.page(planPath);await p.onLoad({});p.onGoal(input('1.001'));await p.onSave();assert.match(p.data.formError,/目标/);p.onGoal(input('100'));p.setData({date:'2026-02-30'});await p.onSave();assert.match(p.data.formError,/日期/);p.onDate(input('2036-01-01'));r.wx.handler=(o)=>o.fail({});await p.onSave();assert.equal(p.data.goal,'100');assert.equal(p.data.saving,false);r.wx.handler=(o)=>reply(o,plan());await p.onSave();assert.equal(r.navigations[0],'back');
});
test('计划首屏错误可重试，日期范围和默认未来日期有效',async()=>{
 const r=runtime(),p=r.page(planPath);r.wx.handler=(o)=>o.fail({});await p.onLoad({});assert.ok(p.data.error);r.wx.handler=(o)=>reply(o,plan());await p.onRetry();assert.equal(p.data.error,'');const u=r.load('./package-retirement/utils/retirement');assert.equal(u.validDate(p.data.datePick),true);const y=Number(u.dateAfter().slice(0,4));assert.equal(p.data.dateEnd,(y+70)+'-12-31');
});
test('流水三种类型、零金额和北京时间日期展示正确，仅请求最近 100 条',async()=>{
 const r=runtime();r.wx.handler=(o)=>reply(o,[entry(),entry({id:'debt',kind:'debt_payment',amount:'1'}),entry({id:'settle',kind:'expense_settle',amount:'0'})]);const p=r.page(ledgerPath);await p.onLoad({});assert.equal(p.data.items[0].amountLabel,'+¥10');assert.equal(p.data.items[0].timeLabel,'2026/10/31 00:05');assert.equal(p.data.items[1].amountLabel,'−¥1');assert.equal(p.data.items[2].amountLabel,'—');assert.equal(p.data.items[2].kindLabel,'支出结算');assert.match(r.requests[0].url,/ledger\?limit=100$/);
});
test('流水首屏失败重试，静默刷新失败保留原流水',async()=>{
 const r=runtime(),p=r.page(ledgerPath);r.wx.handler=(o)=>o.fail({});await p.onLoad({});assert.ok(p.data.error);r.wx.handler=(o)=>reply(o,[entry()]);await p.onRetry();const n=r.patches.length;r.wx.handler=(o)=>o.fail({});await p.onShow();assert.equal(p.data.items.length,1);assert.ok(p.data.refreshError);assert.ok(r.patches.slice(n).every((x)=>x.loading!==true));
});
for(const boundary of ['logout','family','unload'])test('总览与头像迟到响应遵守会话边界：'+boundary,async()=>{
 const r=runtime(),p=r.page(mainPath);r.wx.handler=null;const pending=p.onLoad({});if(boundary==='logout')r.session.setToken('next');if(boundary==='family')r.app.globalData.family={id:'other'};if(boundary==='unload')p.onUnload();const n=r.patches.length;for(const o of r.requests)reply(o,o.url.endsWith('/dashboard')?dash():o.url.endsWith('/accounts')?[acct()]:[debt()]);await pending;assert.equal(r.patches.length,n);assert.equal(r.wx.downloads.length,0);
});
for(const path of [editPath,planPath])test('保存后换号或离页不会导航或更新新页面：'+path,async()=>{
 const r=runtime(),p=r.page(path);await p.onLoad({kind:'account'});if(path===editPath)p.onInput(field('name','验收'));else p.onGoal(input('100'));r.wx.handler=null;const pending=p.onSave();r.session.setToken('next');p.onUnload();const n=r.patches.length;reply(r.requests.find((x)=>x.method!=='GET'),{});await pending;assert.equal(r.patches.length,n);assert.equal(r.navigations.length,0);
});
test('迟到来源列表不能解除原关联，乱序来源只保留最新结果',async()=>{
 const r=runtime(),p=r.page(editPath);await p.onLoad({kind:'debt',id:'debt'});r.wx.handler=null;const a=p.loadSources(),b=p.loadSources();const gets=r.requests.slice(-2);reply(gets[1],[acct({name:'新账户'})]);await b;reply(gets[0],[]);await a;assert.equal(p.data.fromId,'acc');assert.equal(p.data.sourceLabel,'🏦 新账户');assert.equal(p.data.sourceUnavailable,false);
});
