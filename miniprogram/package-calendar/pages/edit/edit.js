const { pluginContext, confirm, returnTo } = require('../../../utils/plugin-context');
const { EMOJIS, REPEATS, avatars, today, validDate, minute } = require('../../utils/calendar');
const { unavailable, exportCalendar } = require('../../utils/phone-calendar');
Page({
  data: { loading: true, error: '', editing: false, title: '', note: '', emoji: '📅', emojis: EMOJIS, repeats: REPEATS, date: '', dateLabel: '', dateStart: '', dateEnd: '', allDay: true, time: '09:00', repeat: 'none', notifyEnabled: false, notifyDaysBefore: 0, reminderDayOptions: [], reminderIndex: 0, addToPhone: false, phoneUnavailable: '', saved: false, exporting: false, calendarError: '', calendarDenied: false, assignedTo: null,
    members: [], membersLoading: true, membersError: '', assigneeUnavailable: false, saving: false, deleting: false, uncertain: false, formError: '' },
  onLoad(query) {
    this.ctx = pluginContext(query, 'calendar'); this.id = query && query.id || ''; this._ready = false; this._membersReady = false; this._done = false; this._loadId = 0; this._memberId = 0; this._members = [];
    const year = Number(today().slice(0,4)); this.setData({ editing: !!this.id, dateStart: (year - 1) + '-01-01', dateEnd: (year + 5) + '-12-31' }); this.updateDerived(); wx.setNavigationBarTitle({ title: this.id ? '编辑安排' : '加一项' });
    if (!this.ctx.active()) { this.setData({ loading: false, membersLoading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    return Promise.all([this.load(), this.loadMembers()]);
  },
  onUnload() { this.ctx.close(); },
  busy() { return this.data.saving || this.data.deleting || this.data.uncertain || this.data.exporting || this._done; },
  async load() {
    if (!this.ctx.active() || this.busy()) return;
    const id = ++this._loadId; this.setData({ loading: true, error: '' });
    try {
      if (this.id) {
        const rows = await this.ctx.request('/items'); if (!this.ctx.active() || id !== this._loadId) return;
        const row = rows.find((r) => r.id === this.id); if (!row) throw new Error('这件安排已不存在，请返回列表刷新');
        this.setData({ title: row.title, note: row.note || '', emoji: row.emoji, date: row.event_date || '', allDay: row.all_day, time: row.start_minute == null ? '09:00' : String(Math.floor(row.start_minute / 60)).padStart(2,'0') + ':' + String(row.start_minute % 60).padStart(2,'0'), repeat: row.repeat, notifyEnabled: row.notify_enabled, notifyDaysBefore: row.notify_days_before, assignedTo: row.assigned_to });
      }
      this._ready = true; this.setData({ loading: false }); this.renderMembers(); this.updateDerived();
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData({ loading: false, error: e.message || '加载失败，请重试' }); }
  },
  async loadMembers() {
    if (!this.ctx.active() || this.busy()) return;
    const id = ++this._memberId; this.setData({ membersLoading: true, membersError: '' });
    try {
      const rows = await this.ctx.members(); if (!this.ctx.active() || id !== this._memberId) return;
      const previous = new Map(this._members.map((r) => [r.user_id, r]));
      this._members = rows.filter((r) => r.status === 'active').map((r) => { const old = previous.get(r.user_id); return { ...r, avatar: old && old.avatar_url === r.avatar_url ? old.avatar : '' }; });
      this._membersReady = true; this.setData({ membersLoading: false }); this.renderMembers();
      avatars(this.ctx, this._members, () => this.ctx.active() && id === this._memberId, () => this.renderMembers());
    } catch (e) { if (this.ctx.active() && id === this._memberId) this.setData({ membersLoading: false, membersError: e.message || '成员加载失败，请重试' }); }
  },
  renderMembers() { this.setData({ members: this._members, assigneeUnavailable: this._membersReady && !!this.data.assignedTo && !this._members.some((m) => m.user_id === this.data.assignedTo) }); },
  onRetry() { return this.load(); },
  onRetryMembers() { return this.loadMembers(); },
  onInput(e) { const field = e.currentTarget.dataset.field; if (!this.busy() && ['title','note'].includes(field)) this.setData({ [field]: e.detail.value, formError: '' }); },
  onEmoji(e) { if (!this.busy() && EMOJIS.includes(e.currentTarget.dataset.emoji)) this.setData({ emoji: e.currentTarget.dataset.emoji }); },
  updateDerived() {
    const reason = unavailable(this.data), days = Array.from({ length: 15 }, (_, value) => ({ value, label: value ? value + ' 天' : '当天' }));
    if (this.data.notifyDaysBefore > 14) days.push({ value: this.data.notifyDaysBefore, label: this.data.notifyDaysBefore + ' 天' });
    this.setData({ dateLabel: this.data.date ? this.data.date.replace(/-/g, '/') : '无日期（仅作为待办）',
      phoneUnavailable: reason, addToPhone: reason ? false : this.data.addToPhone,
      reminderDayOptions: days, reminderIndex: days.findIndex((d) => d.value === this.data.notifyDaysBefore) });
  },
  onDate(e) { if (!this.busy() && validDate(e.detail.value)) { this.setData({ date: e.detail.value, formError: '' }); this.updateDerived(); } },
  onClearDate() { if (!this.busy()) { this.setData({ date: '', allDay: true, repeat: 'none', notifyEnabled: false, notifyDaysBefore: 0, addToPhone: false }); this.updateDerived(); } },
  onAllDay(e) { if (!this.busy()) this.setData({ allDay: !!e.detail.value }); },
  onTime(e) { if (!this.busy() && minute(e.detail.value) != null) this.setData({ time: e.detail.value }); },
  onRepeat(e) { const repeat = e.currentTarget.dataset.repeat; if (!this.busy() && this.data.date && REPEATS.some((r) => r.value === repeat)) { this.setData({ repeat }); this.updateDerived(); } },
  onNotify(e) { if (!this.busy() && this.data.date) this.setData({ notifyEnabled: !!e.detail.value }); },
  onNotifyDays(e) { const row = this.data.reminderDayOptions[Number(e.detail.value)]; if (!this.busy() && row) { this.setData({ notifyDaysBefore: row.value }); this.updateDerived(); } },
  onAddToPhone(e) { if (!this.busy() && !this.data.phoneUnavailable) this.setData({ addToPhone: !!e.detail.value }); },
  onMember(e) { const id = e.currentTarget.dataset.id || null;
    if (!this.busy() && this._membersReady && (!id || this._members.some((m) => m.user_id === id))) { this.setData({ assignedTo: id, formError: '' }); this.renderMembers(); }
  },
  async onSave() {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    const title = this.data.title.trim(), note = this.data.note.trim();
    if (!title || title.length > 64) { this.setData({ formError: '请输入安排名称，最多 64 个字' }); return; }
    if (note.length > 500) { this.setData({ formError: '备注最多 500 个字' }); return; }
    if (!this._membersReady) { this.setData({ formError: '请先重试加载家庭成员' }); return; }
    if (this.data.assigneeUnavailable) { this.setData({ formError: '原负责人已不在家庭里，请重新选择或暂不指派' }); return; }
    const hasDate = !!this.data.date;
    if (hasDate && !validDate(this.data.date)) { this.setData({ formError: '请选择有效日期' }); return; }
    if (hasDate && !this.data.allDay && minute(this.data.time) == null) { this.setData({ formError: '请选择有效时间' }); return; }
    this.setData({ saving: true, formError: '' });
    const body = { title, note: note || null, emoji: this.data.emoji, assigned_to: this.data.assignedTo,
      event_date: this.data.date || null, all_day: !hasDate || this.data.allDay,
      start_minute: hasDate && !this.data.allDay ? minute(this.data.time) : null,
      repeat: hasDate ? this.data.repeat : 'none', notify_enabled: hasDate && this.data.notifyEnabled,
      notify_days_before: hasDate ? this.data.notifyDaysBefore : 0 };
    try {
      await this.ctx.request('/items' + (this.id ? '/' + encodeURIComponent(this.id) : ''), this.id ? 'PUT' : 'POST', body);
      if (!this.ctx.active()) return; this._done = true;
      if (this.data.addToPhone && hasDate) {
        this._savedForm = { title, note, date: this.data.date, time: this.data.time, allDay: this.data.allDay, repeat: this.data.repeat };
        this.setData({ saved: true, saving: false }); return this.onExportSaved();
      }
      wx.showToast({ title: '已保存', icon: 'success' }); returnTo('package-calendar/pages/list/list', this.ctx.familyId);
    } catch (e) {
      if (!this.ctx.active()) return;
      const uncertain = !this.id && (!e.statusCode || e.statusCode >= 500);
      this.setData({ saving: false, uncertain, formError: uncertain ? '保存结果暂未确认，请返回列表核对，避免重复创建' : e.message || '保存失败，请重试' });
    }
  },
  async onExportSaved() {
    if (!this.ctx.active() || !this._savedForm || this.data.exporting || this._exported) return;
    this.setData({ exporting: true, calendarError: '', calendarDenied: false });
    try { await exportCalendar(this._savedForm); if (!this.ctx.active()) return; this._exported = true;
      wx.showToast({ title: '已保存并存入手机日历', icon: 'none' }); returnTo('package-calendar/pages/list/list', this.ctx.familyId);
    } catch (e) { if (this.ctx.active()) this.setData({ calendarError: '家历已保存。' + e.message, calendarDenied: !!e.denied }); }
    finally { if (this.ctx.active()) this.setData({ exporting: false }); }
  },
  onCalendarSettings() { if (this.ctx.active() && this.data.calendarDenied) wx.openSetting({}); },

  onReturn() { if (this.ctx.active()) returnTo('package-calendar/pages/list/list', this.ctx.familyId); },
  async onDelete() {
    if (!this.ctx.active() || !this._ready || !this.id || this.busy()) return;
    this.setData({ deleting: true, formError: '' });
    const yes = await confirm({ title: '删除安排', content: '确定删除「' + this.data.title + '」吗？删除后无法恢复。', confirmText: '删除', confirmColor: '#c0492b' });
    if (!this.ctx.active()) return; if (!yes) { this.setData({ deleting: false }); return; }
    try {
      try { await this.ctx.request('/items/' + encodeURIComponent(this.id), 'DELETE'); } catch (e) { if (e.statusCode !== 404) throw e; }
      if (!this.ctx.active()) return; this._done = true; wx.showToast({ title: '已删除', icon: 'success' }); returnTo('package-calendar/pages/list/list', this.ctx.familyId);
    } catch (e) { if (this.ctx.active()) this.setData({ deleting: false, formError: e.message || '删除失败，请重试' }); }
  },
});
