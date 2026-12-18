// 在真实页面模块上替换微信 SDK，覆盖异步请求与会话边界。
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ROOT = path.resolve(__dirname, '../..');
const flush = () => new Promise(setImmediate);
const plain = (value) => JSON.parse(JSON.stringify(value));

function runtime(storage = new Map()) {
  const requests = [], uploads = [], logins = [], toasts = [], navigations = [];
  const modules = new Map();
  const patches = [];
  let app, page;
  const wx = {
    getStorageSync: (key) => storage.get(key),
    setStorageSync: (key, value) => storage.set(key, value),
    removeStorageSync: (key) => storage.delete(key),
    request(o) { requests.push(o); if (this.handleRequest) queueMicrotask(() => this.handleRequest(o)); },
    uploadFile(o) { uploads.push(o); return { onProgressUpdate() {} }; },
    login: (o) => logins.push(o),
    showToast: (o) => toasts.push(o),
    reLaunch: (o) => navigations.push(o.url),
    navigateBack() {}, switchTab() {}, redirectTo() {},
    navigateTo(o) { navigations.push(o.url); },
    setNavigationBarTitle() {}, stopPullDownRefresh() {}, hideKeyboard() {},
    showLoading() { this.loading = true; }, hideLoading() { this.loading = false; },
    showModal(o) { this.modal = o; if (this.handleModal) this.handleModal(o); },
    showActionSheet(o) { this.actionSheet = o; if (this.handleActionSheet) this.handleActionSheet(o); },
    chooseMedia(o) { this.choose = o; if (this.handleChoose) this.handleChoose(o); },
    previewImage(o) { this.preview = o; },
  };
  const context = vm.createContext({
    wx, console, queueMicrotask, setTimeout() {},
    App: (o) => { app = o; }, Page: (o) => { page = o; }, getApp: () => app,
  });
  function load(relative, parent = path.join(ROOT, 'app.js')) {
    let filename = path.resolve(path.dirname(parent), relative);
    if (!path.extname(filename)) filename += '.js';
    if (modules.has(filename)) return modules.get(filename).exports;
    const module = { exports: {} };
    modules.set(filename, module);
    const run = vm.runInContext(
      '(function(require,module,exports){' + fs.readFileSync(filename, 'utf8') + '\n})',
      context, { filename }
    );
    run((name) => load(name, filename), module, module.exports);
    return module.exports;
  }
  load('./app'); app.onLaunch();
  return {
    wx, app, storage, requests, uploads, logins, toasts, navigations, patches,
    load,
    page(relative) {
      load(relative);
      const instance = { ...page, data: plain(page.data) };
      instance.setData = (patch) => { patches.push(plain(patch)); Object.assign(instance.data, patch); };
      return instance;
    },
  };
}

function reply(request, data, statusCode = 200) {
  const body = statusCode < 400
    ? { success: true, data }
    : { success: false, error: { message: 'failure', code: 'UNAUTHORIZED', details: { session_invalid: true } } };
  request.success({ statusCode, data: request.filePath ? JSON.stringify(body) : body });
}

module.exports = { runtime, reply, flush, plain };
