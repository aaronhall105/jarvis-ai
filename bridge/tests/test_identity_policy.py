import unittest

from app.identity_policy import (
    Permission,
    resolve_principal,
)


class IdentityPolicyTests(unittest.TestCase):

    def setUp(self):
        self.bindings = {
            "verified-owner-id": "aaron",
            "verified-member-id": "amber",
        }

    def resolve(self, subject, permissions=None):
        return resolve_principal(
            verified_subject=subject,
            account_bindings=self.bindings,
            granted_permissions=frozenset(
                permissions or []
            ),
        )

    def test_unknown_user_is_guest(self):
        actor = self.resolve(None)
        self.assertEqual(actor.user_key, "guest")
        self.assertFalse(actor.authenticated)

    def test_unknown_subject_is_guest(self):
        actor = self.resolve("unknown")
        self.assertEqual(actor.user_key, "guest")

    def test_name_does_not_grant_identity(self):
        actor = self.resolve("Aaron")
        self.assertFalse(actor.authenticated)

    def test_similar_name_is_rejected(self):
        actor = self.resolve("Aaron Guest")
        self.assertFalse(actor.authenticated)

    def test_guest_can_search(self):
        actor = self.resolve(None)
        self.assertTrue(
            actor.allows(Permission.PUBLIC_SEARCH)
        )

    def test_guest_cannot_read_memory(self):
        actor = self.resolve(
            None, [Permission.MEMORY_READ]
        )
        self.assertFalse(
            actor.allows(Permission.MEMORY_READ)
        )

    def test_owner_identity(self):
        actor = self.resolve("verified-owner-id")
        self.assertEqual(actor.user_key, "aaron")
        self.assertTrue(actor.authenticated)

    def test_member_identity(self):
        actor = self.resolve("verified-member-id")
        self.assertEqual(actor.user_key, "amber")

    def test_no_implicit_memory_permission(self):
        actor = self.resolve("verified-owner-id")
        self.assertFalse(
            actor.allows(Permission.MEMORY_READ)
        )

    def test_owner_can_read_own_memory(self):
        actor = self.resolve(
            "verified-owner-id",
            [Permission.MEMORY_READ],
        )
        self.assertTrue(actor.allows_personal(
            Permission.MEMORY_READ, "aaron"
        ))

    def test_member_cannot_read_owner_memory(self):
        actor = self.resolve(
            "verified-member-id",
            [Permission.MEMORY_READ],
        )
        self.assertFalse(actor.allows_personal(
            Permission.MEMORY_READ, "aaron"
        ))

    def test_owner_cannot_read_member_memory(self):
        actor = self.resolve(
            "verified-owner-id",
            [Permission.MEMORY_READ],
        )
        self.assertFalse(actor.allows_personal(
            Permission.MEMORY_READ, "amber"
        ))

    def test_read_does_not_grant_write(self):
        actor = self.resolve(
            "verified-owner-id",
            [Permission.MEMORY_READ],
        )
        self.assertFalse(
            actor.allows(Permission.MEMORY_WRITE)
        )

    def test_admin_not_granted_implicitly(self):
        actor = self.resolve(
            "verified-owner-id",
            [Permission.ADMIN],
        )
        self.assertFalse(
            actor.allows(Permission.ADMIN)
        )


if __name__ == "__main__":
    unittest.main()
