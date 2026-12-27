import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import requests

from bot.commands import catAPI
from bot.events import on_message_actions, on_ready
from tests.support import bot, interaction, run_in_test_thread


class CatCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        offload = patch.object(catAPI.asyncio, "to_thread", side_effect=run_in_test_thread)
        self.offload = offload.start()
        self.addCleanup(offload.stop)
        self.client = bot()
        self.addAsyncCleanup(self.client.close)
        catAPI.CatApi(self.client)
        self.callback = self.client.tree.get_command("gibcat").callback
        self.dotenv = patch.object(catAPI, "load_dotenv")
        self.dotenv.start()
        self.addCleanup(self.dotenv.stop)
        self.env = patch.dict(os.environ, {"CAT_API": "fake-test-key"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    async def test_success_empty_and_http_error(self):
        for status, data, expected in ((200, [{"url": "https://example.invalid/cat.jpg"}], "https://example.invalid/cat.jpg"),
                                       (200, [], "No data from API"), (503, [], "API ERROR: 503")):
            with self.subTest(status=status, data=data), patch.object(catAPI.requests, "get", return_value=Mock(status_code=status, json=Mock(return_value=data))):
                inter = interaction()
                await self.callback(inter)
                self.assertEqual(inter.response.send_message.call_args.args[0], expected)

    async def test_network_failure_returns_error(self):
        with patch.object(catAPI.requests, "get", side_effect=requests.RequestException("offline")):
            inter = interaction()
            await self.callback(inter)
        self.assertTrue(inter.response.send_message.call_args.kwargs["ephemeral"])
        self.assertIn("API", inter.response.send_message.call_args.args[0])


class MessageEventTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = bot()
        self.addAsyncCleanup(self.client.close)
        with patch.object(on_message_actions, "load_dotenv"), patch.dict(os.environ, {"DEV_ID": "42"}, clear=True):
            on_message_actions.OnMessageActions(self.client)

    def message(self, *, channel=1, content="hello", attachments=None, author=7, is_bot=False):
        return SimpleNamespace(content=content, attachments=attachments or [],
                               author=SimpleNamespace(id=author, mention=f"<@{author}>", bot=is_bot),
                               channel=SimpleNamespace(id=channel, send=AsyncMock()), delete=AsyncMock())

    async def test_developer_non_ping_message_is_ignored(self):
        msg = self.message(author=42)
        await self.client.on_message(msg)
        msg.channel.send.assert_not_awaited()

    async def test_bot_messages_are_ignored_and_only_developer_can_ping(self):
        for author, is_bot, responds in ((42, True, False), (7, False, False), (42, False, True)):
            msg = self.message(author=author, is_bot=is_bot, content="PING")
            await self.client.on_message(msg)
            if responds:
                msg.channel.send.assert_awaited_once_with("pong")
            else:
                msg.channel.send.assert_not_awaited()
            msg.delete.assert_not_awaited()

    async def test_pricecheck_moderation_for_both_games(self):
        for channel, url in ((1336034291427053578, "www.pathofexile.com/trade2/"),
                             (1382141426103750736, "www.pathofexile.com/trade/")):
            for content, attachments, deleted in (("check this", [object()], True),
                                                  (url.upper() + "search/test", [object()], False),
                                                  ("text only", [], False)):
                with self.subTest(channel=channel, content=content):
                    msg = self.message(channel=channel, content=content, attachments=attachments)
                    await self.client.on_message(msg)
                    if deleted:
                        msg.delete.assert_awaited_once()
                        embed = msg.channel.send.call_args.kwargs["embed"]
                        self.assertIn(msg.author.mention, embed.description)
                        self.assertEqual(embed.title, "Your message was deleted!")
                    else:
                        msg.delete.assert_not_awaited()
                        msg.channel.send.assert_not_awaited()


class ReadyEventTests(unittest.IsolatedAsyncioTestCase):
    async def test_ready_syncs_commands_with_zero_or_multiple_guilds(self):
        for guilds in ([], [SimpleNamespace(name="One", id=1), SimpleNamespace(name="Two", id=2)]):
            with self.subTest(guilds=guilds):
                client = Mock(guilds=guilds, user="Test bot", tree=Mock(sync=AsyncMock(return_value=[SimpleNamespace(name="gibcat", type="chat_input")])) )
                client.event.side_effect = lambda callback: setattr(client, callback.__name__, callback)
                on_ready.OnReady(client)
                with self.assertLogs(on_ready.logger, level="INFO") as logs:
                    await client.on_ready()
                client.tree.sync.assert_awaited_once()
                self.assertIn("gibcat", "\n".join(logs.output))

    async def test_sync_failure_is_logged(self):
        client = Mock(guilds=[], user="Test bot", tree=Mock(sync=AsyncMock(side_effect=RuntimeError("sync failed"))))
        client.event.side_effect = lambda callback: setattr(client, callback.__name__, callback)
        on_ready.OnReady(client)
        with self.assertLogs(on_ready.logger, level="ERROR") as logs:
            await client.on_ready()
        self.assertIn("sync failed", "\n".join(logs.output))
