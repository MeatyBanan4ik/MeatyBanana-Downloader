from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

from aiohttp import web

from src.config import OWNER_USER_ID
from src.domain import ServiceError
from src.services.allowlist import AllowlistService
from src.services.statistics import StatisticsService

WEB_APP_HTML = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{color-scheme:light dark}body{font:15px system-ui;margin:0;padding:16px;background:var(--tg-theme-bg-color,#101418);color:var(--tg-theme-text-color,#eee)}
h1{font-size:22px}.cards{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}.card,section{background:var(--tg-theme-secondary-bg-color,#1b2229);border-radius:12px;padding:14px;margin-bottom:12px}.n{font-size:26px;font-weight:700}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:8px 4px;border-bottom:1px solid #ffffff18}input,button{font:inherit;padding:10px;border-radius:9px;border:0}input{width:60%;background:var(--tg-theme-bg-color,#111);color:inherit}button{background:var(--tg-theme-button-color,#2481cc);color:var(--tg-theme-button-text-color,#fff)}.error{color:#ff6b6b}
</style></head><body>
<h1>Статистика загрузчика</h1><div id="error" class="error"></div><div class="cards" id="cards"></div>
<section><h2>Добавить в allowlist</h2><form id="allow"><input id="uid" inputmode="numeric" placeholder="Telegram user ID" required><button>Добавить</button></form><p id="allowmsg"></p><div id="allowed"></div></section>
<section><h2>По пользователям и платформам</h2><table><thead><tr><th>User ID</th><th>Платформа</th><th>Запросы</th><th>Успех</th><th>Ошибки</th></tr></thead><tbody id="users"></tbody></table></section>
<section><h2>Последние запросы</h2><table><thead><tr><th>Время</th><th>User</th><th>Платформа</th><th>Статус</th></tr></thead><tbody id="recent"></tbody></table></section>
<script>
const tg=window.Telegram?.WebApp;tg?.ready();tg?.expand();const init=tg?.initData||'';const headers={'X-Telegram-Init-Data':init};
function cell(row,value){const td=document.createElement('td');td.textContent=value??'—';row.append(td)}
async function api(path,options={}){options.headers={...headers,...(options.headers||{})};const r=await fetch(path,options);if(!r.ok)throw new Error(await r.text());return r.json()}
async function load(){try{const [s,a]=await Promise.all([api('/api/stats'),api('/api/allowlist')]);const names={total:'Всего',success:'Успешно',errors:'Ошибки',queued:'В очереди',active:'В работе'};const cards=document.getElementById('cards');cards.replaceChildren();for(const [k,n] of Object.entries(names)){const d=document.createElement('div');d.className='card';const v=s.summary[k]||0;d.textContent=n+' ';const x=document.createElement('div');x.className='n';x.textContent=v;d.append(x);cards.append(d)}document.getElementById('allowed').textContent='Разрешены: '+a.user_ids.join(', ');const users=document.getElementById('users');users.replaceChildren();for(const x of s.users){const r=document.createElement('tr');[x.user_id,x.platform,x.requests,x.success,x.errors].forEach(v=>cell(r,v));users.append(r)}const recent=document.getElementById('recent');recent.replaceChildren();for(const x of s.recent){const r=document.createElement('tr');[x.created_at,x.user_id,x.platform,x.status].forEach(v=>cell(r,v));recent.append(r)}}catch(e){document.getElementById('error').textContent='Нет доступа или сервер недоступен: '+e.message}}
document.getElementById('allow').addEventListener('submit',async e=>{e.preventDefault();try{const r=await api('/api/allowlist',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({user_id:Number(document.getElementById('uid').value)})});document.getElementById('allowmsg').textContent=r.added?'Добавлен':'Уже был в списке';load()}catch(x){document.getElementById('allowmsg').textContent=x.message}});load();setInterval(load,10000);
</script></body></html>"""


def validate_telegram_init_data(
    init_data: str, bot_token: str, *, max_age_seconds: int = 3600
) -> int | None:
    try:
        values = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
        received_hash = values.pop("hash")
        auth_date = int(values["auth_date"])
        now = int(time.time())
        if auth_date > now + 60 or now - auth_date > max_age_seconds:
            return None
        check_string = "\n".join(f"{key}={values[key]}" for key in sorted(values))
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(received_hash, expected):
            return None
        user = json.loads(values["user"])
        return int(user["id"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


class OwnerWebUI:
    def __init__(
        self,
        statistics: StatisticsService,
        allowlist: AllowlistService,
        bot_token: str,
        host: str,
        port: int,
        *,
        require_telegram_auth: bool = True,
    ) -> None:
        self._statistics = statistics
        self._allowlist = allowlist
        self._bot_token = bot_token
        self._host = host
        self._port = port
        self._require_telegram_auth = require_telegram_auth
        self._runner: web.AppRunner | None = None

    async def start(self) -> None:
        app = web.Application(client_max_size=16 * 1024)
        app.add_routes(
            [
                web.get("/", self._index),
                web.get("/health", self._health),
                web.get("/api/stats", self._stats),
                web.get("/api/allowlist", self._get_allowlist),
                web.post("/api/allowlist", self._add_allowlist),
            ]
        )
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, self._host, self._port).start()

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()

    async def _authorize(self, request: web.Request) -> None:
        if not self._require_telegram_auth:
            return
        init_data = request.headers.get("X-Telegram-Init-Data", "")
        if validate_telegram_init_data(init_data, self._bot_token) != OWNER_USER_ID:
            raise web.HTTPUnauthorized(text="owner authorization required")

    async def _index(self, _request: web.Request) -> web.Response:
        return web.Response(text=WEB_APP_HTML, content_type="text/html")

    async def _health(self, _request: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def _stats(self, request: web.Request) -> web.Response:
        await self._authorize(request)
        return web.json_response(await self._statistics.snapshot())

    async def _get_allowlist(self, request: web.Request) -> web.Response:
        await self._authorize(request)
        return web.json_response({"user_ids": self._allowlist.list_user_ids()})

    async def _add_allowlist(self, request: web.Request) -> web.Response:
        await self._authorize(request)
        try:
            payload = await request.json()
            user_id = int(payload["user_id"])
            added = await self._allowlist.add(OWNER_USER_ID, user_id)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            raise web.HTTPBadRequest(text="invalid user_id") from None
        except ServiceError as exc:
            raise web.HTTPBadRequest(text=exc.user_message) from exc
        return web.json_response({"added": added, "user_id": user_id})
