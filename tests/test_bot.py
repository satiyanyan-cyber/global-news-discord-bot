import unittest

from bot import canonicalize_url, item_id, render_message


class BotTests(unittest.TestCase):
    def test_canonicalize_url_removes_tracking_parameters_and_fragment(self):
        self.assertEqual(
            canonicalize_url("https://Example.com/story/?utm_source=rss&id=7#section"),
            "https://example.com/story?id=7",
        )

    def test_item_id_is_country_specific(self):
        url = "https://example.com/story/"
        self.assertNotEqual(item_id("china", url), item_id("usa", url))
        self.assertEqual(item_id("china", url), item_id("china", url + "?utm_campaign=test"))

    def test_message_includes_country_source_type_title_and_link(self):
        item = {
            "country": "china",
            "source_name": "Xinhua China",
            "source_type": "中国国営通信社",
            "title": "Example headline",
            "url": "https://example.com/story",
            "published": 1790000000,
        }
        message = render_message(item, {"china": "中国"})
        self.assertIn("中国", message)
        self.assertIn("中国国営通信社", message)
        self.assertIn("Xinhua China", message)
        self.assertIn("Example headline", message)
        self.assertIn("https://example.com/story", message)
        self.assertIn("<t:1790000000:F>", message)

    def test_message_escapes_mass_mentions(self):
        item = {
            "country": "usa",
            "source_name": "Test",
            "source_type": "報道",
            "title": "Alert @everyone",
            "url": "https://example.com/story",
            "published": None,
        }
        message = render_message(item, {"usa": "アメリカ"})
        self.assertNotIn("@everyone", message)
        self.assertIn("@\u200beveryone", message)


if __name__ == "__main__":
    unittest.main()
