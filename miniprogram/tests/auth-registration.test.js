const test = require('node:test');
const assert = require('node:assert/strict');
const { runtime, reply, flush } = require('./helpers/runtime');

const PHONE = '13900000001';
const PASSWORD = 'synthetic-password';

function credentials(page) {
  page.onPhoneInput({ detail: { value: PHONE } });
  page.onPasswordInput({ detail: { value: PASSWORD } });
}

function fail(request, code, message, statusCode = 409) {
  request.success({ statusCode, data: { success: false, error: { code, message } } });
}

async function unknownPhone(r, page) {
  const pending = page.submit();
  r.logins.at(-1).success({ code: 'login-only-code' });
  await flush();
  fail(r.requests.at(-1), 'REGISTRATION_REQUIRED', '请确认密码');
  await pending;
}

test('新手机号先展开第三行，两次密码一致后用新微信 code 显式注册', async () => {
  const r = runtime(); const page = r.page('./pages/bind/bind');
  r.app.refresh = async () => {};
  credentials(page);
  await unknownPhone(r, page);
  assert.equal(r.requests[0].data.register, false);
  assert.equal(r.app.getToken(), ''); assert.equal(r.navigations.length, 0);
  assert.equal(page.data.registrationRequired, true);
  assert.equal(page.data.phone, PHONE); assert.equal(page.data.password, PASSWORD);
  assert.equal(page.data.confirm, ''); assert.equal(page.data.loading, false);
  assert.equal(r.wx.loading, false);

  await page.submit();
  assert.equal(page.data.error, '请再次输入密码');
  page.onConfirmInput({ detail: { value: 'different-password' } });
  await page.submit();
  assert.equal(page.data.error, '两次输入的密码不一致');
  assert.equal(r.requests.length, 1); assert.equal(r.logins.length, 1);

  page.onConfirmInput({ detail: { value: PASSWORD } });
  const registered = page.submit();
  assert.equal(r.logins.length, 2);
  r.logins[1].success({ code: 'fresh-register-code' }); await flush();
  assert.equal(r.requests[1].data.register, true);
  assert.equal(r.requests[1].data.code, 'fresh-register-code');
  assert.equal(r.requests[1].data.password, PASSWORD);
  assert.equal(Object.hasOwn(r.requests[1].data, 'confirm'), false);
  reply(r.requests[1], { token: 'new-account-token', is_new: true }); await registered;
  assert.equal(r.app.getToken(), 'new-account-token');
  assert.deepEqual(r.navigations, ['/pages/home/home']);
});

test('已有账号直接登录，不展开确认密码', async () => {
  const r = runtime(); const page = r.page('./pages/bind/bind');
  r.app.refresh = async () => {};
  credentials(page);
  const pending = page.submit();
  r.logins[0].success({ code: 'existing-account' }); await flush();
  assert.equal(r.requests[0].data.register, false);
  reply(r.requests[0], { token: 'existing-token', is_new: false }); await pending;
  assert.equal(page.data.registrationRequired, false);
  assert.equal(r.app.getToken(), 'existing-token');
  assert.deepEqual(r.navigations, ['/pages/home/home']);
});

test('密码错误和网络失败保持登录模式，允许重试', async () => {
  const r = runtime(); const page = r.page('./pages/bind/bind'); credentials(page);
  let pending = page.submit();
  r.logins[0].success({ code: 'wrong-password' }); await flush();
  fail(r.requests[0], 'UNAUTHORIZED', '手机号或密码错误', 401); await pending;
  assert.equal(page.data.registrationRequired, false);
  assert.equal(page.data.error, '手机号或密码错误');
  pending = page.submit();
  r.logins[1].success({ code: 'retry' }); await flush();
  r.requests[1].fail({ errMsg: 'offline' }); await pending;
  assert.equal(page.data.registrationRequired, false);
  assert.equal(page.data.loading, false); assert.equal(r.wx.loading, false);
  assert.equal(r.app.getToken(), '');
});

test('手机号改变后清空确认步骤，修改密码后必须重新确认', async () => {
  const r = runtime(); const page = r.page('./pages/bind/bind'); credentials(page);
  await unknownPhone(r, page);
  page.onConfirmInput({ detail: { value: PASSWORD } });
  page.onPasswordInput({ detail: { value: 'changed-password' } });
  assert.equal(page.data.confirm, ''); assert.equal(page.data.registrationRequired, true);
  page.onConfirmInput({ detail: { value: 'changed-password' } });
  page.onPhoneInput({ detail: { value: '13800000002' } });
  assert.equal(page.data.registrationRequired, false); assert.equal(page.data.confirm, '');
  const pending = page.submit();
  r.logins[1].success({ code: 'different-phone' }); await flush();
  assert.equal(r.requests[1].data.register, false);
  assert.equal(r.requests[1].data.phone, '13800000002');
  fail(r.requests[1], 'UNAUTHORIZED', '密码错误', 401); await pending;
});

test('登录等待中阻止重复提交和修改手机号，迟到状态不会带入其他号码', async () => {
  const r = runtime(); const page = r.page('./pages/bind/bind'); credentials(page);
  const pending = page.submit(); await page.submit();
  page.onPhoneInput({ detail: { value: '13800000002' } });
  page.onPasswordInput({ detail: { value: 'changed-password' } });
  assert.equal(r.logins.length, 1); assert.equal(page.data.phone, PHONE);
  assert.equal(page.data.password, PASSWORD);
  r.logins[0].success({ code: 'one-request' }); await flush();
  fail(r.requests[0], 'REGISTRATION_REQUIRED', '请确认密码'); await pending;
  assert.equal(page.data.registrationRequired, true);
  assert.equal(r.requests.length, 1);
});

test('注册网络失败保留确认步骤，重试仍显式注册', async () => {
  const r = runtime(); const page = r.page('./pages/bind/bind'); credentials(page);
  await unknownPhone(r, page);
  page.onConfirmInput({ detail: { value: PASSWORD } });
  let pending = page.submit();
  r.logins[1].success({ code: 'register' }); await flush();
  r.requests[1].fail({ errMsg: 'offline' }); await pending;
  assert.equal(page.data.registrationRequired, true); assert.equal(page.data.confirm, PASSWORD);
  pending = page.submit();
  r.logins[2].success({ code: 'register-retry' }); await flush();
  assert.equal(r.requests[2].data.register, true);
  fail(r.requests[2], 'RATE_LIMIT', '稍后再试', 429); await pending;
  assert.equal(page.data.loading, false);
});

test('换号后的旧未注册响应不能展开确认步骤', async () => {
  const r = runtime(); const page = r.page('./pages/bind/bind'); credentials(page);
  const pending = page.submit();
  r.logins[0].success({ code: 'old-session' }); await flush();
  r.app.setToken('other-account');
  fail(r.requests[0], 'REGISTRATION_REQUIRED', '请确认密码'); await pending;
  assert.equal(page.data.registrationRequired, false); assert.equal(page.data.error, '');
  assert.equal(r.app.getToken(), 'other-account');
});

test('独立注册页校验一致后显式允许注册', async () => {
  const r = runtime(); const page = r.page('./pages/register/register');
  r.app.refresh = async () => {};
  credentials(page);
  await page.submit(); assert.equal(r.logins.length, 0);
  page.onConfirmInput({ detail: { value: PASSWORD } });
  const pending = page.submit();
  r.logins[0].success({ code: 'register-page-code' }); await flush();
  assert.equal(r.requests[0].data.register, true);
  reply(r.requests[0], { token: 'registered-token', is_new: true }); await pending;
  assert.equal(r.app.getToken(), 'registered-token');
});
