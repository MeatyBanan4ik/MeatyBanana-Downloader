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
<title>Панель загрузчика</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{
  color-scheme:dark;
  --bg:#0b0e13;--surface:#141a22;--elevated:#1b232d;--text:#e7edf5;--muted:#8b98a8;
  --border:#ffffff14;--accent:#4c9dff;--good:#3ad07f;--bad:#ff6b6b;--warn:#f5b445;
  --shadow:0 1px 2px rgba(0,0,0,.4),0 8px 28px rgba(0,0,0,.35);
}
*{box-sizing:border-box}
body{
  font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,system-ui,sans-serif;
  margin:0;padding:20px 16px 40px;
  background:radial-gradient(120% 90% at 50% -10%,#141b26 0%,var(--bg) 60%) no-repeat,var(--bg);
  color:var(--text);-webkit-font-smoothing:antialiased;min-height:100vh;
}
.wrap{max-width:760px;margin:0 auto;display:flex;flex-direction:column;gap:16px}
header h1{font-size:22px;font-weight:700;margin:0;letter-spacing:-.01em}
header p{margin:4px 0 0;color:var(--muted);font-size:13px}
.error{display:none;background:color-mix(in srgb,var(--bad) 14%,transparent);
  color:var(--bad);border:1px solid color-mix(in srgb,var(--bad) 40%,transparent);
  border-radius:12px;padding:10px 14px;font-size:14px}
.error.show{display:block}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px}
.card{background:var(--surface);border:1px solid var(--border);
  border-radius:16px;padding:16px;box-shadow:var(--shadow);position:relative;overflow:hidden}
.card::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--accent)}
.card[data-k=success]::before{background:var(--good)}
.card[data-k=errors]::before{background:var(--bad)}
.card[data-k=queued]::before{background:var(--warn)}
.card .label{color:var(--muted);font-size:12px;font-weight:500;text-transform:uppercase;letter-spacing:.04em}
.card .n{font-size:30px;font-weight:750;margin-top:6px;font-variant-numeric:tabular-nums}
section{background:var(--surface);border:1px solid var(--border);
  border-radius:16px;padding:18px;box-shadow:var(--shadow)}
