const { pluginContext, confirm, returnTo } = require('../../../utils/plugin-context');
const { KINDS, EMOJIS, dateAfter, validDate, kindFor } = require('../../utils/expiry');
Page({
  data: { loading: true, error: '', editing: false, name: '', note: '', kind: 'passport', kinds: KINDS, emoji: '📘', emojis: EMOJIS,
    date: '', dateLabel: '', dateStart: '', dateEnd: '', notifyEnabled: true, notifyDaysBefore: 30, leadOptions: [], leadIndex: 0,
    saving: false, deleting: false, uncertain: false, formError: '' },
  onLoad(query) { this.ctx=pluginContext(query,'expiry'); this.id=query && query.id || ''; this._ready=false; this._done=false; this._loadId=0;
    const year=Number(dateAfter().slice(0,4)); this.setData({ editing: !!this.id, date: dateAfter(30), dateStart: (year-5)+'-01-01', dateEnd: (year+30)+'-12-31' }); this.updateDerived();
    wx.setNavigationBarTitle({ title: this.id ? '编辑到期事项' : '加一项' });
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; } return this.load(); },
  onUnload() { this.ctx.close(); },
  busy() { return this.data.saving || this.data.deleting || this.data.uncertain || this._done; },
  async load() { if (!this.ctx.active() || this.busy()) return; const id=++this._loadId; this.setData({ loading: true, error: '' });
    try { if (this.id) { const rows=await this.ctx.request('/items'); if (!this.ctx.active() || id!==this._loadId) return;
        const row=rows.find((r) => r.id===this.id); if (!row) throw new Error('这项记录已不存在，请返回列表刷新');
        this.setData({ name: row.name, note: row.note || '', emoji: row.emoji, kind: row.kind, date: row.expire_on, notifyEnabled: row.notify_enabled, notifyDaysBefore: row.notify_days_before }); }
      this._ready=true; this.setData({ loading: false }); this.updateDerived();
    } catch (e) { if (this.ctx.active() && id===this._loadId) this.setData({ loading: false, error: e.message || '加载失败，请重试' }); } },
  onRetry() { return this.load(); },
  updateDerived() { const values=[0,7,15,30,60,90]; if (!values.includes(this.data.notifyDaysBefore)) values.push(this.data.notifyDaysBefore); values.sort((a,b) => a-b);
    const leadOptions=values.map((value) => ({ value,label: value ? '提前 '+value+' 天' : '当天' }));
    this.setData({ dateLabel: this.data.date.replace(/-/g,'/'), leadOptions, leadIndex: leadOptions.findIndex((v) => v.value===this.data.notifyDaysBefore) }); },
  onInput(e) { const field=e.currentTarget.dataset.field; if (!this.busy() && ['name','note'].includes(field)) this.setData({ [field]: e.detail.value, formError: '' }); },
  onKind(e) { const value=e.currentTarget.dataset.kind, next=KINDS.find((k) => k.value===value); if (!this.busy() && next) this.setData({ kind: value, emoji: this.data.emoji===kindFor(this.data.kind).emoji ? next.emoji : this.data.emoji }); },
  onEmoji(e) { if (!this.busy() && EMOJIS.includes(e.currentTarget.dataset.emoji)) this.setData({ emoji: e.currentTarget.dataset.emoji }); },
  onDate(e) { if (!this.busy() && validDate(e.detail.value)) { this.setData({ date: e.detail.value, formError: '' }); this.updateDerived(); } },
  onNotify(e) { if (!this.busy()) this.setData({ notifyEnabled: !!e.detail.value }); },
  onLead(e) { const row=this.data.leadOptions[Number(e.detail.value)]; if (!this.busy() && row) { this.setData({ notifyDaysBefore: row.value }); this.updateDerived(); } },
  async onSave() {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    const name=this.data.name.trim(), note=this.data.note.trim();
    if (!name || name.length>40) { this.setData({ formError: '请输入事项名称，最多 40 个字' }); return; }
    if (note.length>200) { this.setData({ formError: '备注最多 200 个字' }); return; }
    if (!validDate(this.data.date)) { this.setData({ formError: '请选择有效的到期日期' }); return; }
    if (!Number.isInteger(this.data.notifyDaysBefore) || this.data.notifyDaysBefore<0 || this.data.notifyDaysBefore>365) { this.setData({ formError: '提前提醒天数应在 0～365 天内' }); return; }
    this.setData({ saving: true, formError: '' });
    const body={ name, note: note || null, kind: this.data.kind, emoji: this.data.emoji, expire_on: this.data.date, notify_enabled: this.data.notifyEnabled, notify_days_before: this.data.notifyDaysBefore };
    try { await this.ctx.request('/items'+(this.id ? '/'+encodeURIComponent(this.id) : ''),this.id ? 'PUT' : 'POST',body);
      if (!this.ctx.active()) return; this._done=true; wx.showToast({ title: '已保存', icon: 'success' }); returnTo('package-expiry/pages/list/list',this.ctx.familyId);
    } catch (e) { if (!this.ctx.active()) return; const uncertain=!this.id && (!e.statusCode || e.statusCode>=500);
      this.setData({ saving: false, uncertain, formError: uncertain ? '保存结果暂未确认，请返回列表核对，避免重复创建' : e.message || '保存失败，请重试' }); }
  },
  onReturn() { if (this.ctx.active()) returnTo('package-expiry/pages/list/list',this.ctx.familyId); },
  async onDelete() {
    if (!this.ctx.active() || !this._ready || !this.id || this.busy()) return;
    this.setData({ deleting: true, formError: '' }); const yes=await confirm({ title: '删除到期事项', content: '确定删除「'+this.data.name+'」吗？删除后无法恢复。', confirmText: '删除', confirmColor: '#c0492b' });
    if (!this.ctx.active()) return; if (!yes) { this.setData({ deleting: false }); return; }
    try { try { await this.ctx.request('/items/'+encodeURIComponent(this.id),'DELETE'); } catch (e) { if (e.statusCode!==404) throw e; }
      if (!this.ctx.active()) return; this._done=true; wx.showToast({ title: '已删除', icon: 'success' }); returnTo('package-expiry/pages/list/list',this.ctx.familyId);
    } catch (e) { if (this.ctx.active()) this.setData({ deleting: false, formError: e.message || '删除失败，请重试' }); }
  },
});
