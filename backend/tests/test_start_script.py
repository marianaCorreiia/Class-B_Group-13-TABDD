import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class StartScriptTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        shutil.copy(Path(__file__).resolve().parents[2] / "iniciar.sh", self.root)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        python = self.root / ".venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        self.log = self.root / "calls"
        self.log.write_text("")
        self.write_executable(self.bin / "docker", """#!/bin/sh
printf 'docker %s\\n' "$*" >> "$TEST_LOG"
case "$1" in
    info) [ "${DOCKER_DOWN:-0}" != 1 ] ;;
    ps) [ "$TEST_STATE" = missing ] || echo smart-tourism-qdrant ;;
    inspect) case "$3" in
        *Config.Image*) echo "${TEST_IMAGE:-qdrant/qdrant:v1.14.1}" ;;
        *State.Status*) echo "$TEST_STATE" ;;
    esac ;;
    port) echo "${TEST_PORT:-127.0.0.1:6333}" ;;
    run|start) : ;;
    *) exit 1 ;;
esac
""")
        self.write_executable(self.bin / "curl", """#!/bin/sh
printf 'curl %s\\n' "$*" >> "$TEST_LOG"
[ "${NOT_READY:-0}" != 1 ]
""")
        self.write_executable(self.bin / "sleep", "#!/bin/sh\nexit 0\n")
        self.write_executable(python, """#!/bin/sh
printf 'python %s URL=%s KEY=%s\\n' "$*" "$QDRANT_URL" "$QDRANT_API_KEY" >> "$TEST_LOG"
if [ "$1" = qdrant/carregar_pois.py ] && [ "${INDEX_FAIL:-0}" = 1 ]; then
    exit 12
fi
""")
        self.environment = {
            **os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}",
            "TEST_LOG": str(self.log), "TEST_STATE": "running",
            "QDRANT_URL": "http://example.invalid", "QDRANT_API_KEY": "test-key",
        }

    @staticmethod
    def write_executable(path, content):
        path.write_text(content)
        path.chmod(0o755)

    def run_script(self, **environment):
        self.log.write_text("")
        result = subprocess.run(
            ["sh", str(self.root / "iniciar.sh")], cwd=self.root,
            env={**self.environment, **environment}, capture_output=True, text=True, timeout=10,
        )
        return result, self.log.read_text().splitlines()

    def test_create_start_or_reuse_then_index_before_backend(self):
        for state, expected in (("missing", "docker run "), ("exited", "docker start "), ("running", None)):
            with self.subTest(state=state):
                result, calls = self.run_script(TEST_STATE=state)
                self.assertEqual(result.returncode, 0, result.stderr)
                operations = [line for line in calls if line.startswith(("docker run ", "docker start "))]
                if expected:
                    self.assertEqual(len(operations), 1)
                    self.assertTrue(operations[0].startswith(expected))
                else:
                    self.assertEqual(operations, [])
                python_calls = [line for line in calls if line.startswith("python ")]
                self.assertEqual(len(python_calls), 2)
                self.assertTrue(python_calls[0].startswith("python qdrant/carregar_pois.py "))
                self.assertTrue(python_calls[1].startswith("python -m uvicorn app.main:app "))
                self.assertTrue(all("URL=http://127.0.0.1:6333 KEY=" in line for line in python_calls))
                self.assertNotIn("test-key", "\n".join(calls))

    def test_failures_do_not_start_backend(self):
        cases = [
            ({"DOCKER_DOWN": "1"}, "Docker"),
            ({"TEST_IMAGE": "other/image"}, "outra imagem"),
            ({"TEST_PORT": "127.0.0.1:9999"}, "127.0.0.1:6333"),
            ({"NOT_READY": "1"}, "não ficou disponível"),
            ({"INDEX_FAIL": "1"}, ""),
        ]
        for environment, message in cases:
            with self.subTest(environment=environment):
                result, calls = self.run_script(**environment)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse(any("python -m uvicorn" in line for line in calls))


if __name__ == "__main__":
    unittest.main()
