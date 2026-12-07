import unittest

from auth import compute_user_scope, matches_user_scope


class TestAuthScopeFailClosed(unittest.TestCase):
    """Synthetic unit tests verifying fail-closed (deny-by-default) scope isolation."""

    def test_factories_mode_empty_list_must_deny_by_default(self):
        user = {
            "role": "auditor",
            "scope_mode": "factories",
            "allowed_factories_json": "[]",
            "allowed_departments_json": "[]",
            "factory": "",
            "department": "",
        }
        scope = compute_user_scope(user)
        self.assertEqual(scope["scope_mode"], "factories")
        self.assertTrue(scope["is_restricted"], "Empty factories scope must remain restricted (fail-closed)")
        self.assertFalse(matches_user_scope("Site-Alpha", "QA", scope=scope))
        self.assertFalse(matches_user_scope("Site-Alpha", "", scope=scope, check_department=False))

    def test_factories_mode_with_only_all_placeholder_must_deny_by_default(self):
        user = {
            "role": "quality_manager",
            "scope_mode": "factories",
            "allowed_factories_json": '["الكل"]',
            "factory": "all",
        }
        scope = compute_user_scope(user)
        self.assertTrue(scope["is_restricted"])
        self.assertEqual(scope["factories"], [])
        self.assertFalse(matches_user_scope("Site-Alpha", "QA", scope=scope))

    def test_factory_dept_mode_empty_factories_denies_without_dept_check(self):
        user = {
            "role": "auditee",
            "scope_mode": "factory_dept",
            "allowed_factories_json": "[]",
            "allowed_departments_json": '["QA"]',
            "factory": "",
            "department": "QA",
        }
        scope = compute_user_scope(user)
        self.assertTrue(scope["is_restricted"])
        self.assertFalse(matches_user_scope("Site-Alpha", "", scope=scope, check_department=False))
        self.assertFalse(matches_user_scope("Site-Alpha", "QA", scope=scope, check_department=True))

    def test_factories_mode_with_assigned_factories_allows_only_matching(self):
        user = {
            "role": "auditor",
            "scope_mode": "factories",
            "allowed_factories_json": '["Site-Alpha", "Site-Gamma"]',
            "allowed_departments_json": "[]",
        }
        scope = compute_user_scope(user)
        self.assertTrue(scope["is_restricted"])
        self.assertFalse(scope["is_dept_restricted"])
        self.assertTrue(matches_user_scope("Site-Alpha", "AnyDept", scope=scope))
        self.assertTrue(matches_user_scope("Site-Gamma", "", scope=scope, check_department=False))
        self.assertFalse(matches_user_scope("Site-Beta", "AnyDept", scope=scope))
        self.assertFalse(matches_user_scope("", "AnyDept", scope=scope))

    def test_factory_dept_mode_allows_only_matching_factory_and_dept(self):
        user = {
            "role": "auditee",
            "scope_mode": "factory_dept",
            "allowed_factories_json": '["Site-Alpha"]',
            "allowed_departments_json": '["Production"]',
        }
        scope = compute_user_scope(user)
        self.assertTrue(scope["is_restricted"])
        self.assertTrue(scope["is_dept_restricted"])
        self.assertTrue(matches_user_scope("Site-Alpha", "Production", scope=scope))
        self.assertFalse(matches_user_scope("Site-Alpha", "HR", scope=scope))
        self.assertFalse(matches_user_scope("Site-Beta", "Production", scope=scope))

    def test_role_default_privileged_roles_remain_unrestricted(self):
        for role in ("admin", "quality_manager", "auditor"):
            scope = compute_user_scope({"role": role, "scope_mode": "role_default"})
            self.assertEqual(scope["scope_mode"], "all")
            self.assertFalse(scope["is_restricted"])
            self.assertTrue(matches_user_scope("Site-Alpha", "Production", scope=scope))

    def test_role_default_auditee_empty_scope_denies_by_default(self):
        scope = compute_user_scope({"role": "auditee", "scope_mode": "role_default"})
        self.assertEqual(scope["scope_mode"], "factory_dept")
        self.assertTrue(scope["is_restricted"])
        self.assertFalse(matches_user_scope("Site-Alpha", "Production", scope=scope))
        self.assertFalse(matches_user_scope("Site-Alpha", "", scope=scope, check_department=False))

    def test_explicit_all_mode_unrestricted(self):
        scope = compute_user_scope({"role": "auditee", "scope_mode": "all"})
        self.assertEqual(scope["scope_mode"], "all")
        self.assertFalse(scope["is_restricted"])
        self.assertTrue(matches_user_scope("Site-Beta", "Maintenance", scope=scope))

    def test_none_user_denies_by_default(self):
        scope = compute_user_scope(None)
        self.assertTrue(scope["is_restricted"])
        self.assertFalse(matches_user_scope("Site-Alpha", "QA", scope=scope))
        self.assertFalse(matches_user_scope("Site-Alpha", "", scope=scope, check_department=False))


if __name__ == "__main__":
    unittest.main()
