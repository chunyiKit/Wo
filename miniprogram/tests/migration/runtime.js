const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../..');
const plain = (v) => JSON.parse(JSON.stringify(v));
const flush = () => new Promise(setImmediate);

// 独立运行真实页面与公共请求层，不调用线上服务。
function runtime() {
  const storage = new Map(), requests = [], patches = [], navigations = [], toasts = [], modules = new Map(), timers = new Map();
  let timerId = 0;
  const app = { globalData: { user: { id: 'user' }, family: { id: 'family' } } };
  const wx = {
    getStorageSync: (key) => storage.get(key), setStorageSync: (key, value) => storage.set(key, value),
    removeStorageSync: (key) => storage.delete(key),
    request(o) {
      requests.push(o);
      if (o.url.endsWith('/wechat-subscriptions') && this.subscriptionConfig !== undefined) {
        queueMicrotask(() => reply(o, this.subscriptionConfig));
      } else if (this.handler) queueMicrotask(() => this.handler(o));
    },
    navigateTo(o) { navigations.push(o.url); if (o.success) queueMicrotask(o.success); },
    redirectTo: (o) => navigations.push(o.url),
    navigateBack() { navigations.push('back'); },
    showToast: (o) => toasts.push(o),
    showModal(o) { this.modal = o; },
    requestSubscribeMessage(o) { this.subscription = o; this.subscriptionCalls = (this.subscriptionCalls || 0) + 1; },
    setNavigationBarTitle() {}, stopPullDownRefresh() {},
  };
  let definition;
  const context = vm.createContext({ wx, getApp: () => app, Page: (p) => { definition = p; }, console,
    setTimeout(fn, delay) { timers.set(++timerId, { fn, delay }); return timerId; }, clearTimeout(id) { timers.delete(id); } });
  function load(name, parent = path.join(root, 'app.js')) {
    let file = path.resolve(path.dirname(parent), name);
    if (!path.extname(file)) file += '.js';
    if (modules.has(file)) return modules.get(file).exports;
    const module = { exports: {} }; modules.set(file, module);
    vm.runInContext('(function(require,module,exports){' + fs.readFileSync(file, 'utf8') + '\n})', context, { filename: file })(
      (dep) => load(dep, file), module, module.exports);
    return module.exports;
  }
  const session = load('./utils/session'); session.setToken('test-session');
  return {
    app, wx, requests, patches, navigations, toasts, session, load, timers,
    page(name) {
      load(name); const instance = { ...definition, data: plain(definition.data) };
      instance.setData = (patch) => {
        patches.push(plain(patch));
        for (const [key, value] of Object.entries(patch)) {
          const parts = key.replace(/\[(\d+)\]/g, '.$1').split('.');
          let target = instance.data;
          for (const part of parts.slice(0, -1)) target = target[part];
          target[parts.at(-1)] = value;
        }
      };
      return instance;
    },
  };
}
function reply(o, data, status = 200) {
  o.success({ statusCode: status, data: status < 400 ? { success: true, data }
    : { success: false, error: { code: 'TEST_ERROR', message: '测试请求失败' } } });
}
const input = (value) => ({ detail: { value } });
const tap = (dataset) => ({ currentTarget: { dataset } });
module.exports = { runtime, reply, plain, flush, input, tap };
