from datetime import timedelta
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from .models import (
    AuditLog,
    Carrier,
    CommunityDeliveryPolicy,
    Flat,
    GuardProfile,
    Notification,
    Parcel,
    ParcelInspection,
    ParcelQRPickupPass,
    PickupVerification,
    ResidentProfile,
    ShelfAssignmentHistory,
    StorageShelf,
    Tower,
    TowerDeliveryPolicy,
    User,
)
from .serializers import ParcelSerializer
from .views import get_effective_delivery_policy


TEST_PASSWORD = "GvTest#2026!Strong"


class CoreParcelBaseTestCase(APITestCase):
    """Shared isolated fixture setup for GateVault core parcel regression tests."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.client = APIClient()

        self.tower = Tower.objects.create(name="Tower Test A")
        self.flat_101 = Flat.objects.create(tower=self.tower, number="101")
        self.flat_102 = Flat.objects.create(tower=self.tower, number="102")

        self.carrier = Carrier.objects.create(name="TestExpress")
        self.shelf_main = StorageShelf.objects.create(
            name="SHELF-TEST-A1",
            capacity=5,
            max_parcel_size="LARGE",
            status="ACTIVE",
        )
        self.shelf_small = StorageShelf.objects.create(
            name="SHELF-TEST-S1",
            capacity=2,
            max_parcel_size="SMALL",
            status="ACTIVE",
        )
        self.shelf_maint = StorageShelf.objects.create(
            name="SHELF-TEST-M1",
            capacity=5,
            max_parcel_size="LARGE",
            status="MAINTENANCE",
        )

        self.admin = User.objects.create_user(
            username="core_admin",
            email="core_admin@example.com",
            password=TEST_PASSWORD,
            role="ADMIN",
            first_name="Core",
            last_name="Admin",
            is_staff=True,
        )

        self.guard = User.objects.create_user(
            username="core_guard",
            email="core_guard@example.com",
            password=TEST_PASSWORD,
            role="GUARD",
            first_name="Core",
            last_name="Guard",
        )
        GuardProfile.objects.create(user=self.guard, shift="Morning", is_active_guard=True)

        self.resident_a = User.objects.create_user(
            username="core_res_a",
            email="core_res_a@example.com",
            password=TEST_PASSWORD,
            role="RESIDENT",
            first_name="Resident",
            last_name="Alpha",
        )
        self.profile_a = ResidentProfile.objects.create(
            user=self.resident_a,
            flat=self.flat_101,
            phone_number="+919876543210",
            is_primary=True,
            approval_status="APPROVED",
        )

        self.flatmate_a2 = User.objects.create_user(
            username="core_res_a2",
            email="core_res_a2@example.com",
            password=TEST_PASSWORD,
            role="RESIDENT",
            first_name="Flatmate",
            last_name="Two",
        )
        self.profile_a2 = ResidentProfile.objects.create(
            user=self.flatmate_a2,
            flat=self.flat_101,
            phone_number="+919876543211",
            is_primary=False,
            approval_status="APPROVED",
        )

        self.resident_b = User.objects.create_user(
            username="core_res_b",
            email="core_res_b@example.com",
            password=TEST_PASSWORD,
            role="RESIDENT",
            first_name="Resident",
            last_name="Beta",
        )
        self.profile_b = ResidentProfile.objects.create(
            user=self.resident_b,
            flat=self.flat_102,
            phone_number="+919876543212",
            is_primary=True,
            approval_status="APPROVED",
        )

    def tearDown(self):
        cache.clear()
        super().tearDown()


class CoreAuthAndRegistrationRegressionTestCase(CoreParcelBaseTestCase):
    """Regression coverage for resident registration, approval lifecycle, JWT auth, and account lockouts."""

    def test_resident_registration_creates_pending_profile_and_notifies_admin(self):
        payload = {
            "username": "new_res_pending",
            "email": "new_res_pending@example.com",
            "password": TEST_PASSWORD,
            "confirm_password": TEST_PASSWORD,
            "first_name": "New",
            "last_name": "Resident",
            "flat_id": self.flat_101.id,
            "tower_id": self.tower.id,
            "phone_number": "+919811112222",
        }
        res = self.client.post("/api/auth/register/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data.get("approval_status"), "PENDING_APPROVAL")

        user = User.objects.get(username="new_res_pending")
        self.assertEqual(user.role, "RESIDENT")
        self.assertEqual(user.resident_profile.approval_status, "PENDING_APPROVAL")
        self.assertTrue(
            Notification.objects.filter(
                user=self.admin, notification_type="REGISTRATION_PENDING"
            ).exists()
        )

    def test_registration_ignores_role_escalation_and_records_audit(self):
        payload = {
            "username": "escalate_attempt",
            "email": "escalate@example.com",
            "password": TEST_PASSWORD,
            "confirm_password": TEST_PASSWORD,
            "first_name": "Escalate",
            "last_name": "Attempt",
            "flat_id": self.flat_101.id,
            "role": "ADMIN",
        }
        res = self.client.post("/api/auth/register/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)

        user = User.objects.get(username="escalate_attempt")
        self.assertEqual(user.role, "RESIDENT")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(
            AuditLog.objects.filter(
                event_type="UNAUTHORIZED_ROLE_MUTATION", status="BLOCKED"
            ).exists()
        )

    def test_pending_resident_blocked_until_admin_approval_and_rejected_stays_blocked(self):
        pending_user = User.objects.create_user(
            username="pending_res",
            email="pending_res@example.com",
            password=TEST_PASSWORD,
            role="RESIDENT",
        )
        pending_profile = ResidentProfile.objects.create(
            user=pending_user,
            flat=self.flat_101,
            approval_status="PENDING_APPROVAL",
        )

        # Unapproved resident can obtain JWT, but IsResidentUser blocks parcel access
        login_res = self.client.post(
            "/api/auth/login/",
            {"username": "pending_res", "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        self.assertEqual(login_res.data["user"]["approval_status"], "PENDING_APPROVAL")

        self.client.force_authenticate(user=pending_user)
        blocked_res = self.client.get("/api/resident/parcels/")
        self.assertEqual(blocked_res.status_code, status.HTTP_403_FORBIDDEN)

        # Guard cannot approve residents
        self.client.force_authenticate(user=self.guard)
        guard_approve = self.client.post(
            f"/api/admin/resident-approvals/{pending_profile.id}/approve/"
        )
        self.assertEqual(guard_approve.status_code, status.HTTP_403_FORBIDDEN)

        # Admin approves resident -> gains access & receives notification
        self.client.force_authenticate(user=self.admin)
        admin_approve = self.client.post(
            f"/api/admin/resident-approvals/{pending_profile.id}/approve/"
        )
        self.assertEqual(admin_approve.status_code, status.HTTP_200_OK)

        pending_profile.refresh_from_db()
        self.assertEqual(pending_profile.approval_status, "APPROVED")
        self.assertTrue(
            Notification.objects.filter(
                user=pending_user, notification_type="REGISTRATION_APPROVED"
            ).exists()
        )

        pending_user = User.objects.get(pk=pending_user.pk)
        self.client.force_authenticate(user=pending_user)
        allowed_res = self.client.get("/api/resident/parcels/")
        self.assertEqual(allowed_res.status_code, status.HTTP_200_OK)

        # Admin rejects resident -> blocked again
        self.client.force_authenticate(user=self.admin)
        reject_res = self.client.post(
            f"/api/admin/resident-approvals/{pending_profile.id}/reject/",
            {"reason": "Invalid flat document"},
            format="json",
        )
        self.assertEqual(reject_res.status_code, status.HTTP_200_OK)

        pending_user = User.objects.get(pk=pending_user.pk)
        self.client.force_authenticate(user=pending_user)
        reblocked_res = self.client.get("/api/resident/parcels/")
        self.assertEqual(reblocked_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_failed_login_lockout_and_deactivated_user_rejection(self):
        # 5 failed logins trigger lockout (HTTP 429)
        for _ in range(5):
            r = self.client.post(
                "/api/auth/login/",
                {"username": self.resident_a.username, "password": "WrongPassword!99"},
                format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_401_UNAUTHORIZED)

        locked_res = self.client.post(
            "/api/auth/login/",
            {"username": self.resident_a.username, "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(locked_res.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        # Obtain valid JWT for resident_b before deactivation
        token_res = self.client.post(
            "/api/auth/login/",
            {"username": self.resident_b.username, "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(token_res.status_code, status.HTTP_200_OK)
        access_token = token_res.data["access"]

        self.resident_b.is_active = False
        self.resident_b.save(update_fields=["is_active"])

        # Existing token and new logins are both rejected with 401
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
        api_res = self.client.get("/api/resident/parcels/")
        self.assertEqual(api_res.status_code, status.HTTP_401_UNAUTHORIZED)

        self.client.credentials()
        login_inactive = self.client.post(
            "/api/auth/login/",
            {"username": self.resident_b.username, "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(login_inactive.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertTrue(
            AuditLog.objects.filter(
                event_type="INACTIVE_ACCOUNT_ACTIVITY", status="BLOCKED"
            ).exists()
        )


class GuardParcelIntakeAndPendingRegressionTestCase(CoreParcelBaseTestCase):
    """Regression coverage for guard parcel intake, validation, pending listing, and PIN masking."""

    def test_guard_parcel_intake_creates_parcel_pin_audit_inspection_and_notification(self):
        self.client.force_authenticate(user=self.guard)
        payload = {
            "flat": self.flat_101.id,
            "carrier": self.carrier.id,
            "tracking_number": "TRK-1001",
            "shelf": self.shelf_main.id,
            "delivery_type": "NORMAL",
            "parcel_size": "MEDIUM",
            "payment_type": "PREPAID",
        }
        res = self.client.post("/api/parcels/intake/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)

        parcel = Parcel.objects.get(tracking_number="TRK-1001")
        self.assertEqual(parcel.status, "AWAITING_PICKUP")
        self.assertEqual(parcel.received_by, self.guard)
        self.assertEqual(parcel.resident, self.resident_a)
        self.assertEqual(len(parcel.pickup_pin), 4)
        self.assertTrue(parcel.pickup_pin.isdigit())

        self.assertTrue(
            ShelfAssignmentHistory.objects.filter(
                parcel=parcel, action_type="INITIAL_INTAKE", new_shelf=self.shelf_main
            ).exists()
        )
        self.assertTrue(ParcelInspection.objects.filter(parcel=parcel, condition="INTACT").exists())
        self.assertTrue(
            AuditLog.objects.filter(
                event_type="PARCEL_REGISTERED", target_entity_id=parcel.parcel_id
            ).exists()
        )
        self.assertTrue(
            AuditLog.objects.filter(
                event_type="PIN_GENERATED", target_entity_id=parcel.parcel_id
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.resident_a, notification_type="NEW_PARCEL", parcel=parcel
            ).exists()
        )

    def test_parcel_intake_forbidden_for_resident_admin_and_unauthenticated(self):
        payload = {
            "flat": self.flat_101.id,
            "carrier": self.carrier.id,
            "shelf": self.shelf_main.id,
        }

        unauth_res = self.client.post("/api/parcels/intake/", payload, format="json")
        self.assertEqual(unauth_res.status_code, status.HTTP_401_UNAUTHORIZED)

        self.client.force_authenticate(user=self.resident_a)
        res_res = self.client.post("/api/parcels/intake/", payload, format="json")
        self.assertEqual(res_res.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        admin_res = self.client.post("/api/parcels/intake/", payload, format="json")
        self.assertEqual(admin_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_parcel_intake_validates_shelf_rules_and_default_direct_delivery_policy(self):
        self.client.force_authenticate(user=self.guard)

        # Maintenance shelf rejected
        res_maint = self.client.post(
            "/api/parcels/intake/",
            {"flat": self.flat_101.id, "carrier": self.carrier.id, "shelf": self.shelf_maint.id},
            format="json",
        )
        self.assertEqual(res_maint.status_code, status.HTTP_400_BAD_REQUEST)

        # Oversized parcel on SMALL shelf rejected
        res_size = self.client.post(
            "/api/parcels/intake/",
            {
                "flat": self.flat_101.id,
                "carrier": self.carrier.id,
                "shelf": self.shelf_small.id,
                "parcel_size": "LARGE",
            },
            format="json",
        )
        self.assertEqual(res_size.status_code, status.HTTP_400_BAD_REQUEST)

        # Full shelf rejected
        for i in range(self.shelf_small.capacity):
            Parcel.objects.create(
                flat=self.flat_101,
                resident=self.resident_a,
                carrier=self.carrier,
                shelf=self.shelf_small,
                parcel_size="SMALL",
                received_by=self.guard,
                tracking_number=f"FILL-{i}",
            )
        res_full = self.client.post(
            "/api/parcels/intake/",
            {
                "flat": self.flat_101.id,
                "carrier": self.carrier.id,
                "shelf": self.shelf_small.id,
                "parcel_size": "SMALL",
            },
            format="json",
        )
        self.assertEqual(res_full.status_code, status.HTTP_400_BAD_REQUEST)

        # Direct-to-flat rejected under default fallback GATEHOUSE_ONLY policy
        res_direct = self.client.post(
            "/api/parcels/intake/",
            {
                "flat": self.flat_101.id,
                "carrier": self.carrier.id,
                "delivery_location": "DIRECT_TO_FLAT",
            },
            format="json",
        )
        self.assertEqual(res_direct.status_code, status.HTTP_400_BAD_REQUEST)

    def test_guard_pending_parcels_masks_pin_and_restricts_other_roles(self):
        pending = Parcel.objects.create(
            flat=self.flat_101,
            resident=self.resident_a,
            carrier=self.carrier,
            shelf=self.shelf_main,
            received_by=self.guard,
            status="AWAITING_PICKUP",
        )
        Parcel.objects.create(
            flat=self.flat_101,
            resident=self.resident_a,
            carrier=self.carrier,
            received_by=self.guard,
            status="HANDED_OVER",
            pickup_pin="",
        )

        self.client.force_authenticate(user=self.guard)
        res = self.client.get("/api/parcels/pending/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        parcel_ids = [item["parcel_id"] for item in res.data]
        self.assertIn(pending.parcel_id, parcel_ids)
        self.assertEqual(len(parcel_ids), 1)
        # Guard must not receive resident pickup_pin in serialized output
        self.assertIsNone(res.data[0]["pickup_pin"])

        self.client.force_authenticate(user=self.resident_a)
        self.assertEqual(self.client.get("/api/parcels/pending/").status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        self.assertEqual(self.client.get("/api/parcels/pending/").status_code, status.HTTP_403_FORBIDDEN)

    def test_delivery_policy_fallback_precedence_and_invalid_delivery_type(self):
        # 1. With no policy rows in DB, fallback policy resolves cleanly for all supported categories
        self.assertEqual(CommunityDeliveryPolicy.objects.count(), 0)
        self.assertEqual(TowerDeliveryPolicy.objects.count(), 0)

        fallback_normal, is_override = get_effective_delivery_policy(self.tower, "NORMAL")
        self.assertFalse(is_override)
        self.assertIsNone(fallback_normal.id)
        self.assertEqual(fallback_normal.delivery_type, "NORMAL")
        self.assertEqual(fallback_normal.delivery_mode, "GATEHOUSE_ONLY")
        self.assertFalse(fallback_normal.allow_direct_to_flat)

        fallback_food, _ = get_effective_delivery_policy(self.tower, "FOOD")
        self.assertTrue(fallback_food.bypass_storage_shelf)
        fallback_hv, _ = get_effective_delivery_policy(self.tower, "HIGH_VALUE")
        self.assertTrue(fallback_hv.require_extra_verification)
        self.assertTrue(fallback_hv.require_resident_presence)

        # 2. Unsupported delivery_type on parcel intake is rejected with 400
        self.client.force_authenticate(user=self.guard)
        invalid_type_res = self.client.post(
            "/api/parcels/intake/",
            {
                "flat": self.flat_101.id,
                "carrier": self.carrier.id,
                "shelf": self.shelf_main.id,
                "delivery_type": "DRONE",
            },
            format="json",
        )
        self.assertEqual(invalid_type_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 3. CommunityDeliveryPolicy takes precedence over fallback
        community_policy = CommunityDeliveryPolicy.objects.create(
            delivery_type="NORMAL",
            delivery_mode="DIRECT_TO_FLAT",
            allow_direct_to_flat=True,
            require_gatehouse_intake=False,
            is_active=True,
        )
        resolved_comm, is_over = get_effective_delivery_policy(self.tower, "NORMAL")
        self.assertFalse(is_over)
        self.assertEqual(resolved_comm.id, community_policy.id)

        direct_ok = self.client.post(
            "/api/parcels/intake/",
            {
                "flat": self.flat_101.id,
                "carrier": self.carrier.id,
                "delivery_location": "DIRECT_TO_FLAT",
            },
            format="json",
        )
        self.assertEqual(direct_ok.status_code, status.HTTP_201_CREATED)
        direct_parcel = Parcel.objects.get(parcel_id=direct_ok.data["parcel_id"])
        self.assertEqual(direct_parcel.status, "DELIVERED_DIRECTLY_TO_FLAT")

        # 4. TowerDeliveryPolicy takes precedence over CommunityDeliveryPolicy
        tower_policy = TowerDeliveryPolicy.objects.create(
            tower=self.tower,
            delivery_type="NORMAL",
            delivery_mode="GATEHOUSE_ONLY",
            allow_direct_to_flat=False,
            require_gatehouse_intake=True,
            is_active=True,
        )
        resolved_tower, is_over = get_effective_delivery_policy(self.tower, "NORMAL")
        self.assertTrue(is_over)
        self.assertEqual(resolved_tower.id, tower_policy.id)

        direct_blocked = self.client.post(
            "/api/parcels/intake/",
            {
                "flat": self.flat_101.id,
                "carrier": self.carrier.id,
                "delivery_location": "DIRECT_TO_FLAT",
            },
            format="json",
        )
        self.assertEqual(direct_blocked.status_code, status.HTTP_400_BAD_REQUEST)


class PickupVerificationAndHandoverRegressionTestCase(CoreParcelBaseTestCase):
    """Regression coverage for PIN/QR pickup verification, lockout, expiry, and handover completion."""

    def setUp(self):
        super().setUp()
        self.parcel = Parcel.objects.create(
            flat=self.flat_101,
            resident=self.resident_a,
            carrier=self.carrier,
            shelf=self.shelf_main,
            received_by=self.guard,
            status="AWAITING_PICKUP",
            pickup_pin="4821",
        )

    def test_pin_verification_and_handover_happy_path_and_reuse_prevention(self):
        self.client.force_authenticate(user=self.guard)

        verify_res = self.client.post(
            f"/api/parcels/{self.parcel.parcel_id}/verify/",
            {"pickup_pin": "4821"},
            format="json",
        )
        self.assertEqual(verify_res.status_code, status.HTTP_200_OK)
        self.assertTrue(verify_res.data.get("verified"))

        handover_res = self.client.post(
            f"/api/parcels/{self.parcel.parcel_id}/handover/",
            {"collected_by_role_type": "PRIMARY_RESIDENT"},
            format="json",
        )
        self.assertEqual(handover_res.status_code, status.HTTP_200_OK)

        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "HANDED_OVER")
        self.assertIsNotNone(self.parcel.handed_over_at)
        self.assertEqual(self.parcel.handed_over_by, self.guard)
        self.assertIsNone(self.parcel.shelf)
        self.assertEqual(self.parcel.pickup_pin, "")

        self.assertTrue(
            PickupVerification.objects.filter(parcel=self.parcel, verification_method="PIN").exists()
        )
        self.assertTrue(
            ShelfAssignmentHistory.objects.filter(
                parcel=self.parcel, action_type="HANDOVER_RELEASE", previous_shelf=self.shelf_main
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.resident_a, notification_type="HANDOVER", parcel=self.parcel
            ).exists()
        )

        # Duplicate handover and PIN reuse are both rejected
        dup_handover = self.client.post(
            f"/api/parcels/{self.parcel.parcel_id}/handover/",
            {"pickup_pin": "4821"},
            format="json",
        )
        self.assertEqual(dup_handover.status_code, status.HTTP_409_CONFLICT)

        reuse_verify = self.client.post(
            f"/api/parcels/{self.parcel.parcel_id}/verify/",
            {"pickup_pin": "4821"},
            format="json",
        )
        self.assertEqual(reuse_verify.status_code, status.HTTP_400_BAD_REQUEST)

    def test_handover_cannot_bypass_pin_verification(self):
        self.client.force_authenticate(user=self.guard)
        res = self.client.post(f"/api/parcels/{self.parcel.parcel_id}/handover/", {}, format="json")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "AWAITING_PICKUP")

    def test_invalid_pin_attempts_trigger_lockout_after_five_failures(self):
        self.client.force_authenticate(user=self.guard)

        # Missing PIN returns 400
        missing_res = self.client.post(f"/api/parcels/{self.parcel.parcel_id}/verify/", {}, format="json")
        self.assertEqual(missing_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 4 wrong PINs return 400 with decrementing remaining_attempts
        for expected_remaining in [4, 3, 2, 1]:
            bad_res = self.client.post(
                f"/api/parcels/{self.parcel.parcel_id}/verify/",
                {"pickup_pin": "0000"},
                format="json",
            )
            self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(bad_res.data.get("remaining_attempts"), expected_remaining)

        # 5th wrong PIN locks pickup verification (HTTP 429)
        fifth_res = self.client.post(
            f"/api/parcels/{self.parcel.parcel_id}/verify/",
            {"pickup_pin": "0000"},
            format="json",
        )
        self.assertEqual(fifth_res.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertTrue(fifth_res.data.get("locked"))

        # Even valid PIN is blocked while parcel is locked out
        valid_while_locked = self.client.post(
            f"/api/parcels/{self.parcel.parcel_id}/verify/",
            {"pickup_pin": "4821"},
            format="json",
        )
        self.assertEqual(valid_while_locked.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_expired_pin_rejected_and_hidden_after_seven_days(self):
        Parcel.objects.filter(pk=self.parcel.pk).update(
            received_at=timezone.now() - timedelta(days=8)
        )
        self.parcel.refresh_from_db()
        self.assertTrue(self.parcel.is_pin_expired)

        self.client.force_authenticate(user=self.guard)
        verify_res = self.client.post(
            f"/api/parcels/{self.parcel.parcel_id}/verify/",
            {"pickup_pin": "4821"},
            format="json",
        )
        self.assertEqual(verify_res.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.force_authenticate(user=self.resident_a)
        res_list = self.client.get("/api/resident/parcels/")
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        matching = [p for p in res_list.data if p["parcel_id"] == self.parcel.parcel_id]
        self.assertEqual(len(matching), 1)
        self.assertIsNone(matching[0]["pickup_pin"])

    def test_pickup_verify_and_handover_forbidden_for_resident_and_admin(self):
        for non_guard in [self.resident_a, self.admin]:
            self.client.force_authenticate(user=non_guard)
            self.assertEqual(
                self.client.post(
                    f"/api/parcels/{self.parcel.parcel_id}/verify/",
                    {"pickup_pin": "4821"},
                    format="json",
                ).status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                self.client.post(
                    f"/api/parcels/{self.parcel.parcel_id}/handover/",
                    {"pickup_pin": "4821"},
                    format="json",
                ).status_code,
                status.HTTP_403_FORBIDDEN,
            )

    def test_qr_pass_generation_revocation_expiry_and_confirm_handover(self):
        # Resident generates QR pass and revokes it
        self.client.force_authenticate(user=self.resident_a)
        gen1 = self.client.post(f"/api/parcels/{self.parcel.parcel_id}/qr-pass/")
        self.assertEqual(gen1.status_code, status.HTTP_201_CREATED)
        revoked_token = gen1.data["token"]

        revoke_res = self.client.post(f"/api/parcels/{self.parcel.parcel_id}/qr-pass/revoke/")
        self.assertEqual(revoke_res.status_code, status.HTTP_200_OK)

        # Guard cannot verify or hand over with revoked token
        self.client.force_authenticate(user=self.guard)
        self.assertEqual(
            self.client.post("/api/guard/verify-qr/", {"token": revoked_token}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.post("/api/guard/confirm-qr-handover/", {"token": revoked_token}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.post("/api/guard/verify-qr/", {"token": "GVQR_INVALID_TOKEN"}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )

        # Generate a fresh pass and test expiry path
        self.client.force_authenticate(user=self.resident_a)
        gen2 = self.client.post(f"/api/parcels/{self.parcel.parcel_id}/qr-pass/")
        self.assertEqual(gen2.status_code, status.HTTP_201_CREATED)
        expired_token = gen2.data["token"]
        ParcelQRPickupPass.objects.filter(id=gen2.data["qr_pass_id"]).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        self.client.force_authenticate(user=self.guard)
        self.assertEqual(
            self.client.post("/api/guard/verify-qr/", {"token": expired_token}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.post("/api/guard/confirm-qr-handover/", {"token": expired_token}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Generate active QR pass, verify via guard/verify-qr, and complete QR handover
        self.client.force_authenticate(user=self.resident_a)
        gen3 = self.client.post(f"/api/parcels/{self.parcel.parcel_id}/qr-pass/")
        self.assertEqual(gen3.status_code, status.HTTP_201_CREATED)
        active_token = gen3.data["token"]

        # Valid QR verification returns inspection condition (defaults INTACT without ParcelInspection)
        self.client.force_authenticate(user=self.guard)
        verify_qr_res = self.client.post(
            "/api/guard/verify-qr/",
            {"token": active_token},
            format="json",
        )
        self.assertEqual(verify_qr_res.status_code, status.HTTP_200_OK)
        self.assertTrue(verify_qr_res.data.get("verified"))
        self.assertEqual(verify_qr_res.data.get("parcel_id"), self.parcel.parcel_id)
        self.assertEqual(verify_qr_res.data.get("condition"), "INTACT")

        # When ParcelInspection exists, verify-qr reflects its recorded condition without handing over yet
        ParcelInspection.objects.create(
            parcel=self.parcel,
            guard=self.guard,
            condition="DAMAGED",
            remarks="Corner dent",
        )
        verify_qr_damaged = self.client.post(
            "/api/guard/verify-qr/",
            {"token": active_token},
            format="json",
        )
        self.assertEqual(verify_qr_damaged.status_code, status.HTTP_200_OK)
        self.assertEqual(verify_qr_damaged.data.get("condition"), "DAMAGED")
        self.assertEqual(verify_qr_damaged.data.get("collector_role"), "PRIMARY_RESIDENT")
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "AWAITING_PICKUP")
        qr_obj = ParcelQRPickupPass.objects.get(id=gen3.data["qr_pass_id"])
        self.assertEqual(qr_obj.verified_by_guard, self.guard)
        self.assertIsNotNone(qr_obj.verified_at)

        # Resident cannot invoke guard QR verification
        self.client.force_authenticate(user=self.resident_a)
        self.assertEqual(
            self.client.post("/api/guard/verify-qr/", {"token": active_token}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.client.force_authenticate(user=self.guard)
        confirm_res = self.client.post(
            "/api/guard/confirm-qr-handover/",
            {"token": active_token},
            format="json",
        )
        self.assertEqual(confirm_res.status_code, status.HTTP_200_OK)

        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "HANDED_OVER")
        self.assertEqual(self.parcel.pickup_pin, "")
        self.assertTrue(
            PickupVerification.objects.filter(parcel=self.parcel, verification_method="QR").exists()
        )

        # Reusing USED QR pass is rejected on both verify-qr and confirm-qr-handover
        self.assertEqual(
            self.client.post("/api/guard/verify-qr/", {"token": active_token}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.post("/api/guard/confirm-qr-handover/", {"token": active_token}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )


class ResidentVisibilityAndIDORRegressionTestCase(CoreParcelBaseTestCase):
    """Regression coverage for resident parcel scoping, cross-resident IDOR blocking, and delegation."""

    def setUp(self):
        super().setUp()
        self.parcel_a = Parcel.objects.create(
            flat=self.flat_101,
            resident=self.resident_a,
            carrier=self.carrier,
            shelf=self.shelf_main,
            received_by=self.guard,
            status="AWAITING_PICKUP",
            pickup_pin="1357",
        )
        self.parcel_b = Parcel.objects.create(
            flat=self.flat_102,
            resident=self.resident_b,
            carrier=self.carrier,
            shelf=self.shelf_main,
            received_by=self.guard,
            status="AWAITING_PICKUP",
            pickup_pin="2468",
        )

    def test_resident_parcel_list_enforces_flat_isolation_and_pin_visibility(self):
        self.client.force_authenticate(user=self.resident_a)
        res_a = self.client.get("/api/resident/parcels/")
        self.assertEqual(res_a.status_code, status.HTTP_200_OK)
        ids_a = {item["parcel_id"]: item for item in res_a.data}
        self.assertIn(self.parcel_a.parcel_id, ids_a)
        self.assertNotIn(self.parcel_b.parcel_id, ids_a)
        self.assertEqual(ids_a[self.parcel_a.parcel_id]["pickup_pin"], "1357")

        self.client.force_authenticate(user=self.resident_b)
        res_b = self.client.get("/api/resident/parcels/")
        self.assertEqual(res_b.status_code, status.HTTP_200_OK)
        ids_b = {item["parcel_id"] for item in res_b.data}
        self.assertIn(self.parcel_b.parcel_id, ids_b)
        self.assertNotIn(self.parcel_a.parcel_id, ids_b)

    def test_cross_resident_idor_blocked_on_delegation_qr_and_notifications(self):
        notif_a = Notification.objects.create(
            user=self.resident_a,
            title="New Parcel",
            message="Arrived",
            notification_type="NEW_PARCEL",
            parcel=self.parcel_a,
        )

        # Resident B cannot delegate or generate QR pass for Resident A's parcel
        self.client.force_authenticate(user=self.resident_b)
        del_res = self.client.post(
            f"/api/parcels/{self.parcel_a.parcel_id}/delegate/",
            {"flatmate_id": self.flatmate_a2.id},
            format="json",
        )
        self.assertEqual(del_res.status_code, status.HTTP_404_NOT_FOUND)

        qr_res = self.client.post(f"/api/parcels/{self.parcel_a.parcel_id}/qr-pass/")
        self.assertEqual(qr_res.status_code, status.HTTP_403_FORBIDDEN)

        # Resident B cannot mark Resident A's notification read
        notif_res = self.client.patch(f"/api/notifications/{notif_a.id}/read/")
        self.assertEqual(notif_res.status_code, status.HTTP_404_NOT_FOUND)

        # Resident A cannot delegate to a user outside their flat
        self.client.force_authenticate(user=self.resident_a)
        cross_del = self.client.post(
            f"/api/parcels/{self.parcel_a.parcel_id}/delegate/",
            {"flatmate_id": self.resident_b.id},
            format="json",
        )
        self.assertEqual(cross_del.status_code, status.HTTP_400_BAD_REQUEST)

        # Resident A can mark own notification read
        own_notif_res = self.client.patch(f"/api/notifications/{notif_a.id}/read/")
        self.assertEqual(own_notif_res.status_code, status.HTTP_200_OK)

    def test_resident_delegation_to_same_flatmate_and_revocation(self):
        self.client.force_authenticate(user=self.resident_a)
        del_res = self.client.post(
            f"/api/parcels/{self.parcel_a.parcel_id}/delegate/",
            {"flatmate_id": self.flatmate_a2.id},
            format="json",
        )
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)

        self.parcel_a.refresh_from_db()
        self.assertTrue(self.parcel_a.is_delegated)
        self.assertEqual(self.parcel_a.delegated_to, self.flatmate_a2)
        self.assertTrue(Notification.objects.filter(user=self.flatmate_a2, parcel=self.parcel_a).exists())

        rev_res = self.client.post(f"/api/parcels/{self.parcel_a.parcel_id}/revoke-delegation/")
        self.assertEqual(rev_res.status_code, status.HTTP_200_OK)
        self.parcel_a.refresh_from_db()
        self.assertFalse(self.parcel_a.is_delegated)
        self.assertIsNone(self.parcel_a.delegated_to)


class AdminManagementRBACAndStatusTransitionsRegressionTestCase(CoreParcelBaseTestCase):
    """Regression coverage for admin-only management APIs, shelf/audit RBAC, and parcel status rules."""

    def test_admin_dashboard_and_parcel_history_enforce_admin_only_rbac(self):
        Parcel.objects.create(
            flat=self.flat_101,
            resident=self.resident_a,
            carrier=self.carrier,
            shelf=self.shelf_main,
            received_by=self.guard,
            status="AWAITING_PICKUP",
        )

        self.client.force_authenticate(user=self.admin)
        dash_res = self.client.get("/api/admin/dashboard/")
        self.assertEqual(dash_res.status_code, status.HTTP_200_OK)
        self.assertIn("total_parcels", dash_res.data)
        self.assertIn("pending_parcels", dash_res.data)

        hist_res = self.client.get("/api/admin/parcel-history/")
        self.assertEqual(hist_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(hist_res.data), 1)

        for non_admin in [self.guard, self.resident_a]:
            self.client.force_authenticate(user=non_admin)
            self.assertEqual(self.client.get("/api/admin/dashboard/").status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(self.client.get("/api/admin/parcel-history/").status_code, status.HTTP_403_FORBIDDEN)

    def test_overdue_parcels_accessible_to_admin_and_guard_but_denied_to_resident(self):
        overdue_parcel = Parcel.objects.create(
            flat=self.flat_101,
            resident=self.resident_a,
            carrier=self.carrier,
            shelf=self.shelf_main,
            received_by=self.guard,
            status="AWAITING_PICKUP",
        )
        Parcel.objects.filter(pk=overdue_parcel.pk).update(
            received_at=timezone.now() - timedelta(hours=50)
        )

        for actor in [self.admin, self.guard]:
            self.client.force_authenticate(user=actor)
            res = self.client.get("/api/admin/overdue-parcels/")
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.assertIn(overdue_parcel.parcel_id, [p["parcel_id"] for p in res.data])

        self.client.force_authenticate(user=self.resident_a)
        self.assertEqual(self.client.get("/api/admin/overdue-parcels/").status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_user_management_and_guard_resident_denial(self):
        self.client.force_authenticate(user=self.admin)
        list_res = self.client.get("/api/admin/users/")
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)

        create_guard = self.client.post(
            "/api/admin/users/guard/",
            {
                "username": "new_core_guard",
                "email": "new_core_guard@example.com",
                "password": TEST_PASSWORD,
                "first_name": "Night",
                "last_name": "Guard",
                "shift": "Night",
            },
            format="json",
        )
        self.assertEqual(create_guard.status_code, status.HTTP_201_CREATED)
        created_guard_id = create_guard.data["user"]["id"]

        toggle_res = self.client.patch(f"/api/admin/users/{created_guard_id}/toggle-active/")
        self.assertEqual(toggle_res.status_code, status.HTTP_200_OK)
        self.assertFalse(toggle_res.data["is_active"])
        self.assertTrue(
            AuditLog.objects.filter(
                event_type="ACCOUNT_DEACTIVATED", target_entity_id=str(created_guard_id)
            ).exists()
        )

        for non_admin in [self.guard, self.resident_a]:
            self.client.force_authenticate(user=non_admin)
            self.assertEqual(self.client.get("/api/admin/users/").status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(
                self.client.patch(f"/api/admin/users/{self.resident_b.id}/toggle-active/").status_code,
                status.HTTP_403_FORBIDDEN,
            )

    def test_storage_shelf_and_audit_log_rbac(self):
        # Guard can read shelves but cannot create; Admin can create; Resident cannot read or create
        self.client.force_authenticate(user=self.guard)
        self.assertEqual(self.client.get("/api/shelves/").status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.post(
                "/api/shelves/",
                {"name": "GUARD-BAD-SHELF", "capacity": 5, "max_parcel_size": "SMALL"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self.client.get("/api/admin/audit-logs/").status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.resident_a)
        self.assertEqual(self.client.get("/api/shelves/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/admin/audit-logs/").status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        shelf_create = self.client.post(
            "/api/shelves/",
            {"name": "ADMIN-SHELF-B1", "capacity": 10, "max_parcel_size": "MEDIUM"},
            format="json",
        )
        self.assertEqual(shelf_create.status_code, status.HTTP_201_CREATED)

        audit_log = AuditLog.objects.create(
            event_type="PARCEL_REGISTERED",
            action_description="Seed audit check",
            actor=self.admin,
            status="SUCCESS",
        )
        self.assertEqual(self.client.get("/api/admin/audit-logs/").status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.delete(f"/api/admin/audit-logs/{audit_log.id}/").status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def test_parcel_status_transitions_and_terminal_immutability(self):
        # Attempted delivery intake creates DELIVERY_ATTEMPTED parcel with no shelf
        self.client.force_authenticate(user=self.guard)
        attempt_res = self.client.post(
            "/api/parcels/intake/",
            {
                "flat": self.flat_101.id,
                "carrier": self.carrier.id,
                "action": "ATTEMPTED",
            },
            format="json",
        )
        self.assertEqual(attempt_res.status_code, status.HTTP_201_CREATED)
        attempted_parcel = Parcel.objects.get(parcel_id=attempt_res.data["parcel_id"])
        self.assertEqual(attempted_parcel.status, "DELIVERY_ATTEMPTED")
        self.assertIsNone(attempted_parcel.shelf)

        # Valid transitions definition checks
        self.assertIn("OVERDUE", Parcel.VALID_TRANSITIONS["AWAITING_PICKUP"])
        self.assertIn("HANDED_OVER", Parcel.VALID_TRANSITIONS["AWAITING_PICKUP"])
        self.assertEqual(Parcel.VALID_TRANSITIONS["HANDED_OVER"], set())
        self.assertEqual(Parcel.VALID_TRANSITIONS["CANCELLED"], set())

        # Terminal status immutability enforced by Parcel.clean() and ParcelSerializer.validate_status()
        handed_parcel = Parcel.objects.create(
            flat=self.flat_101,
            resident=self.resident_a,
            carrier=self.carrier,
            received_by=self.guard,
            status="HANDED_OVER",
            pickup_pin="",
        )
        handed_parcel.status = "AWAITING_PICKUP"
        with self.assertRaises(DjangoValidationError):
            handed_parcel.clean()

        handed_parcel.refresh_from_db()
        serializer = ParcelSerializer(
            instance=handed_parcel,
            data={"status": "AWAITING_PICKUP"},
            partial=True,
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("status", serializer.errors)
