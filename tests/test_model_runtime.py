import os
import unittest
from unittest.mock import patch

from agent.model_runtime import chat_template_kwargs


class ModelRuntimeTests(unittest.TestCase):
    def test_qwen3_gets_non_thinking_override(self):
        with patch.dict(os.environ, {"UAV_MODEL_FAMILY": "qwen3"}):
            self.assertEqual(chat_template_kwargs(), {"enable_thinking": False})

    def test_non_qwen_family_does_not_get_qwen3_override(self):
        with patch.dict(os.environ, {"UAV_MODEL_FAMILY": "glm4"}):
            self.assertEqual(chat_template_kwargs(), {})


if __name__ == "__main__":
    unittest.main()
