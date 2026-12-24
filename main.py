import os, asyncio, logging, json, time
import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks
from mcstatus import JavaServer

logging.basicConfig(level=logging.INFO)
TOKEN = os.getenv('DISCORD_TOKEN') or os.getenv('BOT_TOKEN') or os.getenv('TOKEN')
EGN_TOKEN = os.getenv('EGN_MCP_TOKEN')
SERVICE = os.getenv('EGN_SERVICE_ID', 'SRV-2036-A0D73F8E')
HOST = os.getenv('MC_HOST', '194.93.2.62')
PORT = int(os.getenv('MC_PORT', '25126'))
ADDRESS = f'{HOST}:{PORT}'
GUILD = int(os.getenv('DISCORD_GUILD_ID', '0'))
URL = 'https://api.my.egnetwork.ru/api/mcp'
lock = asyncio.Lock()
last_power = 0.0
panels = set()
startup_task = None
PANEL_FILE = 'panels.json'

async def egn(name, **args):
    payload = {'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':{'service_id':SERVICE, **args}}}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
        async with session.post(URL, json=payload, headers={'Authorization':f'Bearer {EGN_TOKEN}','Accept':'application/json, text/event-stream'}) as response:
            response.raise_for_status()
            if 'text/event-stream' in response.headers.get('Content-Type',''):
                data = None
                async for line in response.content:
                    if line.startswith(b'data:'):
                        candidate = json.loads(line[5:])
                        if candidate.get('id') == 1:
                            data = candidate
                            break
                if data is None: raise RuntimeError('No MCP response')
            else:
                data = await response.json(content_type=None)
    result = data.get('result', {})
    if 'error' in data or result.get('isError'): raise RuntimeError('EGN rejected request')
    if 'structuredContent' in result: return result['structuredContent']
    return json.loads(result['content'][0]['text'])

async def minecraft():
    try:
        return await asyncio.wait_for(JavaServer(HOST, PORT, timeout=5).async_status(), 8)
    except Exception:
        return None

async def panel():
    try:
        s = await egn('game_server_status')
    except Exception:
        return discord.Embed(title='NDNL Minecraft', description='⚠️ EGN недоступен. Статус неизвестен.', color=0xe5a032)
    state = s.get('state')
    labels = {'offline':'🔴 Выключен','starting':'🟡 Запускается','running':'🟢 Работает','stopping':'🟠 Останавливается'}
    game = await minecraft() if state == 'running' else None
    embed = discord.Embed(title='NDNL Minecraft', description=labels.get(state,'⚪ Неизвестный статус'), color=0x5865F2)
    embed.add_field(name='Адрес Java Edition',value=f'`{ADDRESS}`',inline=False)
    embed.add_field(name='Игроки',value=f'{game.players.online}/{game.players.max}' if game else ('0' if state=='offline' else 'Нет данных'))
    embed.add_field(name='Память',value=f"{s.get('memory_mb',0)} / {s.get('memory_limit_mb',0)} МБ")
    embed.add_field(name='CPU',value=f"{s.get('cpu_percent',0)}%")
    embed.add_field(name='Аптайм',value=f"{int(s.get('uptime_ms',0))//60000} мин")
    embed.set_footer(text='EGN • Обновление каждые 30 секунд')
    return embed

def allowed(i):
    return i.guild_id == GUILD

async def notify_start(channel, user_id, message):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        await asyncio.sleep(5)
        try:
            state = (await egn('game_server_status')).get('state')
            if state == 'running' and await minecraft() is not None:
                await channel.send(f'<@{user_id}> 🟢 Сервер запущен! Можно заходить.\nIP: `{ADDRESS}`', allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=user_id)]))
                if message:
                    await message.edit(embed=await panel(), view=Controls())
                return
        except discord.HTTPException:
            logging.exception('Startup notification failed')
            return
        except Exception:
            logging.warning('Startup check failed')
    try:
        await channel.send(f'<@{user_id}> ⚠️ За 3 минуты не удалось подтвердить запуск Minecraft. Проверь статус.', allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=user_id)]))
    except discord.HTTPException:
        logging.exception('Startup timeout notification failed')

async def power(i, signal):
    global last_power, startup_task
    if not allowed(i) or (signal != 'start' and not i.permissions.administrator):
        return await i.response.send_message('Недостаточно прав.',ephemeral=True)
    await i.response.defer(ephemeral=True)
    async with lock:
        try:
            if time.monotonic()-last_power < 30:
                return await i.followup.send('Подожди 30 секунд между командами.',ephemeral=True)
            if signal == 'start' and startup_task and not startup_task.done():
                return await i.followup.send('Запуск уже проверяется.', ephemeral=True)
            s = await egn('game_server_status')
            state = s.get('state')
            if (signal=='start' and state!='offline') or (signal!='start' and state!='running'):
                return await i.followup.send('Команда недоступна при текущем состоянии сервера.',ephemeral=True)
            last_power = time.monotonic()
            result = await egn('game_server_power',signal=signal)
            if not result.get('ok'): raise RuntimeError('Power not confirmed')
            if signal == 'start':
                startup_task = asyncio.create_task(notify_start(i.channel, i.user.id, i.message))
                await i.followup.send('🟡 Сервер запускается. Уведомлю, когда можно будет зайти.', ephemeral=True)
            else:
                if signal == 'stop' and startup_task and not startup_task.done():
                    startup_task.cancel()
                await i.followup.send('Команда принята EGN. Ожидай обновления статуса.',ephemeral=True)
        except Exception:
            await i.followup.send('EGN не подтвердил операцию. Проверь статус перед повтором.',ephemeral=True)

