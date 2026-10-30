const { pluginContext, confirm, returnTo } = require('../../../utils/plugin-context');
const { EMOJIS, REMINDER_DAYS, today, validDate, dateLabel } = require('../../utils/anniversary');

Page({
  data: {
    loading: true, error: '', editing: false, saving: false, deleting: false, formError: '',
    name: '', note: '', emoji: '💞', date: '', dateLabel: '', isLunar: false,
    notifyEnabled: false, notifyDaysBefore: 1, emojis: EMOJIS, reminderDays: REMINDER_DAYS,
  },
  onLoad(query) {
    this.ctx = pluginContext(query, 'anniversary');
    this.id = (query && query.id) || '';
    this._ready = false;
    this._done = false;
    this._loadId = 0;
    const date = today();
    this.setData({ editing: !!this.id, date, dateLabel: dateLabel(date) });
    wx.setNavigationBarTitle({ title: this.id ? '编辑纪念日' : '新增纪念日' });
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    return this.load();
  },
  onUnload() { this.ctx.close(); },
  busy() { return this.data.saving || this.data.deleting || this._done; },
  async load() {
    if (!this.ctx.active()) return;
    const id = ++this._loadId;
    this.setData({ loading: true, error: '' });
    try {
      if (this.id) {
        const rows = await this.ctx.request('/dates');
        if (!this.ctx.active() || id !== this._loadId) return;
        const row = rows.find((item) => item.id === this.id);
        if (!row) throw new Error('这个纪念日已不存在，请返回列表刷新');
        this.setData({ name: row.name, note: row.note || '', emoji: row.emoji,
          date: row.event_date, dateLabel: dateLabel(row.event_date), isLunar: row.is_lunar,
          notifyEnabled: row.notify_enabled, notifyDaysBefore: row.notify_days_before });
      }
      this._ready = true;
      this.setData({ loading: false });
    } catch (e) {
      if (this.ctx.active() && id === this._loadId) this.setData({ loading: false, error: e.message || '加载失败，请重试' });
    }
  },
  onRetry() { return this.load(); },
  onNameInput(e) { if (!this.busy()) this.setData({ name: e.detail.value, formError: '' }); },
  onNoteInput(e) { if (!this.busy()) this.setData({ note: e.detail.value }); },
  onEmojiPick(e) { if (!this.busy()) this.setData({ emoji: e.currentTarget.dataset.emoji }); },
  onDateChange(e) {
    if (!this.busy()) this.setData({ date: e.detail.value, dateLabel: dateLabel(e.detail.value), formError: '' });
  },
  onLunarChange(e) { if (!this.busy()) this.setData({ isLunar: !!e.detail.value }); },
  onNotifyChange(e) { if (!this.busy()) this.setData({ notifyEnabled: !!e.detail.value }); },
  onReminderPick(e) {
    const day = Number(e.currentTarget.dataset.day);
    if (!this.busy() && REMINDER_DAYS.indexOf(day) >= 0) this.setData({ notifyDaysBefore: day });
  },
  async onSave() {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    const name = this.data.name.trim(), note = this.data.note.trim();
    if (!name || name.length > 32) { this.setData({ formError: '请输入纪念日名字，最多 32 个字' }); return; }
    if (!validDate(this.data.date)) { this.setData({ formError: '请选择有效日期（1900—2100 年）' }); return; }
    if (note.length > 200) { this.setData({ formError: '备注最多 200 个字' }); return; }
    this.setData({ saving: true, formError: '' });
    try {
      await this.ctx.request('/dates' + (this.id ? '/' + encodeURIComponent(this.id) : ''), this.id ? 'PUT' : 'POST', {
        name, note: note || null, emoji: this.data.emoji, event_date: this.data.date,
        is_lunar: this.data.isLunar, notify_enabled: this.data.notifyEnabled, notify_days_before: this.data.notifyDaysBefore,
      });
      if (!this.ctx.active()) return;
      this._done = true;
      wx.showToast({ title: '已保存', icon: 'success' });
      returnTo('package-anniversary/pages/list/list', this.ctx.familyId);
    } catch (e) {
      if (this.ctx.active()) this.setData({ saving: false, formError: e.message || '保存失败，请重试' });
    }
  },
  async onDelete() {
    if (!this.ctx.active() || !this._ready || !this.id || this.busy()) return;
    this.setData({ deleting: true });
    const yes = await confirm({ title: '删除纪念日', content: '确定删除「' + this.data.name + '」吗？删除后无法恢复。', confirmText: '删除', confirmColor: '#c0492b' });
    if (!this.ctx.active()) return;
    if (!yes) { this.setData({ deleting: false }); return; }
    try {
      try { await this.ctx.request('/dates/' + encodeURIComponent(this.id), 'DELETE'); }
      catch (e) { if (e.statusCode !== 404) throw e; }
      if (!this.ctx.active()) return;
      this._done = true;
      wx.showToast({ title: '已删除', icon: 'success' });
      returnTo('package-anniversary/pages/list/list', this.ctx.familyId);
    } catch (e) {
      if (this.ctx.active()) this.setData({ deleting: false, formError: e.message || '删除失败，请重试' });
    }
  },
});
