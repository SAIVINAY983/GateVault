from rest_framework import permissions


class IsAdminForRag(permissions.BasePermission):
    """
    Grants full CRUD administrative authority for Knowledge Base documents.
    Strictly verifies user is active and has ADMIN role or is superuser.
    """
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user and 
            user.is_authenticated and 
            user.is_active and 
            (user.role == 'ADMIN' or user.is_superuser)
        )

    def has_object_permission(self, request, view, obj):
        return self.has_permission(request, view)


class HasKnowledgeDocumentAccess(permissions.BasePermission):
    """
    Enforces Role-Based Access Control (RBAC) on Knowledge Documents:
    - Community Admins have full access (Read, Upload, Update, Deactivate, Delete).
    - Security Guards have Read-Only access strictly to active documents where 'GUARD' is in allowed_roles.
    - Residents have Read-Only access strictly to active documents where 'RESIDENT' is in allowed_roles.
    - All modifying methods (POST, PUT, PATCH, DELETE) require Admin role.
    """
    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False

        # Write operations are strictly restricted to Administrators
        if request.method not in permissions.SAFE_METHODS:
            return bool(user.role == 'ADMIN' or user.is_superuser)

        # Residents must be approved to read community documents
        if user.role == 'RESIDENT':
            try:
                profile = getattr(user, 'resident_profile', None)
                if profile and profile.approval_status != 'APPROVED':
                    return False
            except Exception:
                return False

        return user.role in ['ADMIN', 'GUARD', 'RESIDENT'] or user.is_superuser

    def has_object_permission(self, request, view, obj):
        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False

        # Admin has access to all documents regardless of state
        if user.role == 'ADMIN' or user.is_superuser:
            return True

        # Non-admins only have Read access to ACTIVE documents
        if request.method not in permissions.SAFE_METHODS:
            return False

        if getattr(obj, 'status', None) != 'ACTIVE':
            return False

        allowed_roles = getattr(obj, 'allowed_roles', []) or []
        return user.role in allowed_roles
