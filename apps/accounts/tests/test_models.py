from django.test import TestCase

from .factories import TenantFactory, UserFactory


class TenantHierarchyTests(TestCase):
    def setUp(self):
        self.root = TenantFactory(name="Coca-Cola Company")
        self.africa = TenantFactory(name="Coca-Cola Africa", parent=self.root)
        self.nigeria = TenantFactory(name="Coca-Cola Nigeria", parent=self.africa)
        self.europe = TenantFactory(name="Coca-Cola Europe", parent=self.root)
        self.standalone = TenantFactory(name="The Coffee Bean")

    def test_get_children_returns_direct_children_only(self):
        children = set(self.root.get_children())
        self.assertEqual(children, {self.africa, self.europe})

    def test_get_all_descendants_walks_whole_tree(self):
        descendants = set(self.root.get_all_descendants())
        self.assertEqual(descendants, {self.africa, self.nigeria, self.europe})

    def test_get_ancestors_walks_up_chain(self):
        ancestors = self.nigeria.get_ancestors()
        self.assertEqual(ancestors, [self.africa, self.root])

    def test_get_root(self):
        self.assertEqual(self.nigeria.get_root(), self.root)
        self.assertEqual(self.standalone.get_root(), self.standalone)

    def test_depth_property(self):
        self.assertEqual(self.root.depth, 0)
        self.assertEqual(self.africa.depth, 1)
        self.assertEqual(self.nigeria.depth, 2)

    def test_is_group(self):
        self.assertTrue(self.root.is_group)
        self.assertFalse(self.nigeria.is_group)
        self.assertFalse(self.standalone.is_group)

    def test_family_tree_includes_self(self):
        tree = self.root.get_family_tree()
        self.assertIn(self.root, tree)
        self.assertEqual(len(tree), 4)

    def test_inactive_children_excluded(self):
        self.europe.is_active = False
        self.europe.save()
        self.assertNotIn(self.europe, self.root.get_children())


class TenantFeatureFlagTests(TestCase):
    def test_forecasting_on_by_default(self):
        t = TenantFactory()
        self.assertTrue(t.has_feature("forecasting"))

    def test_default_feature_can_be_disabled(self):
        t = TenantFactory(feature_flags={"forecasting": False})
        self.assertFalse(t.has_feature("forecasting"))

    def test_non_default_feature_off_unless_enabled(self):
        t = TenantFactory()
        self.assertFalse(t.has_feature("ai_insights"))
        t.feature_flags = {"ai_insights": True}
        self.assertTrue(t.has_feature("ai_insights"))

    def test_currency_symbol(self):
        self.assertEqual(TenantFactory(currency_code="USD").currency_symbol, "$")
        self.assertEqual(TenantFactory(currency_code="ZAR").currency_symbol, "R")


class UserRolePermissionTests(TestCase):
    def test_superadmin_can_everything_listed(self):
        u = UserFactory(role="superadmin")
        self.assertTrue(u.can("delete_tenant"))
        self.assertTrue(u.can("system_settings"))
        self.assertTrue(u.can("approve_mapping"))

    def test_mapper_can_approve_mapping_but_not_delete_tenant(self):
        u = UserFactory(role="mapper")
        self.assertTrue(u.can("approve_mapping"))
        self.assertFalse(u.can("delete_tenant"))
        self.assertFalse(u.can("system_settings"))

    def test_client_viewer_only_views_analytics(self):
        u = UserFactory(role="client_viewer")
        self.assertEqual(u.get_permissions(), {"view_analytics"})
        self.assertFalse(u.can("export_data"))

    def test_is_internal_vs_client_user(self):
        self.assertTrue(UserFactory(role="superadmin").is_internal)
        self.assertTrue(UserFactory(role="data_engineer").is_internal)
        self.assertFalse(UserFactory(role="client_admin").is_internal)
        self.assertTrue(UserFactory(role="client_viewer").is_client_user)

    def test_blocked_actions_are_complement_of_permissions(self):
        u = UserFactory(role="client_viewer")
        blocked = u.get_blocked_actions()
        self.assertIn("delete_tenant", blocked)
        self.assertNotIn("view_analytics", blocked)
        # blocked and granted must be disjoint
        self.assertEqual(blocked & u.get_permissions(), set())

    def test_unknown_role_has_no_permissions(self):
        u = UserFactory(role="client_viewer")
        u.role = "nonexistent"
        self.assertEqual(u.get_permissions(), set())
        self.assertFalse(u.can("view_analytics"))


class UserManagerTests(TestCase):
    def test_create_user_normalizes_and_hashes_password(self):
        u = UserFactory._meta.model.objects.create_user(
            email="Foo@Example.COM", password="secret123",
            username="foo", first_name="A", last_name="B",
        )
        # domain is lowercased by normalize_email
        self.assertEqual(u.email, "Foo@example.com")
        self.assertTrue(u.check_password("secret123"))
        self.assertNotEqual(u.password, "secret123")

    def test_create_user_requires_email(self):
        with self.assertRaises(ValueError):
            UserFactory._meta.model.objects.create_user(email="", password="x")

    def test_create_superuser_sets_role_and_flags(self):
        u = UserFactory._meta.model.objects.create_superuser(
            email="admin@example.com", password="x",
            username="admin", first_name="A", last_name="B",
        )
        self.assertEqual(u.role, "superadmin")
        self.assertTrue(u.is_staff)
        self.assertTrue(u.is_superuser)
        self.assertTrue(u.is_internal)
