import os
import unittest
from unittest.mock import Mock, patch

from bot import main


class StartupTests(unittest.TestCase):
    def test_initialisation_registers_modules_and_run_passes_token(self):
        # Fake values only; never load the project's .env or log into Discord.
        with patch.object(main, "load_dotenv"), patch.dict(os.environ, {"DC": "fake-token"}, clear=True), patch.object(main.commands, "Bot") as factory, \
             patch.object(main.catAPI, "CatApi") as cats, \
             patch.object(main.on_message_actions, "OnMessageActions") as messages, patch.object(main.on_ready, "OnReady") as ready, \
             patch.object(main.pagination, "Pagination") as pagination:
            app = main.BotApp()
            for constructor in (cats, messages, ready, pagination):
                constructor.assert_called_once_with(factory.return_value)
            self.assertEqual(factory.call_args.kwargs["command_prefix"], "!")
            app.run()
            factory.return_value.run.assert_called_once_with("fake-token")
