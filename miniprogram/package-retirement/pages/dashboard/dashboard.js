const {pluginContext}=require('../../../utils/plugin-context');
const {dashboard,record,avatars}=require('../../utils/retirement');
Page({
 data:{loading:true,error:'',refreshError:'',tab:'overview',dash:null,accounts:[],debts:[],depositCount:0,fundCount:0,activeDebtCount:0},
 onLoad(query){this.ctx=pluginContext(query,'retirement');this._loaded=false;this._loadId=0;this._accounts=[];this._debts=[];if(!this.ctx.active()){this.setData({loading:false,error:'当前家庭不可用，请返回首页重试'});return;}return this.load();},
 onShow(){if(this._loaded)return this.load();},onUnload(){this.ctx.close();},
 async onPullDownRefresh(){try{await this.load();}finally{wx.stopPullDownRefresh();}},onRetry(){return this.load();},
 async load(){if(!this.ctx.active())return;const id=++this._loadId;if(!this._loaded)this.setData({loading:true,error:''});
  try{const results=await Promise.all([this.ctx.request('/dashboard'),this.ctx.request('/accounts'),this.ctx.request('/debts')]);const dash=results[0],accounts=results[1],debts=results[2];if(!this.ctx.active() || id!==this._loadId)return;
   const old=new Map(this._accounts.concat(this._debts).map((r)=>[r.id,r]));this._accounts=accounts.map((r)=>record(r,'account',old.get(r.id)));this._debts=debts.map((r)=>record(r,'debt',old.get(r.id)));this._loaded=true;this.setData({loading:false,error:'',refreshError:'',dash:dashboard(dash)});this.render();avatars(this.ctx,this._accounts.concat(this._debts),()=>this.ctx.active() && id===this._loadId,()=>this.render());
  }catch(e){if(this.ctx.active() && id===this._loadId)this.setData(this._loaded?{refreshError:'刷新失败，仍显示已有数据，点击重试'}:{loading:false,error:e.message || '加载失败，请重试'});}},
 render(){const accountMap=new Map(this._accounts.map((r)=>[r.id,r.name]));this.setData({accounts:this._accounts,debts:this._debts.map((r)=>({...r,sourceLabel:r.from_account_id?accountMap.get(r.from_account_id) || '关联账户已不可用':'不关联账户'})),depositCount:this._accounts.filter((r)=>r.kind==='deposit').length,fundCount:this._accounts.filter((r)=>r.kind==='fund').length,activeDebtCount:this._debts.filter((r)=>r.active).length});},
 onTab(e){const tab=e.currentTarget.dataset.tab;if(['overview','accounts','debts'].includes(tab))this.setData({tab});},
 onCreate(){if(this.ctx.active())wx.navigateTo({url:'/package-retirement/pages/edit/edit?familyId='+encodeURIComponent(this.ctx.familyId)+'&kind='+(this.data.tab==='debts'?'debt':'account')});},
 onEdit(e){const {id,kind}=e.currentTarget.dataset;const path='package-retirement/pages/edit/edit';if(this.ctx.active())wx.navigateTo({url:'/'+path+'?familyId='+encodeURIComponent(this.ctx.familyId)+'&kind='+kind+'&id='+encodeURIComponent(id)});},
 onPlan(){this.ctx.open('package-retirement/pages/plan/plan');},onLedger(){this.ctx.open('package-retirement/pages/ledger/ledger');},
});
