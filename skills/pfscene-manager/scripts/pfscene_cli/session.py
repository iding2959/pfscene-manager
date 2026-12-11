"""会话层：登录、CSRF、Cookie、GET/POST。

为什么需要它：这版 pfSense（2.7.2）**没有装 RESTAPI 包**，`/api/v2/*` 直接 404，
能改配置的唯一通道就是 WebGUI 表单。WebGUI 有两道隐形门槛，不封在这里就会到处踩：

1. csrf-magic：每个 POST 必须带**当前页面**的 `__csrf_magic`（带时间戳，跨页复用会失败）
2. `usepost` 链接（删除/启停）在前端被 jQuery 改写成 POST，直接用 GET 打过去只会拿到列表页
"""

import http.cookiejar
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

from . import PageError
from .config import Config
from . import dom

USER_AGENT = "pfscene-manager/0.1 (+python-urllib)"
LOGIN_PATH = "/"
NAT_PAGE = "/firewall_nat.php"


class Session:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._logged_in = False
        self._jar = http.cookiejar.CookieJar()
        handlers: List[urllib.request.BaseHandler] = [
            urllib.request.HTTPCookieProcessor(self._jar),
        ]
        if cfg.verify:
            handlers.append(urllib.request.HTTPSHandler())
        else:
            # pfSense 出厂自签证书：默认不校验，否则每个调用都要用户手工加参数
            handlers.append(
                urllib.request.HTTPSHandler(context=ssl._create_unverified_context())
            )
        self._opener = urllib.request.build_opener(*handlers)

    # ------------------------------------------------------------ 底层请求

    def _request(self, path: str, data: Optional[Dict[str, str]] = None) -> Tuple[int, str, str]:
        if not path.startswith("/"):
            path = "/" + path
        url = self.cfg.url + path
        body = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
        request = urllib.request.Request(url, data=body, method="POST" if body else "GET")
        request.add_header("User-Agent", USER_AGENT)
        if body:
            request.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with self._opener.open(request, timeout=self.cfg.timeout) as response:
                html = response.read().decode("utf-8", "replace")
                return response.status, response.geturl(), html
        except urllib.error.HTTPError as exc:
            snippet = exc.read().decode("utf-8", "replace")[:200]
            raise PageError(f"{path} -> HTTP {exc.code}: {snippet}") from exc
        except urllib.error.URLError as exc:
            raise PageError(f"{self.cfg.url}{path} 不可达: {exc.reason}") from exc
        except TimeoutError as exc:
            raise PageError(f"{self.cfg.url}{path} 超时（{self.cfg.timeout}s）") from exc

    # ------------------------------------------------------------ 会话

    def login(self) -> None:
        if self._logged_in:
            return
        _, _, login_html = self._request(LOGIN_PATH)
        token = dom.csrf_token(login_html)
        if not token:
            raise PageError(
                "登录页里找不到 __csrf_magic：地址可能不是 pfSense，或被反代改写过"
            )
        _, _, html = self._request(
            LOGIN_PATH,
            {
                "usernamefld": self.cfg.username,
                "passwordfld": self.cfg.password,
                "login": "Login",
                "__csrf_magic": token,
            },
        )
        if not self._is_logged_in(html):
            # 再取一次首页：登录成功后 POST 会 302，个别版本这里返回的是跳转前的空页
            _, _, html = self._request("/index.php")
        if not self._is_logged_in(html):
            raise PageError(
                "登录失败：用户名/口令被拒，或该账号没有 WebGUI 权限。"
                "注意 pfSense 连续失败会触发 webConfigurator 锁定，别反复重试。"
            )
        self._logged_in = True

    @staticmethod
    def _is_logged_in(html: str) -> bool:
        low = html.lower()
        if "logout" in low or "仪表大厅" in html or "dashboard" in low:
            # 已登录的页面一定带登出入口；登录页永远没有
            return "passwordfld" not in low
        return False

    def get(self, path: str) -> str:
        self.login()
        _, final_url, html = self._request(path)
        self._guard(final_url, html, path)
        return html

    def post(self, path: str, fields: Dict[str, str]) -> Tuple[str, str]:
        """返回 (最终 URL, HTML)。调用方用最终 URL 判断「保存成功」还是「表单被退回」。"""
        self.login()
        _, final_url, html = self._request(path, fields)
        self._guard(final_url, html, path)
        return final_url, html

    def post_form(self, path: str, fields: Dict[str, str]) -> Tuple[str, str]:
        """带 CSRF 的 POST：从目标页面现取 token 再提交，避免用到过期 token。"""
        page = self.get(path)
        payload = dict(fields)
        payload["__csrf_magic"] = dom.csrf_token(page)
        if not payload["__csrf_magic"]:
            raise PageError(f"{path} 页面缺少 __csrf_magic，无法提交表单")
        return self.post(path, payload)

    @staticmethod
    def _guard(final_url: str, html: str, path: str) -> None:
        """会话中途失效时 pfSense 会 302 回登录页，继续解析只会得到莫名其妙的空表格。"""
        if "/index.php" in final_url and "passwordfld" in html:
            raise PageError(f"{path} -> 会话失效（被重定向回登录页），请重试")
        if "CSRF validation failed" in html or "CSRF 验证失败" in html:
            raise PageError(f"{path} -> CSRF 校验失败：token 已过期，重试即可")