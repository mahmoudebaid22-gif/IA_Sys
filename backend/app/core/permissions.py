"""Server-side RBAC + fail-closed institutional scope evaluation."""

from typing import Iterable

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "org.view",
        "org.manage",
        "plan.view",
        "plan.edit",
        "plan.approve",
        "audit.view",
        "audit.execute",
        "audit.sign",
        "audit.close",
        "audit.reopen",
        "capa.view",
        "capa.manage",
        "capa.verify",
        "file.upload",
        "file.download",
        "audit_log.view",
    },
    "quality_manager": {
        "org.view",
        "plan.view",
        "plan.edit",
        "plan.approve",
        "audit.view",
        "audit.execute",
        "audit.sign",
        "audit.close",
        "capa.view",
        "capa.manage",
        "capa.verify",
        "file.upload",
        "file.download",
    },
    "auditor": {
        "org.view",
        "plan.view",
        "audit.view",
        "audit.execute",
        "audit.sign",
        "capa.view",
        "capa.manage",
        "capa.verify",
        "file.upload",
        "file.download",
    },
    "auditee": {
        "org.view",
        "plan.view",
        "audit.view",
        "audit.sign",
        "capa.view",
        "capa.manage",
        "file.upload",
        "file.download",
    },
}


def has_role_permission(role_key: str, permission: str) -> bool:
    perms = ROLE_PERMISSIONS.get(str(role_key or "").lower().strip(), set())
    return permission in perms


def scope_allows(
    *,
    user_org_id: int,
    scope_mode: str,
    allowed_factory_ids: Iterable[int],
    allowed_department_ids: Iterable[int],
    target_org_id: int,
    target_factory_id: int | None = None,
    target_department_id: int | None = None,
) -> bool:
    """
    Fail-closed scope check:
    1. Cross-organization access is always denied.
    2. scope_mode == 'all' allows all factories/departments within the same organization.
    3. scope_mode == 'factories' requires non-empty allowed_factory_ids and exact match.
    4. scope_mode == 'factory_dept' requires non-empty factory AND department match.
    5. Any unknown/empty scope mode denies by default.
    """
    if int(user_org_id) != int(target_org_id):
        return False

    mode = str(scope_mode or "").lower().strip()
    if mode == "all":
        return True

    fac_set = {int(f) for f in (allowed_factory_ids or []) if f is not None}
    dept_set = {int(d) for d in (allowed_department_ids or []) if d is not None}

    if mode == "factories":
        if not fac_set or target_factory_id is None:
            return False
        return int(target_factory_id) in fac_set

    if mode == "factory_dept":
        if not fac_set or target_factory_id is None or int(target_factory_id) not in fac_set:
            return False
        if target_department_id is not None:
            if not dept_set or int(target_department_id) not in dept_set:
                return False
        return True

    return False
