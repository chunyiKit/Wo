const { pluginContext, confirm, returnTo } = require('../../../utils/plugin-context');
const { EMOJIS, DIFFICULTIES, pictures, payload } = require('../../utils/recipe');
Page({
  data: { loading: true, error: '', editing: false, saving: false, picking: false, tagBusy: false, formError: '',
    name: '', emoji: '🍳', category: '', minutes: '', servings: '', difficulty: 1, note: '',
    emojis: EMOJIS, difficulties: DIFFICULTIES, tags: [], tagError: '', showTagForm: false, newTag: '',
    ingredients: [], steps: [], cover: '', pendingCover: '', removeCover: false, hasCover: false },
  onLoad(query) {
    this.ctx = pluginContext(query, 'recipe'); this.id = (query && query.id) || '';
    this._ready = false; this._done = false; this._loadId = 0; this._tagId = 0; this._key = 0; this._tags = [];
    this.setData({ editing: !!this.id }); wx.setNavigationBarTitle({ title: this.id ? '编辑菜谱' : '新增菜谱' });
    if (!this.ctx.active()) { this.setData({ loading: false, error: '当前家庭不可用，请返回首页重试' }); return; }
    this.loadTags(); return this.load();
  },
  onUnload() { this.ctx.close(); },
  busy() { return this.data.saving || this.data.picking || this.data.tagBusy || this._done; },
  keys(rows) { return rows.map((r) => ({ ...r, key: 'row-' + ++this._key })); },
  async load() {
    if (!this.ctx.active() || this.busy()) return;
    const id = ++this._loadId; this.setData({ loading: true, error: '' });
    try {
      const row = this.id ? await this.ctx.request('/recipes/' + encodeURIComponent(this.id)) : null;
      if (!this.ctx.active() || id !== this._loadId) return;
      if (row) this.setData({ name: row.name, emoji: row.emoji, category: row.category, minutes: String(row.minutes || ''),
        servings: row.servings == null ? '' : String(row.servings), difficulty: row.difficulty, note: row.note || '', hasCover: !!row.cover_url });
      const ingredients = row && row.ingredients.length ? row.ingredients : [{ name: '', amount: '' }];
      const steps = row && row.steps.length ? row.steps.map((text) => ({ text })) : [{ text: '' }];
      this.setData({ ingredients: this.keys(ingredients), steps: this.keys(steps), loading: false });
      this._ready = true; this.renderTags();
      if (row && row.cover_url) pictures(this.ctx, { cover_url: row.cover_url }).then((result) => {
        if (this.ctx.active() && id === this._loadId && !this.data.pendingCover && !this.data.removeCover) this.setData({ cover: result.cover });
      });
    } catch (e) { if (this.ctx.active() && id === this._loadId) this.setData({ loading: false, error: e.message || '加载失败，请重试' }); }
  },
  async loadTags() {
    if (!this.ctx.active() || this.data.tagBusy) return;
    const id = ++this._tagId;
    try {
      const tags = await this.ctx.request('/tags');
      if (this.ctx.active() && id === this._tagId) { this._tags = tags; this.setData({ tagError: '' }); this.renderTags(); }
    } catch (e) { if (this.ctx.active() && id === this._tagId) this.setData({ tagError: '分类加载失败，点击重试' }); }
  },
  renderTags() { this.setData({ tags: Array.from(new Set(this._tags.concat(this.data.category ? [this.data.category] : []))) }); },
  onRetry() { return this.load(); },
  onFieldInput(e) {
    const field = e.currentTarget.dataset.field;
    if (!this.busy() && ['name', 'minutes', 'servings', 'note', 'newTag'].includes(field)) this.setData({ [field]: e.detail.value, formError: '' });
  },
  onEmoji(e) { if (!this.busy() && EMOJIS.includes(e.currentTarget.dataset.emoji)) this.setData({ emoji: e.currentTarget.dataset.emoji }); },
  onDifficulty(e) { const d = Number(e.currentTarget.dataset.level); if (!this.busy() && d >= 1 && d <= 3) this.setData({ difficulty: d }); },
  onCategory(e) { const c = e.currentTarget.dataset.category; if (!this.busy()) this.setData({ category: this.data.category === c ? '' : c }); },
  onArrayInput(e) {
    if (this.busy()) return;
    const { kind, key, field } = e.currentTarget.dataset;
    if (!(kind === 'ingredients' && ['name', 'amount'].includes(field)) && !(kind === 'steps' && field === 'text')) return;
    this.setData({ [kind]: this.data[kind].map((r) => r.key === key ? { ...r, [field]: e.detail.value } : r) });
  },
  onAddRow(e) {
    const kind = e.currentTarget.dataset.kind;
    if (!this.busy() && ['ingredients', 'steps'].includes(kind)) this.setData({ [kind]: this.data[kind].concat(this.keys([kind === 'steps' ? { text: '' } : { name: '', amount: '' }])) });
  },
  onRemoveRow(e) {
    const { kind, key } = e.currentTarget.dataset;
    if (!this.busy() && ['ingredients', 'steps'].includes(kind) && this.data[kind].length > 1) this.setData({ [kind]: this.data[kind].filter((r) => r.key !== key) });
  },
  onTagForm() { if (!this.busy()) this.setData({ showTagForm: !this.data.showTagForm, newTag: '', tagError: '' }); },
  async onAddTag() {
    if (!this.ctx.active() || this.busy()) return;
    const name = this.data.newTag.trim();
    if (!name || name.length > 16) { this.setData({ tagError: '标签请填 1—16 个字' }); return; }
    this._tagId += 1; this.setData({ tagBusy: true, tagError: '' });
    try {
      const tags = await this.ctx.request('/tags', 'POST', { name });
      if (!this.ctx.active()) return;
      this._tags = tags; this.setData({ category: name, showTagForm: false, newTag: '' }); this.renderTags();
    } catch (e) { if (this.ctx.active()) this.setData({ tagError: e.message || '添加标签失败' }); }
    finally { if (this.ctx.active()) this.setData({ tagBusy: false }); }
  },
  async onDeleteTag(e) {
    if (!this.ctx.active() || this.busy()) return;
    const name = e.currentTarget.dataset.category; this._tagId += 1; this.setData({ tagBusy: true });
    const yes = await confirm({ title: '删除标签', content: '删除「' + name + '」？已用这个分类的菜谱不受影响。', confirmText: '删除' });
    if (!this.ctx.active()) return;
    if (!yes) { this.setData({ tagBusy: false }); return; }
    try {
      const tags = await this.ctx.request('/tags?name=' + encodeURIComponent(name), 'DELETE');
      if (!this.ctx.active()) return;
      this._tags = tags; this.setData({ category: this.data.category === name ? '' : this.data.category, tagError: '' }); this.renderTags();
    } catch (err) { if (this.ctx.active()) this.setData({ tagError: err.message || '删除标签失败' }); }
    finally { if (this.ctx.active()) this.setData({ tagBusy: false }); }
  },
  async onPickCover() {
    if (!this.ctx.active() || this.busy()) return;
    this.setData({ picking: true });
    try {
      const source = await new Promise((resolve, reject) => wx.showActionSheet({ itemList: ['拍照', '从相册选择'], success: (r) => resolve(r.tapIndex === 0 ? 'camera' : 'album'), fail: reject }));
      if (!this.ctx.active()) return;
      const result = await new Promise((resolve, reject) => wx.chooseMedia({ count: 1, mediaType: ['image'], sourceType: [source], sizeType: ['compressed'], success: resolve, fail: reject }));
      if (!this.ctx.active()) return;
      const file = result.tempFiles && result.tempFiles[0];
      if (file && file.tempFilePath) { this._loadId += 1; this.setData({ pendingCover: file.tempFilePath, removeCover: false, formError: '' }); }
    } catch (e) {
      if (this.ctx.active() && !/cancel/i.test(e.errMsg || '')) this.setData({ formError: '照片选择失败，请重试' });
    } finally { if (this.ctx.active()) this.setData({ picking: false }); }
  },
  onClearCover() {
    if (this.busy()) return;
    this._loadId += 1; this.setData(this.data.pendingCover ? { pendingCover: '' } : { removeCover: true, cover: '' });
  },
  onImageError() { this.setData({ cover: '' }); },
  async onSave() {
    if (!this.ctx.active() || !this._ready || this.busy()) return;
    let body;
    try { body = payload(this.data); } catch (e) { this.setData({ formError: e.message }); return; }
    this.setData({ saving: true, formError: '' }); let bodySaved = false;
    try {
      const saved = await this.ctx.request('/recipes' + (this.id ? '/' + encodeURIComponent(this.id) : ''), this.id ? 'PUT' : 'POST', body);
      if (!this.ctx.active()) return;
      // 两阶段保存：封面失败后仍保留新 id，下次 PUT 同一道菜，不再 POST 重复创建。
      this.id = saved.id; bodySaved = true; this.setData({ editing: true });
      if (this.data.pendingCover) await this.ctx.upload('/recipes/' + encodeURIComponent(this.id) + '/cover', this.data.pendingCover);
      else if (this.data.removeCover && this.data.hasCover) await this.ctx.request('/recipes/' + encodeURIComponent(this.id) + '/cover', 'DELETE');
      if (!this.ctx.active()) return;
      this._done = true; wx.showToast({ title: '已保存', icon: 'success' }); returnTo('package-recipe/pages/list/list', this.ctx.familyId);
    } catch (e) {
      if (this.ctx.active()) this.setData({ saving: false, formError: bodySaved ? '菜谱已保存，封面处理失败，请重试保存' : e.message || '保存失败，请重试' });
    }
  },
});
