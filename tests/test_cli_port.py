import subprocess
import sys
import unittest


class ServePortTests(unittest.TestCase):
    def test_serve_rejects_port_outside_range(self):
        for port in ("-1", "65536", "70000"):
            with self.subTest(port=port):
                result = subprocess.run([sys.executable, "-m", "volab", "serve", "--port", port],
                                        capture_output=True, text=True, timeout=10, check=False)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("port between 0 and 65535", result.stderr)


if __name__ == "__main__":
    unittest.main()