section h2{font-size:15px;font-weight:650;margin:0 0 14px}
form{display:flex;gap:10px;flex-wrap:wrap}
input,button{font:inherit;padding:11px 14px;border-radius:11px;border:1px solid var(--border)}
input{flex:1;min-width:180px;background:var(--elevated);color:inherit}
input::placeholder{color:var(--muted)}
input:focus{outline:none;border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 25%,transparent)}
button{border:0;cursor:pointer;font-weight:600;background:var(--accent);
  color:#0b0e13;transition:filter .15s,transform .05s}
button:hover{filter:brightness(1.08)}button:active{transform:translateY(1px)}
.msg{margin:10px 0 0;font-size:13px;color:var(--muted);min-height:1em}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.chip{display:inline-flex;align-items:center;gap:8px;background:var(--elevated);border:1px solid var(--border);
  border-radius:999px;padding:5px 6px 5px 13px;font-size:13px;font-variant-numeric:tabular-nums}
.chip .tag{color:var(--muted);font-size:11px;padding-right:7px}
.chip .x{background:transparent;border:0;padding:0;margin:0;width:20px;height:20px;border-radius:999px;
  display:inline-flex;align-items:center;justify-content:center;color:var(--muted);
  font-size:16px;line-height:1;cursor:pointer;transition:background .15s,color .15s}
.chip .x:hover{background:color-mix(in srgb,var(--bad) 22%,transparent);color:var(--bad)}
.scroll{overflow-x:auto;margin:0 -4px}
table{width:100%;border-collapse:collapse;font-size:13px;min-width:340px}
th{text-align:left;padding:9px 10px;color:var(--muted);
  font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.04em;border-bottom:1px solid var(--border)}
td{padding:10px;border-bottom:1px solid var(--border);vertical-align:middle}
tr:last-child td{border-bottom:0}
tbody tr:hover td{background:color-mix(in srgb,var(--accent) 8%,transparent)}
td.num{text-align:right;font-variant-numeric:tabular-nums}
td.id{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px}
.empty td{color:var(--muted);text-align:center;padding:18px}
.pill{display:inline-block;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;
  background:color-mix(in srgb,var(--muted) 18%,transparent);color:var(--muted)}
.pill.good{background:color-mix(in srgb,var(--good) 16%,transparent);color:var(--good)}
.pill.bad{background:color-mix(in srgb,var(--bad) 16%,transparent);color:var(--bad)}
.pill.warn{background:color-mix(in srgb,var(--warn) 18%,transparent);color:var(--warn)}
footer{text-align:center;font-size:12px;color:var(--muted)}
</style></head><body>
<main class="wrap">
<header><h1>Статистика загрузчика</h1><p>Обновляется автоматически каждые 10 секунд</p></header>
<div id="error" class="error"></div>
<div class="cards" id="cards"></div>
<section><h2>Добавить в allowlist</h2>
  <form id="allow"><input id="uid" inputmode="numeric" placeholder="Telegram user ID" required><button>Добавить</button></form>
  <p id="allowmsg" class="msg"></p><div id="allowed" class="chips"></div></section>
<section><h2>По пользователям и платформам</h2>
  <div class="scroll"><table><thead><tr><th>User ID</th><th>Платформа</th><th class="num">Запросы</th><th class="num">Успех</th><th class="num">Ошибки</th></tr></thead><tbody id="users"></tbody></table></div></section>
<section><h2>Последние запросы</h2>
  <div class="scroll"><table><thead><tr><th>Время</th><th>User</th><th>Платформа</th><th>Статус</th></tr></thead><tbody id="recent"></tbody></table></div></section>
<footer id="updated"></footer>
</main>
<script>
const tg=window.Telegram?.WebApp;tg?.ready();tg?.expand();
const init=tg?.initData||'';const headers={'X-Telegram-Init-Data':init};
const CARDS=[['total','Всего'],['success','Успешно'],['errors','Ошибки'],['queued','В очереди'],['active','В работе']];
const fmt=v=>(Number(v)||0).toLocaleString('ru-RU');
function cell(row,value,cls){const td=document.createElement('td');if(cls)td.className=cls;td.textContent=(value===null||value===undefined||value==='')?'—':value;row.append(td)}
function statusClass(status){const s=String(status||'').toLowerCase();
  if(/success|ok|done|готов|успеш/.test(s))return 'good';
  if(/error|fail|ошиб|отказ/.test(s))return 'bad';
  if(/queue|очеред|wait|pending|актив|work|работ/.test(s))return 'warn';return ''}
function emptyRow(tbody,cols,text){const r=document.createElement('tr');r.className='empty';const td=document.createElement('td');td.colSpan=cols;td.textContent=text;r.append(td);tbody.append(r)}
async function api(path,options={}){options.headers={...headers,...(options.headers||{})};const r=await fetch(path,options);if(!r.ok)throw new Error(await r.text());return r.json()}
async function load(){try{
  const [s,a]=await Promise.all([api('/api/stats'),api('/api/allowlist')]);
  const cards=document.getElementById('cards');cards.replaceChildren();
  for(const [k,n] of CARDS){const d=document.createElement('div');d.className='card';d.dataset.k=k;
    const l=document.createElement('div');l.className='label';l.textContent=n;
    const x=document.createElement('div');x.className='n';x.textContent=fmt(s.summary[k]);d.append(l,x);cards.append(d)}
  const allowed=document.getElementById('allowed');allowed.replaceChildren();
  for(const id of a.user_ids){const c=document.createElement('span');c.className='chip';
    const t=document.createElement('span');t.textContent=id;c.append(t);
    if(id===a.owner_id){const tag=document.createElement('span');tag.className='tag';tag.textContent='владелец';c.append(tag)}
    else{const b=document.createElement('button');b.type='button';b.className='x';b.title='Удалить';b.textContent='×';b.dataset.id=id;c.append(b)}
    allowed.append(c)}
  const users=document.getElementById('users');users.replaceChildren();
  if(!s.users.length)emptyRow(users,5,'Пока нет данных');
  for(const x of s.users){const r=document.createElement('tr');cell(r,x.user_id,'id');cell(r,x.platform);
    cell(r,fmt(x.requests),'num');cell(r,fmt(x.success),'num');cell(r,fmt(x.errors),'num');users.append(r)}
  const recent=document.getElementById('recent');recent.replaceChildren();
  if(!s.recent.length)emptyRow(recent,4,'Пока нет запросов');
  for(const x of s.recent){const r=document.createElement('tr');cell(r,x.created_at);cell(r,x.user_id,'id');cell(r,x.platform);
    const td=document.createElement('td');const p=document.createElement('span');p.className='pill '+statusClass(x.status);
    p.textContent=x.status??'—';td.append(p);r.append(td);recent.append(r)}
  document.getElementById('error').classList.remove('show');
  document.getElementById('updated').textContent='Обновлено: '+new Date().toLocaleTimeString('ru-RU');
}catch(e){const box=document.getElementById('error');box.textContent='Нет доступа или сервер недоступен: '+e.message;box.classList.add('show')}}
function confirmAction(text){return new Promise(res=>{try{if(tg&&tg.showConfirm){tg.showConfirm(text,ok=>res(ok));return}}catch(e){}res(window.confirm(text))})}
document.getElementById('allow').addEventListener('submit',async e=>{e.preventDefault();
  const msg=document.getElementById('allowmsg');
  try{const r=await api('/api/allowlist',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({user_id:Number(document.getElementById('uid').value)})});
    msg.textContent=r.added?'Добавлен ✓':'Уже был в списке';document.getElementById('uid').value='';load()}
  catch(x){msg.textContent=x.message}});
document.getElementById('allowed').addEventListener('click',async e=>{
  const b=e.target.closest('.x');if(!b)return;
  const id=b.dataset.id;const msg=document.getElementById('allowmsg');
  if(!await confirmAction('Удалить '+id+' из белого списка?'))return;
  try{const r=await api('/api/allowlist/'+encodeURIComponent(id),{method:'DELETE'});
    msg.textContent=r.removed?('Удалён '+id+' ✓'):'Пользователя не было в списке';load()}
  catch(x){msg.textContent=x.message}});
load();setInterval(load,10000);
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
                web.delete("/api/allowlist/{user_id}", self._remove_allowlist),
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
        return web.json_response(
            {"user_ids": self._allowlist.list_user_ids(), "owner_id": OWNER_USER_ID}
        )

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

    async def _remove_allowlist(self, request: web.Request) -> web.Response:
        await self._authorize(request)
        try:
            user_id = int(request.match_info["user_id"])
            removed = await self._allowlist.remove(OWNER_USER_ID, user_id)
        except (KeyError, TypeError, ValueError):
            raise web.HTTPBadRequest(text="invalid user_id") from None
        except ServiceError as exc:
            raise web.HTTPBadRequest(text=exc.user_message) from exc
        return web.json_response({"removed": removed, "user_id": user_id})
