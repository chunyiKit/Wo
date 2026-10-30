const { pluginContext, confirm, returnTo } = require('../../../utils/plugin-context');
const { EMOJIS, avatars } = require('../../utils/chore');
Page({
  data: { loading: true, error: '', editing: false, title: '', note: '', emoji: '🧹', emojis: EMOJIS, recurring: false, assignedTo: null,
    members: [], membersLoading: true, membersError: '', assigneeUnavailable: false, saving: false, deleting: false, uncertain: false, formError: '' },
  onLoad(query) {
    this.ctx = pluginContext(query, 'chore'); this.id = query && query.id || ''; this._ready = false; this._membersReady = false; this._done = false; this._loadId = 0; this._memberId = 0; this._members = [];
    this.setData({ editing: !!this.id }); wx.setNavigationBarTitle({ title: this.id ? '编辑家务' : '加家务' });
    if (!this.ctx.active()) { this.setData({ loading: false, membersLoading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    return Promise.all([this.load(), this.loadMembers()]);
  },
  onUnload() { this.ctx.close(); },
  busy() { return this.data.saving || this.data.deleting || this.data.uncertain || this._done; },
  async load() {
    if (!this.ctx.active() || this.busy()) return;
    const id = ++this._loadId; this.setData({ loading: true, error: '' });
    try {
      if (this.id) {
        const rows = await this.ctx.request('/chores'); if (!this.ctx.active() || id !== this._loadId) return;
        const row = rows.find((r) => r.id === this.id); if (!row) throw new Error('这件家务已不存在，请返回列表刷新');
        this.setData({ title: row.title, note: row.note || '', emoji: row.emoji, recurring: row.recurring, assignedTo: row.assigned_to });
      }
      this._ready = true; this.setData({ loading: false }); this.renderMembers();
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
  onRecurring(e) { if (!this.busy()) this.setData({ recurring: !!e.detail.value }); },
  onMember(e) { const id = e.currentTarget.dataset.id || null;
    if (!this.busy() && this._membersReady && (!id || this._members.some((m) => m.user_id === id))) { this.setData({ assignedTo: id, formError: '' }); this.renderMembers(); }
  },
  async onSave() {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    const title = this.data.title.trim(), note = this.data.note.trim();
    if (!title || title.length > 64) { this.setData({ formError: '请输入家务名称，最多 64 个字' }); return; }
    if (note.length > 500) { this.setData({ formError: '备注最多 500 个字' }); return; }
    if (!this._membersReady) { this.setData({ formError: '请先重试加载家庭成员' }); return; }
    if (this.data.assigneeUnavailable) { this.setData({ formError: '原负责人已不在家庭里，请重新选择或暂不指派' }); return; }
    this.setData({ saving: true, formError: '' });
    try {
      await this.ctx.request('/chores' + (this.id ? '/' + encodeURIComponent(this.id) : ''), this.id ? 'PUT' : 'POST', {
        title, note: note || null, emoji: this.data.emoji, assigned_to: this.data.assignedTo, recurring: this.data.recurring,
      });
      if (!this.ctx.active()) return; this._done = true; wx.showToast({ title: '已保存', icon: 'success' }); returnTo('package-chore/pages/list/list', this.ctx.familyId);
    } catch (e) {
      if (!this.ctx.active()) return;
      const uncertain = !this.id && (!e.statusCode || e.statusCode >= 500);
      this.setData({ saving: false, uncertain, formError: uncertain ? '保存结果暂未确认，请返回列表核对，避免重复创建' : e.message || '保存失败，请重试' });
    }
  },
  onReturn() { if (this.ctx.active()) returnTo('package-chore/pages/list/list', this.ctx.familyId); },
  async onDelete() {
    if (!this.ctx.active() || !this._ready || !this.id || this.busy()) return;
    this.setData({ deleting: true, formError: '' });
    const yes = await confirm({ title: '删除家务', content: '确定删除「' + this.data.title + '」吗？删除后无法恢复。', confirmText: '删除', confirmColor: '#c0492b' });
    if (!this.ctx.active()) return; if (!yes) { this.setData({ deleting: false }); return; }
    try {
      try { await this.ctx.request('/chores/' + encodeURIComponent(this.id), 'DELETE'); } catch (e) { if (e.statusCode !== 404) throw e; }
      if (!this.ctx.active()) return; this._done = true; wx.showToast({ title: '已删除', icon: 'success' }); returnTo('package-chore/pages/list/list', this.ctx.familyId);
    } catch (e) { if (this.ctx.active()) this.setData({ deleting: false, formError: e.message || '删除失败，请重试' }); }
  },
});
