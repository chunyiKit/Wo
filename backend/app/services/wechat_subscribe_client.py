"""微信订阅消息服务端客户端。密钥、access_token 和 openid 不返回小程序。

官方接口：稳定版 token + subscribe/send。仅在微信明确拒绝发送时允许重试，
网络超时、非 JSON 响应等结果不明的发送不会自动重发（上游无幂等键）。
"""

import asyncio
import time

import httpx


class WeChatSendError(Exception):
    def __init__(self, code: int | None = None, *, uncertain: bool = False):
        super().__init__(f"微信订阅消息失败（{code if code is not None else 'network'}）")
        self.code = code
        self.uncertain = uncertain


class WeChatSubscribeClient:
    def __init__(
        self,
        app_id: str,
        secret: str,
        *,
        timeout: float = 5,
        state: str = "formal",
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.app_id, self.secret = app_id, secret
        self.timeout, self.state, self.transport = timeout, state, transport
        self._token = ""
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def _post(self, path: str, data: dict, *, token: str = "", sending: bool = False) -> dict:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                response = await client.post(
                    "https://api.weixin.qq.com" + path,
                    json=data,
                    params={"access_token": token} if token else None,
                )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("invalid payload")
            code = int(payload.get("errcode") or 0)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise WeChatSendError() from exc
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise WeChatSendError(uncertain=sending) from exc
        if code:
            raise WeChatSendError(code)
        return payload

    async def access_token(self, *, refresh: bool = False) -> str:
        async with self._lock:
            if not refresh and self._token and time.monotonic() < self._expires_at:
                return self._token
            # 普通模式不会使其他 worker 的稳定版 token 失效。
            body = await self._post(
                "/cgi-bin/stable_token",
                {
                    "grant_type": "client_credential",
                    "appid": self.app_id,
                    "secret": self.secret,
                    "force_refresh": False,
                },
            )
            token = body.get("access_token")
            if not isinstance(token, str) or not token:
                raise WeChatSendError()
            try:
                expires = max(0, int(body.get("expires_in", 0)) - 60)
            except (ValueError, TypeError) as exc:
                raise WeChatSendError() from exc
            self._token, self._expires_at = token, time.monotonic() + expires
            return token

    async def send(self, *, openid: str, template_id: str, page: str, data: dict) -> None:
        payload = {
            "touser": openid,
            "template_id": template_id,
            "page": page,
            "data": data,
            "miniprogram_state": self.state,
            "lang": "zh_CN",
        }
        token = await self.access_token()
        for attempt in range(2):
            try:
                response = await self._post(
                    "/cgi-bin/message/subscribe/send", payload, token=token, sending=True
                )
                # 发送接口必须明确返回 errcode=0，空对象不能当作送达。
                if response.get("errcode") != 0:
                    raise WeChatSendError(uncertain=True)
                return
            except WeChatSendError as exc:
                if attempt or exc.code not in (40001, 40014, 42001):
                    raise
                token = await self.access_token(refresh=True)
