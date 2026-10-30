const { pluginContext, confirm } = require('../../../utils/plugin-context');
const { uuidV4 } = require('../../../utils/uuid');
const { listView } = require('../../utils/anniversary');

Page({
  data: { loading: true, error: '', refreshError: '', items: [], subscribingId: '', subscriptionError: '', subscriptionReason: '' },
  onLoad(query) {
    this.ctx = pluginContext(query, 'anniversary');
    this._loaded = false;
    this._loadId = 0;
    this._receipts = {};
    this._rows = [];
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    return this.load();
  },
  onShow() { if (this._loaded) return this.load(); },
  onUnload() { this.ctx.close(); },
  async onPullDownRefresh() { try { await this.load(); } finally { wx.stopPullDownRefresh(); } },
  async load() {
    if (!this.ctx.active() || this.data.subscribingId) return;
    const id = ++this._loadId;
    if (!this._loaded) this.setData({ loading: true, error: '' });
    try {
      const [rows, config] = await Promise.all([
        this.ctx.request('/dates'),
        this.ctx.request('/wechat-subscriptions').catch(() => null),
      ]);
      if (!this.ctx.active() || id !== this._loadId) return;
      this._loaded = true;
      this._rows = rows;
      this._config = config && Array.isArray(config.subscriptions) ? config : null;
      this.setData({ loading: false, error: '', refreshError: '',
        subscriptionError: this._config ? '' : '微信提醒状态加载失败，点击重试',
        subscriptionReason: this._config && !this._config.available ? this._config.reason : '' });
      this.renderItems();
    } catch (e) {
      if (!this.ctx.active() || id !== this._loadId) return;
      this.setData(this._loaded ? { refreshError: '刷新失败，仍显示上次记录，点击重试' }
        : { loading: false, error: e.message || '加载失败，请重试' });
    }
  },
  onRetry() { return this.load(); },
  onCreate() { this.ctx.open('package-anniversary/pages/edit/edit'); },
  onEdit(e) { this.ctx.open('package-anniversary/pages/edit/edit', e.currentTarget.dataset.id); },

  renderItems() { this.setData({ items: listView(this._rows, this._config, this._receipts) }); },
  setSubscription(id, status) {
    const row = this._config && this._config.subscriptions.find((s) => s.anniversary_id === id);
    if (row) row.status = status;
    this.renderItems();
  },
  async onSubscribe(e) {
    if (!this.ctx.active() || this.data.subscribingId) return;
    const id = e.currentTarget.dataset.id;
    const item = this.data.items.find((r) => r.id === id);
    if (!item || !item.notify_enabled || !item.canSubscribe || !this._config.template_id) return;
    if (typeof wx.requestSubscribeMessage !== 'function') {
      this.setData({ subscriptionError: '当前微信版本不支持订阅消息，请更新微信后重试' }); return;
    }
    this._loadId += 1;
    this.setData({ subscribingId: id, subscriptionError: '' });
    try {
      let receipt = this._receipts[id];
      if (receipt && (receipt.template_id !== this._config.template_id || receipt.occurrence_date !== item.occurrence)) {
        delete this._receipts[id]; receipt = null;
      }
      if (!receipt) {
        // 必须在点击事件中立即调微信，不在网络请求之后调起授权面板。
        const templateId = this._config.template_id;
        const requestId = uuidV4();
        const result = await new Promise((resolve, reject) => wx.requestSubscribeMessage({
          tmplIds: [templateId], success: resolve, fail: reject,
        }));
        if (!this.ctx.active()) return;
        if (result[templateId] !== 'accept') {
          wx.showToast({ title: '尚未订阅微信提醒', icon: 'none' }); return;
        }
        receipt = { request_id: requestId, template_id: templateId, occurrence_date: item.occurrence };
        this._receipts[id] = receipt;
      }
      const result = await this.ctx.request('/dates/' + encodeURIComponent(id) + '/wechat-subscription', 'POST', receipt);
      if (!this.ctx.active()) return;
      delete this._receipts[id];
      this.setSubscription(id, result.status);
      wx.showToast({ title: result.status === 'armed' ? '已登记本次微信提醒' : '提醒状态已更新', icon: 'none' });
    } catch (e) {
      if (!this.ctx.active()) return;
      if (e.statusCode && e.statusCode < 500) delete this._receipts[id];
      const message = e.errCode === 20004 ? '微信订阅总开关已关闭，请在小程序设置中开启' :
        this._receipts[id] ? '微信已授权，登记失败，请点「重试登记」，无需重复授权' :
        e.message || '微信授权未完成，请稍后重试';
      this.setData({ subscriptionError: message });
      this.renderItems();
    } finally {
      if (this.ctx.active()) this.setData({ subscribingId: '' });
    }
  },
  async onCancelSubscription(e) {
    if (!this.ctx.active() || this.data.subscribingId) return;
    const id = e.currentTarget.dataset.id;
    const item = this.data.items.find((r) => r.id === id);
    if (!item || !item.canCancel) return;
    this._loadId += 1;
    this.setData({ subscribingId: id, subscriptionError: '' });
    try {
      const yes = await confirm({ title: '取消本次微信提醒', content: '只取消你对这个纪念日的本次微信提醒，其他成员的提醒不受影响。', confirmText: '取消提醒' });
      if (!yes || !this.ctx.active()) return;
      await this.ctx.request('/dates/' + encodeURIComponent(id) + '/wechat-subscription', 'DELETE');
      if (!this.ctx.active()) return;
      delete this._receipts[id];
      this.setData({ subscribingId: '' });
      await this.load();
    } catch (e) {
      if (this.ctx.active()) this.setData({ subscriptionError: e.message || '取消失败，请重试' });
    } finally {
      if (this.ctx.active()) this.setData({ subscribingId: '' });
    }
  },
});
