import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bot.commands import pagination
from bot.util import emoji_loader


class EmojiLoaderTests(unittest.TestCase):
    def test_lookup_prefers_full_id_then_name_then_configurable_default(self):
        emojis = {'full-id': '<:item:1>', 'hero-s-gift': '<:gift:2>', 'default-item': '<:fallback:3>'}
        self.assertEqual(emoji_loader.resolve_item_emoji(emojis, 'full-id', "Hero's Gift"), '<:item:1>')
        self.assertEqual(emoji_loader.resolve_item_emoji(emojis, '123', "Hero's Gift"), '<:gift:2>')
        self.assertEqual(emoji_loader.resolve_item_emoji(emojis, 'unknown'), '<:fallback:3>')
        self.assertEqual(emoji_loader.resolve_item_emoji({}, 'unknown'), '📦')
        self.assertEqual(emoji_loader.resolve_item_emoji({'unknown': '', 'default-item': ''}, 'unknown'), '📦')

    def test_loads_packaged_mapping_outside_project_directory(self):
        original_directory = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            try:
                os.chdir(directory)
                emojis = emoji_loader.load_item_emojis()
            finally:
                os.chdir(original_directory)
        for name in ("divine", "exalted", "chaos", "green-up", "red-down"):
            self.assertIsInstance(emojis[name], str)
        self.assertEqual(pagination.EMOJIS, emojis)

    def test_every_mapping_value_is_a_valid_emoji(self):
        for key, value in emoji_loader.load_item_emojis().items():
            with self.subTest(key=key):
                if value.startswith('<'):
                    self.assertRegex(value, r'^<a?:[A-Za-z0-9_]{2,32}:[0-9]{17,20}>$')
                else:
                    self.assertTrue(value and not value.isascii(), value)

    def test_mapping_keeps_non_exchange_uploads_out_and_missing_item_visible(self):
        emojis = emoji_loader.load_item_emojis()
        for key in ('bear-talisman', 'rite-of-passage', 'wolf-talisman'):
            with self.subTest(key=key):
                self.assertNotIn(key, emojis)
        self.assertEqual(emoji_loader.resolve_item_emoji(emojis, 'unknown-item-without-emoji'), '📦')

    def test_rejects_invalid_mapping_shapes(self):
        with tempfile.TemporaryDirectory() as directory:
            loader_path = Path(directory) / "emoji_loader.py"
            json_path = loader_path.with_name("item_emojis.json")
            for value in ([], {"exalted": 123}):
                with self.subTest(value=value):
                    json_path.write_text(json.dumps(value))
                    with patch.object(emoji_loader, "__file__", str(loader_path)):
                        with self.assertRaisesRegex(ValueError, "mapping names to strings"):
                            emoji_loader.load_item_emojis()


if __name__ == "__main__":
    unittest.main()
