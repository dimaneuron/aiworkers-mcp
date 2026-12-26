"""Client-side module alias lookup."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiworkers_mcp.module_names import (
    canonicalize_module,
    credential_module_names,
    expand_enabled_modules,
)


class ClientModuleNamesTests(unittest.TestCase):
    def test_credential_lookup_does_not_borrow_sibling(self):
        self.assertEqual(credential_module_names("tasks")[0], "tasks")
        self.assertNotIn("crm", credential_module_names("tasks"))
        self.assertNotIn("surveys", credential_module_names("crm"))
        self.assertEqual(credential_module_names("crm")[0], "crm")
        self.assertIn("booking", credential_module_names("tasks"))
        self.assertIn("booking", credential_module_names("crm"))
        self.assertNotIn("tasks", credential_module_names("booking"))
        self.assertNotIn("crm", credential_module_names("booking"))

    def test_book_calendar_expand_to_task_tools(self):
        self.assertEqual(canonicalize_module("book"), "booking")
        self.assertEqual(canonicalize_module("calendar"), "booking")
        self.assertEqual(expand_enabled_modules({"book"}), {"tasks", "crm"})
        self.assertEqual(expand_enabled_modules({"calendar"}), {"tasks", "crm"})
        self.assertIn("surveys", expand_enabled_modules({"surveys", "booking"}))

    def test_monitors_module(self):
        from aiworkers_mcp.module_names import CANONICAL_CHILD_MODULES, MINTABLE_MODULES, credential_module_names
        self.assertIn("monitors", CANONICAL_CHILD_MODULES)
        self.assertIn("monitors", MINTABLE_MODULES)
        self.assertEqual(credential_module_names("monitors"), ("monitors",))

    def test_vibetag_module(self):
        from aiworkers_mcp.module_names import CANONICAL_CHILD_MODULES, MINTABLE_MODULES

        self.assertIn("vibetag", CANONICAL_CHILD_MODULES)
        self.assertIn("vibetag", MINTABLE_MODULES)
        self.assertEqual(credential_module_names("vibetag"), ("vibetag",))
        self.assertEqual(expand_enabled_modules({"vibetag"}), {"vibetag"})
        self.assertNotIn("vibetag", expand_enabled_modules({"booking"}))

    def test_readyreply_module(self):
        from aiworkers_mcp.module_names import CANONICAL_CHILD_MODULES, MINTABLE_MODULES

        self.assertIn("readyreply", CANONICAL_CHILD_MODULES)
        self.assertIn("readyreply", MINTABLE_MODULES)
        # narrow key first, a workers key may also serve readyreply; not the reverse
        self.assertEqual(credential_module_names("readyreply"), ("readyreply", "workers"))
        self.assertEqual(credential_module_names("workers"), ("workers",))

    def test_ads_module(self):
        from aiworkers_mcp.module_names import CANONICAL_CHILD_MODULES, MINTABLE_MODULES

        self.assertIn("ads", CANONICAL_CHILD_MODULES)
        self.assertIn("ads", MINTABLE_MODULES)
        self.assertEqual(credential_module_names("ads"), ("ads",))
        self.assertEqual(expand_enabled_modules({"ads"}), {"ads"})
        self.assertNotIn("ads", expand_enabled_modules({"booking"}))


if __name__ == "__main__":
    unittest.main()
