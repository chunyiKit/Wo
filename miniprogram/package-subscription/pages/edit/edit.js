const { pluginContext, confirm, returnTo } = require('../../../utils/plugin-context');
const { EMOJIS, CYCLES, dateAfter, validDate, parseAmount } = require('../../utils/subscription');
Page({
  data: { loading:true,error:'',editing:false,name:'',amount:'',note:'',emoji:'💳',emojis:EMOJIS,cycles:CYCLES,cycle:'monthly',date:'',dateLabel:'',dateStart:'',dateEnd:'',
    autoRecord:true,accountingCategory:'subscription',excludeFromBudget:false,categories:[],categoriesLoading:true,categoriesError:'',categoryLabel:'软件/订阅',categoryIndex:0,categoryUnavailable:false,
    categoryOpen:false,categoryName:'',categoryEmoji:'💳',categoryError:'',categorySaving:false,categoryUncertain:false,
    notifyEnabled:true,notifyDaysBefore:3,leadOptions:[],leadIndex:3,saving:false,deleting:false,uncertain:false,formError:'' },
  onLoad(query) { this.ctx=pluginContext(query,'subscription');this.accounting=pluginContext({familyId:this.ctx.familyId},'accounting');this.id=query && query.id || '';this._ready=false;this._done=false;this._loadId=0;this._categoryLoadId=0;this._categories=null;
    const year=Number(dateAfter().slice(0,4));this.setData({editing:!!this.id,date:dateAfter(),dateStart:(year-1)+'-01-01',dateEnd:(year+5)+'-12-31'});this.updateDerived();
    wx.setNavigationBarTitle({title:this.id?'编辑订阅':'加一笔订阅'});
    if(!this.ctx.active()){this.setData({loading:false,categoriesLoading:false,error:'当前家庭不可用，请返回首页重试'});return;}return Promise.all([this.load(),this.loadCategories()]); },
  onUnload(){this.ctx.close();this.accounting.close();},
  busy(){return this.data.saving || this.data.deleting || this.data.uncertain || this.data.categorySaving || this._done;},
  async load(){if(!this.ctx.active() || this.busy())return;const id=++this._loadId;this.setData({loading:true,error:''});
    try{if(this.id){const rows=await this.ctx.request('/subscriptions');if(!this.ctx.active() || id!==this._loadId)return;const row=rows.find((r)=>r.id===this.id);if(!row)throw new Error('这笔订阅已不存在，请返回清单刷新');
        this.setData({name:row.name,amount:String(row.amount),note:row.note || '',emoji:row.emoji,cycle:row.cycle,date:row.next_due,notifyEnabled:row.notify_enabled,notifyDaysBefore:row.notify_days_before,autoRecord:row.auto_record,accountingCategory:row.accounting_category,excludeFromBudget:row.exclude_from_budget});}
      this._ready=true;this.setData({loading:false});this.updateDerived();
    }catch(e){if(this.ctx.active() && id===this._loadId)this.setData({loading:false,error:e.message || '加载失败，请重试'});}},
  async loadCategories(){if(!this.ctx.active() || this.busy())return;const id=++this._categoryLoadId;this.setData({categoriesLoading:true,categoriesError:''});
    try{const rows=await this.accounting.request('/categories');if(!this.ctx.active() || id!==this._categoryLoadId || this._done)return;this._categories=rows;this.setData({categories:rows,categoriesLoading:false});
      const pending=this._pendingCategory && rows.find((r)=>r.label===this._pendingCategory.label && r.emoji===this._pendingCategory.emoji);
      if(pending){this._pendingCategory=null;this.setData({accountingCategory:pending.code,categoryOpen:false,categoryUncertain:false,categoryError:''});}
      this.updateDerived();
    }catch(e){if(this.ctx.active() && id===this._categoryLoadId)this.setData({categoriesLoading:false,categoriesError:'分类加载失败，已保留当前设置，可点击重试'});}},
  updateDerived(){const values=Array.from({length:15},(_,i)=>i);if(!values.includes(this.data.notifyDaysBefore))values.push(this.data.notifyDaysBefore);values.sort((a,b)=>a-b);
    const options=values.map((value)=>({value,label:value?'提前 '+value+' 天':'当天'})),selected=(this._categories || []).find((r)=>r.code===this.data.accountingCategory);
    this.setData({dateLabel:this.data.date.replace(/-/g,'/'),leadOptions:options,leadIndex:options.findIndex((r)=>r.value===this.data.notifyDaysBefore),categoryLabel:selected?selected.emoji+' '+selected.label:this.data.accountingCategory==='subscription'?'💳 软件/订阅':this.data.accountingCategory,
      categoryIndex:Math.max(0,(this._categories || []).findIndex((r)=>r.code===this.data.accountingCategory)),categoryUnavailable:!!this._categories && !selected});},
  onRetry(){return this.load();},onRetryCategories(){return this.loadCategories();},
  onInput(e){const field=e.currentTarget.dataset.field;if(!this.busy() && ['name','amount','note'].includes(field))this.setData({[field]:e.detail.value,formError:''});},
  onEmoji(e){if(!this.busy() && EMOJIS.includes(e.currentTarget.dataset.emoji))this.setData({emoji:e.currentTarget.dataset.emoji});},
  onDate(e){if(!this.busy() && validDate(e.detail.value)){this.setData({date:e.detail.value,formError:''});this.updateDerived();}},
  onCycle(e){const cycle=e.currentTarget.dataset.cycle;if(!this.busy() && CYCLES.some((r)=>r.value===cycle))this.setData({cycle});},
  onAutoRecord(e){if(!this.busy())this.setData({autoRecord:!!e.detail.value,categoryOpen:e.detail.value?this.data.categoryOpen:false});},
  onBudget(e){if(!this.busy())this.setData({excludeFromBudget:!e.detail.value});},
  onNotify(e){if(!this.busy())this.setData({notifyEnabled:!!e.detail.value});},
  onLead(e){const row=this.data.leadOptions[Number(e.detail.value)];if(!this.busy() && row){this.setData({notifyDaysBefore:row.value});this.updateDerived();}},
  onCategory(e){const row=this.data.categories[Number(e.detail.value)];if(!this.busy() && row){this.setData({accountingCategory:row.code,formError:''});this.updateDerived();}},
  onOpenCategory(){if(!this.busy() && this._categories){this.setData({categoryOpen:true,categoryName:'',categoryEmoji:'💳',categoryError:'',categoryUncertain:false});this._pendingCategory=null;}},
  onCloseCategory(){if(!this.data.categorySaving)this.setData({categoryOpen:false});},
  onCategoryInput(e){const field=e.currentTarget.dataset.field;if(!this.busy() && !this.data.categoryUncertain && ['categoryName','categoryEmoji'].includes(field))this.setData({[field]:e.detail.value,categoryError:''});},
  async onSaveCategory(){if(!this.ctx.active() || this.busy() || this.data.categoryUncertain || !this.data.categoryOpen)return;
    const label=this.data.categoryName.trim(),emoji=this.data.categoryEmoji.trim();if(!label || label.length>20 || !emoji || emoji.length>16){this.setData({categoryError:'请填写分类名称（最多 20 字）和图标（最多 16 字）'});return;}
    if(this.data.categories.some((r)=>r.label===label)){this.setData({categoryError:'分类名称已存在，请选择已有分类'});return;}
    this.setData({categorySaving:true,categoryError:''});
    try{const row=await this.accounting.request('/categories','POST',{label,emoji});if(!this.ctx.active())return;this._categories=this.data.categories.concat([row]);this.setData({categories:this._categories,accountingCategory:row.code,categoryOpen:false});this.updateDerived();
    }catch(e){if(!this.ctx.active())return;const uncertain=!e.statusCode || e.statusCode>=500;if(uncertain)this._pendingCategory={label,emoji};this.setData({categoryUncertain:uncertain,categoryError:uncertain?'创建结果暂未确认，请刷新分类核对，避免重复创建':e.message || '新增失败，请重试'});}
    finally{if(this.ctx.active())this.setData({categorySaving:false});}},
  async onSave(){if(!this.ctx.active() || !this._ready || this.busy() || this.data.categoryOpen)return;
    const name=this.data.name.trim(),note=this.data.note.trim(),amount=parseAmount(this.data.amount);
    if(!name || name.length>40){this.setData({formError:'请输入订阅名称，最多 40 个字'});return;}
    if(amount==null){this.setData({formError:'请输入大于 0 的金额，最多 10 位整数和 2 位小数'});return;}
    if(note.length>200){this.setData({formError:'备注最多 200 个字'});return;}
    if(!validDate(this.data.date)){this.setData({formError:'请选择有效的扣费日期'});return;}
    if(this.data.categoryUnavailable){this.setData({formError:'原账单分类已不可用，请开启自动记账后重新选择分类'});return;}
    if(!Number.isInteger(this.data.notifyDaysBefore) || this.data.notifyDaysBefore<0 || this.data.notifyDaysBefore>60){this.setData({formError:'提前提醒天数应在 0～60 天内'});return;}
    this.setData({saving:true,formError:''});const body={name,amount,note:note || null,emoji:this.data.emoji,cycle:this.data.cycle,next_due:this.data.date,notify_enabled:this.data.notifyEnabled,notify_days_before:this.data.notifyDaysBefore,auto_record:this.data.autoRecord,accounting_category:this.data.accountingCategory,exclude_from_budget:this.data.excludeFromBudget};
    try{await this.ctx.request('/subscriptions'+(this.id?'/'+encodeURIComponent(this.id):''),this.id?'PUT':'POST',body);if(!this.ctx.active())return;this._done=true;wx.showToast({title:'已保存',icon:'success'});returnTo('package-subscription/pages/list/list',this.ctx.familyId);
    }catch(e){if(!this.ctx.active())return;const uncertain=!this.id && (!e.statusCode || e.statusCode>=500);this.setData({saving:false,uncertain,formError:uncertain?'保存结果暂未确认，请返回清单核对，避免重复创建':e.message || '保存失败，请重试'});}},
  onReturn(){if(this.ctx.active())returnTo('package-subscription/pages/list/list',this.ctx.familyId);},
  async onDelete(){if(!this.ctx.active() || !this._ready || !this.id || this.busy())return;this.setData({deleting:true,formError:''});const yes=await confirm({title:'删除订阅',content:'确定删除「'+this.data.name+'」吗？删除后无法恢复。',confirmText:'删除',confirmColor:'#c0492b'});
    if(!this.ctx.active())return;if(!yes){this.setData({deleting:false});return;}try{try{await this.ctx.request('/subscriptions/'+encodeURIComponent(this.id),'DELETE');}catch(e){if(e.statusCode!==404)throw e;}
      if(!this.ctx.active())return;this._done=true;wx.showToast({title:'已删除',icon:'success'});returnTo('package-subscription/pages/list/list',this.ctx.familyId);
    }catch(e){if(this.ctx.active())this.setData({deleting:false,formError:e.message || '删除失败，请重试'});}},
});
