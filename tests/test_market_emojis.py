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

    def test_repaired_api_ids_resolve_existing_discord_emojis(self):
        emojis = emoji_loader.load_item_emojis()
        keys = (
            'citaqualotls-soul-core-of-foulness', 'estazuntis-soul-core-of-convalescence',
            'guatelitzis-soul-core-of-endurance', 'hayoxis-soul-core-of-heatproofing',
            'topotantes-soul-core-of-dampening', 'uromotis-soul-core-of-attenuation',
            'courtesan-mannans-rune-of-cruelty', 'hedgewitch-assandras-rune-of-wisdom',
            'omen-of-sinistral-crystallisation',
        )
        for key in keys:
            with self.subTest(key=key):
                self.assertTrue(emoji_loader.resolve_item_emoji(emojis, key).startswith('<:'))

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

    def test_full_api_keys_resolve_uploaded_names_with_accents_and_truncation(self):
        emojis = emoji_loader.load_item_emojis()
        cases = {
            'soul-core-of-zantipi': '<:soul_core_of_zantipi:1561860500659118242>',
            'ancient-concentrated-liquid-isolation': '<:ancient_concentrated_liquid_isol:1561862381145948201>',
            'ancient-concentrated-liquid-suffering': '<:ancient_concentrated_liquid_suff:1561862382966280202>',
            'jiquanis-soul-core-of-malediction': '<:jiquanis_soul_core_of_maledictio:1561862666618806292>',
            'mórrigans-insight': '<:morrigans_insight:1561862880503009280>',
            'legacy-of-mjölner': '<:legacy_of_mjolner:1561862776169693225>',
            # Vault-key API IDs can share the name of unique equipment.
            'temporalis': '<:temporalis:1561863131033247814>',
        }
        for api_id, expected in cases.items():
            with self.subTest(api_id=api_id):
                self.assertEqual(emoji_loader.resolve_item_emoji(emojis, api_id), expected)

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
