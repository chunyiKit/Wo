// 登录页：未知手机号先展开确认密码，用户再次提交后才注册并绑定微信。
const { bindWithPhone } = require('../../utils/auth');
const { trimPhone, checkPhone, checkPassword, checkConfirm } = require('../../utils/credential');

const app = getApp();

Page({
  data: {
    phone: '',
    password: '',
    confirm: '',
    registrationRequired: false,
    loading: false,
    error: '',
  },

  onPhoneInput(e) {
    if (this.data.loading) return;
    const phone = e.detail.value;
    const changed = trimPhone(phone) !== trimPhone(this.data.phone);
    const update = { phone, error: '' };
    if (changed) {
      update.registrationRequired = false;
      update.confirm = '';
    }
    this.setData(update);
  },

  onPasswordInput(e) {
    if (this.data.loading) return;
    this.setData({ password: e.detail.value, confirm: '', error: '' });
  },

  onConfirmInput(e) {
    if (this.data.loading) return;
    this.setData({ confirm: e.detail.value, error: '' });
  },

  /** 底部小字 → 注册页。用 navigateTo，因为用户很可能还会返回继续登录。 */
  goRegister() {
    if (this.data.loading) return;
    wx.navigateTo({ url: '/pages/register/register' });
  },

  async submit() {
    if (this.data.loading) return;

    const phone = trimPhone(this.data.phone);
    const { password, confirm, registrationRequired } = this.data;

    // 逐项拦下，只报第一个问题 —— 一次列一堆红字反而没人看。
    const invalid = checkPhone(phone) || checkPassword(password)
      || (registrationRequired ? checkConfirm(password, confirm) : '');
    if (invalid) {
      this.setData({ error: invalid });
      return;
    }

    this.setData({ loading: true, error: '' });
    wx.showLoading({ title: registrationRequired ? '正在注册' : '正在登录', mask: true });
    try {
      const res = await bindWithPhone(phone, password, registrationRequired);
      app.setToken(res.token);
      await app.refresh();
      wx.reLaunch({ url: '/pages/home/home' });
    } catch (e) {
      if (e.code === 'SESSION_CHANGED') return;
      if (e.code === 'REGISTRATION_REQUIRED') {
        this.setData({ registrationRequired: true, confirm: '', error: '' });
        return;
      }
      this.setData({ error: e.message || '登录失败，请稍后重试' });
    } finally {
      wx.hideLoading();
      this.setData({ loading: false });
    }
  },
});