class Controls(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    async def interaction_check(self,i):
        if allowed(i): return True
        await i.response.send_message('Недоступно на этом сервере Discord.',ephemeral=True)
        return False
    @discord.ui.button(label='Запустить',style=discord.ButtonStyle.success,custom_id='ndnl:start')
    async def start(self,i,b): await power(i,'start')
    @discord.ui.button(label='Обновить статус',style=discord.ButtonStyle.primary,custom_id='ndnl:refresh')
    async def refresh(self,i,b):
        await i.response.defer()
        await i.edit_original_response(embed=await panel(),view=self)
    @discord.ui.button(label='IP сервера',style=discord.ButtonStyle.secondary,custom_id='ndnl:ip')
    async def ip(self,i,b): await i.response.send_message(f'`{ADDRESS}`',ephemeral=True)
    @discord.ui.button(label='Игроки',style=discord.ButtonStyle.secondary,custom_id='ndnl:players')
    async def players(self,i,b):
        await i.response.defer(ephemeral=True)
        g=await minecraft()
        if not g: msg='Сервер не отвечает на игровой запрос.'
        else:
            names=[discord.utils.escape_markdown(p.name) for p in (g.players.sample or [])]
            msg=f'Онлайн: {g.players.online}/{g.players.max}\n'+(', '.join(names) if names else 'Имена не предоставлены сервером.')
            if len(names)<g.players.online: msg+='\nСписок может быть неполным.'
        await i.followup.send(msg[:1900],ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
    @discord.ui.button(label='Остановить (админ)',style=discord.ButtonStyle.danger,custom_id='ndnl:stop',row=1)
    async def stop(self,i,b): await power(i,'stop')
    @discord.ui.button(label='Перезапустить (админ)',style=discord.ButtonStyle.secondary,custom_id='ndnl:restart',row=1)
    async def restart(self,i,b): await power(i,'restart')

def save_panels():
    with open(PANEL_FILE+'.tmp','w') as f: json.dump(list(panels),f)
    os.replace(PANEL_FILE+'.tmp',PANEL_FILE)

class Client(discord.Client):
    async def setup_hook(self):
        self.add_view(Controls())
        try:
            with open(PANEL_FILE) as f: panels.update(tuple(x) for x in json.load(f))
        except (OSError,ValueError): pass
        await tree.sync()
        refresh_panels.start()

client=Client(intents=discord.Intents.default(),allowed_mentions=discord.AllowedMentions.none())
tree=app_commands.CommandTree(client)

@tasks.loop(seconds=30)
async def refresh_panels():
    if not panels: return
    embed=await panel()
    for channel_id,message_id in list(panels):
        try:
            channel=client.get_channel(channel_id) or await client.fetch_channel(channel_id)
            if getattr(getattr(channel,'guild',None),'id',None)!=GUILD: continue
            await channel.get_partial_message(message_id).edit(embed=embed,view=Controls())
        except discord.NotFound:
            panels.discard((channel_id,message_id)); save_panels()
        except discord.HTTPException: pass

@refresh_panels.before_loop
async def before_refresh(): await client.wait_until_ready()

@tree.command(name='panel',description='Создать панель Minecraft')
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def show_panel(i:discord.Interaction):
    if not allowed(i): return await i.response.send_message('Недоступно.',ephemeral=True)
    await i.response.defer()
    m=await i.followup.send(embed=await panel(),view=Controls(),wait=True)
    panels.add((m.channel.id,m.id)); save_panels()

@tree.command(name='status',description='Проверить Minecraft')
async def show_status(i:discord.Interaction):
    if not allowed(i): return await i.response.send_message('Недоступно.',ephemeral=True)
    await i.response.defer(ephemeral=True)
    await i.followup.send(embed=await panel(),ephemeral=True)

@tree.command(name='ip',description='Адрес Minecraft')
async def show_ip(i:discord.Interaction):
    await i.response.send_message(f'`{ADDRESS}`' if allowed(i) else 'Недоступно.',ephemeral=True)

if __name__=='__main__':
    if not TOKEN or not EGN_TOKEN or not GUILD: raise SystemExit('Set DISCORD_TOKEN, EGN_MCP_TOKEN and DISCORD_GUILD_ID')
    client.run(TOKEN)
