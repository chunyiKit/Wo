const { pluginContext, confirm } = require('../../../utils/plugin-context');
const { view, avatars } = require('../../utils/chore');
const { handlers } = require('../../utils/subscription');
Page({
  ...handlers,
  data: { loading: true, error: '', refreshError: '', actionError: '', items: [], filter: 'open', total: 0, openCount: 0, doneCount: 0, hasRecurring: false, updatingId: '',
    subscribing: false, subscriptionError: '', subscriptionReason: '', subscriptionLabel: '', canSubscribe: false, canCancel: false, pendingReceipt: false },
  onLoad(query) {
    this.ctx = pluginContext(query, 'chore'); this._rows = []; this._loaded = false; this._loadId = 0; this._uncertainReminders = new Set();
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
      const result = await Promise.all([this.ctx.request('/chores'), this.ctx.request('/wechat-subscription').catch(() => null)]);
      if (!this.ctx.active() || id !== this._loadId) return;
      const rows = result[0]; this._config = result[1] && typeof result[1].available === 'boolean' ? result[1] : null;
      if (this._config && ['armed', 'sending'].includes(this._config.status)) this._receipt = null;
      this.setData({ subscriptionError: this._config ? '' : '微信通知状态加载失败，点击刷新重试' }); this.renderSubscription();
      const previous = new Map(this._rows.map((r) => [r.id, r])); this._rows = rows.map((r) => view(r, this.userId, previous.get(r.id)));
      this._loaded = true; this.setData({ loading: false, error: '', refreshError: '' }); this.render();
      avatars(this.ctx, this._rows, () => this.ctx.active() && id === this._loadId, () => this.render());
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData(this._loaded ? { refreshError: '刷新失败，仍显示已有家务，点击重试' } : { loading: false, error: e.message || '加载失败，请重试' }); }
  },
  render() {
    this.setData({ items: this._rows.filter((r) => this.data.filter === 'all' || r.done === (this.data.filter === 'done')).map((r) => ({ ...r, remindUncertain: this._uncertainReminders.has(r.id) })),
      total: this._rows.length, openCount: this._rows.filter((r) => !r.done).length, doneCount: this._rows.filter((r) => r.done).length,
      hasRecurring: this._rows.some((r) => r.recurring) });
  },
  onRetry() { return this.load(); },
  onFilter(e) { const filter = e.currentTarget.dataset.filter; if (['open','done','all'].includes(filter)) { this.setData({ filter }); this.render(); } },
  onCreate() { if (!this.data.updatingId && !this.data.subscribing) this.ctx.open('package-chore/pages/edit/edit'); },
  onEdit(e) { if (!this.data.updatingId && !this.data.subscribing) this.ctx.open('package-chore/pages/edit/edit', e.currentTarget.dataset.id); },
  async onToggle(e) {
    const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id); if (!this.ctx.active() || !row || this.data.updatingId || this.data.subscribing) return;
    this._loadId += 1; this.setData({ updatingId: row.id, actionError: '' });
    try {
      const updated = await this.ctx.request('/chores/' + encodeURIComponent(row.id) + (row.done ? '/reopen' : '/complete'), 'POST');
      if (!this.ctx.active()) return;
      this._rows = this._rows.map((r) => r.id === updated.id ? view(updated, this.userId, r) : r); this.render(); await this.load(true);
    } catch (e) { if (this.ctx.active()) this.setData({ actionError: e.message || '操作失败，请重试' }); }
    finally { if (this.ctx.active()) this.setData({ updatingId: '' }); }
  },
  async onReset() {
    if (!this.ctx.active() || this.data.updatingId || this.data.subscribing || !this.data.hasRecurring) return;
    this.setData({ updatingId: 'reset', actionError: '' }); this._loadId += 1;
    const yes = await confirm({ title: '一键重新匹配', content: '将已完成的每周家务重新标为待做，负责人保持不变。', confirmText: '重新匹配' });
    if (!this.ctx.active()) return;
    if (!yes) { this.setData({ updatingId: '' }); return; }
    try { const result = await this.ctx.request('/chores/reset-recurring', 'POST'); if (!this.ctx.active()) return;
      this._rows = this._rows.map((r) => r.recurring && r.done ? { ...r, done: false, completed_at: null } : r); this.render();
      wx.showToast({ title: result.reset ? '已重置 ' + result.reset + ' 件家务' : '重复家务都已是待做', icon: 'none' }); await this.load(true);
    } catch (e) { if (this.ctx.active()) this.setData({ actionError: e.message || '重置失败，请重试' }); }
    finally { if (this.ctx.active()) this.setData({ updatingId: '' }); }
  },
  async onRemind(e) {
    const row = this._rows.find((r) => r.id === e.currentTarget.dataset.id);
    if (!this.ctx.active() || this.data.updatingId || this.data.subscribing || !row || row.done || !row.assigned_to || this._uncertainReminders.has(row.id)) return;
    this._loadId += 1; this.setData({ updatingId: row.id, actionError: '' });
    try {
      await this.ctx.request('/chores/' + encodeURIComponent(row.id) + '/remind', 'POST');
      if (this.ctx.active()) { wx.showToast({ title: '已发起家务提醒', icon: 'none' }); await this.load(true); }
    } catch (e) {
      if (!this.ctx.active()) return;
      const uncertain = !e.statusCode || e.statusCode >= 500; if (uncertain) this._uncertainReminders.add(row.id);
      this.setData({ actionError: uncertain ? '提醒结果暂未确认，请先与负责人核对，避免重复催办' : e.message || '提醒失败，请重试' }); this.render();
    } finally { if (this.ctx.active()) this.setData({ updatingId: '' }); }
  },
});
