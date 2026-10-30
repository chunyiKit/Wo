const { pluginContext } = require('../../../utils/plugin-context');
const { view } = require('../../utils/expiry');
const { handlers } = require('../../utils/subscription');
Page({
  ...handlers,
  data: { loading: true, error: '', refreshError: '', actionError: '', groups: [], total: 0, activeCount: 0, pausedCount: 0, updatingId: '',
    subscribing: false, subscriptionError: '', subscriptionReason: '', subscriptionLabel: '', canSubscribe: false, canCancel: false, pendingReceipt: false },
  onLoad(query) { this.ctx = pluginContext(query, 'expiry'); this._rows = []; this._loaded = false; this._loadId = 0;
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; } return this.load(); },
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
      this._rows = results[0].map(view); this._loaded = true; this.setData({ loading: false, error: '', refreshError: '' }); this.render();
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData(this._loaded ? { refreshError: '刷新失败，仍显示已有记录，点击重试' } : { loading: false, error: e.message || '加载失败，请重试' }); }
  },
  render() { const rows=this._rows; this.setData({ groups: ['近期需要留意','在有效期内','已暂停'].map((label) => ({ label, items: rows.filter((r) => r.bucket === label) })).filter((g) => g.items.length),
    total: rows.length, activeCount: rows.filter((r) => r.active).length, pausedCount: rows.filter((r) => !r.active).length }); },
  onRetry() { return this.load(); },
  onCreate() { if (!this.data.updatingId && !this.data.subscribing) this.ctx.open('package-expiry/pages/edit/edit'); },
  onEdit(e) { if (!this.data.updatingId && !this.data.subscribing) this.ctx.open('package-expiry/pages/edit/edit',e.currentTarget.dataset.id); },
  async onToggle(e) {
    const row=this._rows.find((r) => r.id===e.currentTarget.dataset.id);
    if (!this.ctx.active() || !row || this.data.updatingId || this.data.subscribing) return;
    this._loadId += 1; this.setData({ updatingId: row.id, actionError: '' });
    try { const updated=await this.ctx.request('/items/'+encodeURIComponent(row.id),'PUT',{ active: !row.active }); if (!this.ctx.active()) return;
      this._rows=this._rows.map((r) => r.id===updated.id ? view(updated) : r); this.render();
      wx.showToast({ title: updated.active ? '已启用提醒' : '已暂停提醒', icon: 'none' }); await this.load(true);
    } catch (e) { if (this.ctx.active()) this.setData({ actionError: e.message || '操作失败，请刷新核对后重试' }); }
    finally { if (this.ctx.active()) this.setData({ updatingId: '' }); }
  },
});
