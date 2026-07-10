import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class FinMindClientEnvTests(unittest.TestCase):
    def test_finmind_status_loads_project_env_without_printing_token(self):
        from modules import finmind_client

        with tempfile.TemporaryDirectory() as tmp:
            project_root = Path(tmp)
            (project_root / ".env").write_text("FINMIND_API_TOKEN=fake-token-for-test\n", encoding="utf-8")
            with patch.object(finmind_client, "PROJECT_ROOT", project_root), patch.object(finmind_client, "CODEX_ROOT", project_root.parent), patch.dict(os.environ, {"FINMIND_API_TOKEN": ""}, clear=False):
                finmind_client._ENV_LOADED = False

                status = finmind_client.finmind_status(check_usage=False)

        self.assertTrue(status["token_configured"])
        self.assertNotIn("fake-token-for-test", str(status))


if __name__ == "__main__":
    unittest.main()
