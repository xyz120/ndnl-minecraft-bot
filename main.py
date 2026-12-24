import os
import asyncio
import discord
from discord import app_commands
from mcstatus import JavaServer

HOST=os.getenv('MC_HOST','NDNLnever.aternos.me')
PORT=int(os.getenv('MC_PORT','18406'))
ADDRESS=f'{HOST}:{PORT}'
TOKEN=os.getenv('DISCORD_TOKEN') or os.getenv('BOT_TOKEN') or os.getenv('TOKEN')

async def status():
    try:
        result=await asyncio.wait_for(JavaServer(HOST,PORT,timeout=5).async_status(),timeout=8)
        return f'🟢 Онлайн — {result.players.online}/{result.players.max}'
    except Exception:
        return '🔴 Сервер недоступен или не отвечает'

async def panel():
    embed=discord.Embed(title='NDNL Minecraft',description=await status(),color=0x5865F2)
    embed.add_field(name='Адрес Java Edition',value=f'`{ADDRESS}`',inline=False)
    embed.set_footer(text='Запуск выполняется в официальной панели Aternos')
    return embed

class Controls(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(label='Открыть запуск Aternos',url='https://aternos.org/server/'))
    @discord.ui.button(label='Обновить статус',style=discord.ButtonStyle.primary,custom_id='ndnl:refresh')
    async def refresh(self,interaction:discord.Interaction,button:discord.ui.Button):
        await interaction.response.defer()
        await interaction.edit_original_response(embed=await panel(),view=self)
    @discord.ui.button(label='IP сервера',style=discord.ButtonStyle.secondary,custom_id='ndnl:ip')
    async def ip(self,interaction:discord.Interaction,button:discord.ui.Button):
        await interaction.response.send_message(f'`{ADDRESS}`',ephemeral=True)

class Client(discord.Client):
    async def setup_hook(self):
        self.add_view(Controls())
        await tree.sync()

client=Client(intents=discord.Intents.default())
tree=app_commands.CommandTree(client)

@tree.command(name='panel',description='Создать панель Minecraft')
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def show_panel(interaction:discord.Interaction):
    await interaction.response.defer()
    await interaction.followup.send(embed=await panel(),view=Controls())

@tree.command(name='status',description='Проверить Minecraft')
async def show_status(interaction:discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    await interaction.followup.send(await status(),ephemeral=True)

@tree.command(name='ip',description='Адрес Minecraft')
async def show_ip(interaction:discord.Interaction):
    await interaction.response.send_message(f'`{ADDRESS}`',ephemeral=True)

if not TOKEN:
    raise SystemExit('Set DISCORD_TOKEN or BOT_TOKEN in hosting environment')
client.run(TOKEN)
