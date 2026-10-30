const { uuidV4 } = require('./uuid');
const ACTIVE = ['armed', 'sending'];
function subscriptionView(config, receipt) {
  const status = config && config.status || 'none';
  const labels = { none: '未订阅', armed: '已登记下一条微信通知', sending: '正在发送微信通知', sent: '本次通知已发送，可再次订阅',
    cancelled: '已取消，可重新订阅', failed: '本次发送失败，可重新订阅', needs_authorization: '需要重新授权', uncertain: '上次发送结果未确认，可核对微信后再次订阅' };
  return { subscriptionLabel: receipt ? '微信已授权，等待登记' : labels[status] || '未订阅',
    canSubscribe: !!(config && config.available && !ACTIVE.includes(status)), canCancel: ACTIVE.includes(status), pendingReceipt: !!receipt,
    subscriptionReason: config && !config.available ? config.reason : '' };
}
function subscriptionHandlers(label) { return {
  async onSubscribe() {
    if (!this.ctx.active() || this.data.updatingId || this.data.subscribing || !this.data.canSubscribe || !this._config?.template_id) return;
    if (typeof wx.requestSubscribeMessage !== 'function') { this.setData({ subscriptionError: '当前微信版本不支持订阅消息，请更新微信后重试' }); return; }
    this._loadId += 1; this.setData({ subscribing: true, subscriptionError: '' });
    try {
      let receipt = this._receipt;
      if (receipt && receipt.template_id !== this._config.template_id) receipt = this._receipt = null;
      if (!receipt) {
        const templateId = this._config.template_id, requestId = uuidV4();
        // 点击后直接唤起微信授权，先发网络请求会丢失用户手势。
        const result = await new Promise((resolve, reject) => wx.requestSubscribeMessage({ tmplIds: [templateId], success: resolve, fail: reject }));
        if (!this.ctx.active()) return;
        if (result[templateId] !== 'accept') { wx.showToast({ title: '尚未订阅微信' + label + '通知', icon: 'none' }); return; }
        receipt = this._receipt = { request_id: requestId, template_id: templateId };
      }
      const result = await this.ctx.request('/wechat-subscription', 'POST', receipt); if (!this.ctx.active()) return;
      this._receipt = null; this._config.status = result.status; this.renderSubscription();
      wx.showToast({ title: result.status === 'armed' ? '已登记下一条微信通知' : '通知状态已更新', icon: 'none' });
    } catch (e) {
      if (!this.ctx.active()) return;
      if (e.statusCode && e.statusCode < 500) this._receipt = null;
      this.setData({ subscriptionError: this._receipt ? '微信已授权，登记失败，请重试登记，无需重复授权' : e.errCode === 20004 ? '微信订阅总开关已关闭，请在小程序设置中开启' : e.message || '微信授权未完成，请稍后重试' });
      this.renderSubscription();
    } finally { if (this.ctx.active()) this.setData({ subscribing: false }); }
  },
  renderSubscription() { this.setData(subscriptionView(this._config, this._receipt)); },
  async onCancelSubscription() {
    if (!this.ctx.active() || this.data.updatingId || this.data.subscribing || !this.data.canCancel) return;
    this._loadId += 1; this.setData({ subscribing: true, subscriptionError: '' });
    try {
      await this.ctx.request('/wechat-subscription', 'DELETE'); if (!this.ctx.active()) return;
      this._receipt = null; this._config.status = 'cancelled'; this.renderSubscription();
    } catch (e) { if (this.ctx.active()) this.setData({ subscriptionError: e.message || '取消失败，请重试' }); }
    finally { if (this.ctx.active()) this.setData({ subscribing: false }); }
  },
}; }
module.exports = { subscriptionHandlers, subscriptionView };
