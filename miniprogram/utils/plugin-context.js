// 每个插件页面固定家庭与会话；离开、换号或切换家庭后停止读写。
const { request, requestWithMeta, upload } = require('./request');
const { baseUrl } = require('./config');
const { snapshot, isCurrent, staleSessionError } = require('./session');

function pluginContext(query, pluginId) {
  const family = getApp().globalData.family;
  const familyId = (query && query.familyId) || (family && family.id) || '';
  const scope = snapshot();
  const images = new Map();
  let alive = true;
  const active = () => {
    const current = getApp().globalData.family;
    return alive && isCurrent(scope) && !!familyId && !!current && current.id === familyId;
  };
  return {
    familyId, active,
    close() { alive = false; images.clear(); },
    request(path, method = 'GET', data) {
      if (!active()) return Promise.reject(staleSessionError());
      return request({ sessionScope: scope,
        url: `/families/${encodeURIComponent(familyId)}/plugins/${pluginId}${path}`, method, data });
    },
    requestWithMeta(path) {
      if (!active()) return Promise.reject(staleSessionError());
      return requestWithMeta({ sessionScope: scope,
        url: `/families/${encodeURIComponent(familyId)}/plugins/${pluginId}${path}` });
    },
    members() {
      if (!active()) return Promise.reject(staleSessionError());
      return request({ sessionScope: scope, url: `/families/${encodeURIComponent(familyId)}/members` });
    },
    upload(path, filePath, formData) {
      if (!active()) return Promise.reject(staleSessionError());
      return upload({ sessionScope: scope, filePath, formData,
        url: `/families/${encodeURIComponent(familyId)}/plugins/${pluginId}${path}` });
    },
    // image 组件不能带鉴权头。只下载当前家庭的同源资源，再把临时文件交给 image。
    image(path) {
      if (!active()) return Promise.reject(staleSessionError());
      const prefix = '/api/v1/families/' + encodeURIComponent(familyId) + '/';
      if (typeof path !== 'string' || !path.startsWith(prefix)) return Promise.resolve('');
      const resource = path.slice(prefix.length);
      const ordinary = /^[a-zA-Z0-9/-]+(?:\?v=\d+)?$/.test(resource);
      // 片库只允许后端已校验的 TMDB 图片路径；不放开任意 URL 或查询参数。
      const moviePoster = pluginId === 'movie' && /^plugins\/movie\/discover\/poster\?path=%2F[\w-]+\.(?:jpg|jpeg|png|webp)$/i.test(resource);
      if (!ordinary && !moviePoster) return Promise.resolve('');
      if (images.has(path)) return images.get(path);
      const pending = new Promise((resolve, reject) => wx.downloadFile({
        url: baseUrl + path, header: { Authorization: 'Bearer ' + scope.token }, timeout: 15000,
        success(r) {
          if (!active()) { reject(staleSessionError()); return; }
          if (r.statusCode === 200 && r.tempFilePath) resolve(r.tempFilePath);
          else reject(new Error('图片加载失败'));
        },
        fail() { reject(new Error('图片加载失败')); },
      })).catch((e) => { images.delete(path); throw e; });
      images.set(path, pending);
      return pending;
    },
    open(path, id) {
      if (!active()) return;
      const url = `/${path}?familyId=${encodeURIComponent(familyId)}` + (id ? '&id=' + encodeURIComponent(id) : '');
      wx.navigateTo({ url, fail() { wx.showToast({ title: '打开失败，请重试', icon: 'none' }); } });
    },
  };
}

function confirm(options) {
  return new Promise((resolve) => wx.showModal(Object.assign({}, options, {
    success: (r) => resolve(!!r.confirm), fail: () => resolve(false),
  })));
}

function returnTo(path, familyId) {
  const url = `/${path}?familyId=${encodeURIComponent(familyId)}`;
  wx.navigateBack({ fail() { wx.redirectTo({ url }); } });
}

module.exports = { pluginContext, confirm, returnTo };
