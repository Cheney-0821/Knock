import unittest
from scripts.runtime_collection import (
    EXTERNAL_RUNTIME_NAMES, OS_RUNTIME_NAMES, VC_RUNTIME_NAMES, filter_runtime_binaries,
)


class RuntimeCollectionTests(unittest.TestCase):
    def test_exact_audited_names(self):
        self.assertEqual(len(OS_RUNTIME_NAMES), 39)
        self.assertEqual(len(VC_RUNTIME_NAMES), 2)
        self.assertEqual(len(EXTERNAL_RUNTIME_NAMES), 41)
        binaries = [(name.upper(), "source/" + name, "BINARY")
                    for name in sorted(EXTERNAL_RUNTIME_NAMES)]
        self.assertEqual(filter_runtime_binaries(binaries), ([], binaries))

    def test_keeps_unrelated_and_nested_files(self):
        binaries = [
            ("python314.dll", "source", "BINARY"),
            ("api-ms-win-unrelated.dll", "source", "BINARY"),
            ("nested/vcruntime140.dll", "source", "BINARY"),
            ("ucrtbase.dll", "source", "DATA"),
            ("_ctypes.pyd", "source", "EXTENSION"),
            ("ui_winui/Knock.UI/coreclr.dll", "source", "BINARY"),
        ]
        self.assertEqual(filter_runtime_binaries(binaries), (binaries, []))

    def test_preserves_order_and_original_input(self):
        binaries = [("a.dll", "a", "BINARY"), ("ucrtbase.dll", "b", "BINARY"),
                    ("c.dll", "c", "BINARY")]
        original = binaries.copy()
        self.assertEqual(filter_runtime_binaries(binaries), ([binaries[0], binaries[2]], [binaries[1]]))
        self.assertEqual(binaries, original)


if __name__ == "__main__":
    unittest.main()
