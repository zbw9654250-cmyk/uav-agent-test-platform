import unittest

from mcp_layer.streamable_http_client import _content_to_json


class StreamableHttpConfigTests(unittest.TestCase):
    def test_plain_mapping_is_preserved(self):
        value = {"status": "ok"}
        self.assertEqual(_content_to_json(value), value)


if __name__ == "__main__":
    unittest.main()
