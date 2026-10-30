const { pluginContext } = require('../../../utils/plugin-context');
const { view, avatars } = require('../../utils/calendar');
const { handlers } = require('../../utils/subscription');
Page({
  ...handlers,
  data: { loading: true, error: '', refreshError: '', actionError: '', groups: [], doneItems: [], showDone: false, total: 0, openCount: 0, doneCount: 0, updatingId: '',
    subscribing: false, subscriptionError: '', subscriptionReason: '', subscriptionLabel: '', canSubscribe: false, canCancel: false, pendingReceipt: false },
  onLoad(query) {
    this.ctx = pluginContext(query, 'calendar'); this._rows = []; this._loaded = false; this._loadId = 0; this._uncertainReminders = new Set(); this._uncertainComplete = new Map();
    this.userId = getApp().globalData.user && getApp().globalData.user.id;
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; } return this.load();
  },
  onShow() { if (this._loaded) return this.load(); },
  onUnload() { this.ctx.close(); },
  async onPullDownRefresh() { try { await this.load(); } finally { wx.stopPullDownRefresh(); } },
  async load(internal = false) {
    if (!this.ctx.active() || (this.data.updatingId || this.data.subscribing) && !internal) return;
    const id = ++this._loadId; if (!this._loaded) this.setData({ loading: true, error: '' });
    try {
      const results = await Promise.all([this.ctx.request('/items'), this.ctx.request('/wechat-subscription').catch(() => null)]);
      if (!this.ctx.active() || id !== this._loadId) return;
      this._config = results[1] && typeof results[1].available === 'boolean' ? results[1] : null;
      if (this._config && ['armed','sending'].includes(this._config.status)) this._receipt = null;
      this.setData({ subscriptionError: this._config ? '' : '微信通知状态加载失败，点击刷新重试' }); this.renderSubscription();
      const previous = new Map(this._rows.map((r) => [r.id, r])); this._rows = results[0].map((r) => view(r, this.userId, previous.get(r.id)));
      this._rows.forEach((row) => { if (this._uncertainComplete.has(row.id) && row.event_date !== this._uncertainComplete.get(row.id)) this._uncertainComplete.delete(row.id); });
      this._loaded = true; this.setData({ loading: false, error: '', refreshError: '' }); this.render();
      avatars(this.ctx, this._rows, () => this.ctx.active() && id === this._loadId, () => this.render());
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData(this._loaded ? { refreshError: '刷新失败，仍显示已有安排，点击重试' } : { loading: false, error: e.message || '加载失败，请重试' }); }
  },
  render() {
    const rows = this._rows.map((r) => ({ ...r, remindUncertain: this._uncertainReminders.has(r.id), completeUncertain: this._uncertainComplete.has(r.id) }));
    const groups = ['已过期','今天','明天','本周内','以后','待办（无日期）'].map((label) => ({ label, items: rows.filter((r) => !r.done && r.bucket === label) })).filter((g) => g.items.length);
    this.setData({ groups, doneItems: rows.filter((r) => r.done), total: rows.length, openCount: rows.filter((r) => !r.done).length, doneCount: rows.filter((r) => r.done).length });
  },
  onRetry() { return this.load(); },
  onShowDone() { this.setData({ showDone: !this.data.showDone }); },
  onCreate() { if (!this.data.updatingId && !this.data.subscribing) this.ctx.open('package-calendar/pages/edit/edit'); },
  onEdit(e) { if (!this.data.updatingId && !this.data.subscribing) this.ctx.open('package-calendar/pages/edit/edit', e.currentTarget.dataset.id); },
  async onToggle(e) {
    const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id);
    if (!this.ctx.active() || !row || this.data.updatingId || this.data.subscribing || this._uncertainComplete.has(row.id)) return;
    this._loadId += 1; this.setData({ updatingId: row.id, actionError: '' });
    try {
      const updated = await this.ctx.request('/items/' + encodeURIComponent(row.id) + (row.done ? '/reopen' : '/complete'), 'POST'); if (!this.ctx.active()) return;
      this._rows = this._rows.map((r) => r.id === updated.id ? view(updated, this.userId, r) : r); this.render();
      wx.showToast({ title: row.repeat !== 'none' && !row.done ? '已完成本次，转到下次安排' : row.done ? '已重新标为待办' : '已完成', icon: 'none' }); await this.load(true);
    } catch (e) { if (!this.ctx.active()) return;
      const uncertain = row.repeat !== 'none' && !row.done && (!e.statusCode || e.statusCode >= 500);
      if (uncertain) this._uncertainComplete.set(row.id, row.event_date);
      this.setData({ actionError: uncertain ? '完成结果暂未确认，请刷新核对下次日期，避免重复推进' : e.message || '操作失败，请重试' }); this.render();
    } finally { if (this.ctx.active()) this.setData({ updatingId: '' }); }
  },
  async onRemind(e) {
    const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id);
    if (!this.ctx.active() || this.data.updatingId || this.data.subscribing || !row || row.done || !row.assigned_to || this._uncertainReminders.has(row.id)) return;
    this._loadId += 1; this.setData({ updatingId: row.id, actionError: '' });
    try { await this.ctx.request('/items/' + encodeURIComponent(row.id) + '/remind', 'POST'); if (this.ctx.active()) { wx.showToast({ title: '已发起家历提醒', icon: 'none' }); await this.load(true); } }
    catch (e) { if (!this.ctx.active()) return; const uncertain = !e.statusCode || e.statusCode >= 500; if (uncertain) this._uncertainReminders.add(row.id);
      this.setData({ actionError: uncertain ? '提醒结果暂未确认，请先与负责人核对，避免重复催办' : e.message || '提醒失败，请重试' }); this.render(); }
    finally { if (this.ctx.active()) this.setData({ updatingId: '' }); }
  },
});
