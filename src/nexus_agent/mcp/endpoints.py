"""The single source of truth for every ERP operation the agent can perform.

Each entry is a :class:`ToolSpec`. Standard code+name CRUD resources are produced
by the :func:`crud` factory; irregular ones (auth, users, roles, org-assignments,
dimension hierarchies, onboarding) are declared explicitly.

Paths are relative to ``settings.erp_api_root`` (``/api/v1``). ``{tenantId}`` in
user/role paths is filled in by the transport from the JWT (tenant isolation:
the agent never accepts a tenant id from the prompt).
"""
from __future__ import annotations

from .spec import Param, ParamIn, ToolSpec

Q = ParamIn.QUERY
P = ParamIn.PATH
B = ParamIn.BODY

# Common list-query params used for pagination + name->id resolution (AGT-01).
_LIST_QUERY = (
    Param("search", "string", Q, False, "Filter by name/code substring; used to resolve names to ids."),
    Param("page", "integer", Q, False, "Page number (1-based)."),
    Param("pageSize", "integer", Q, False, "Items per page (max 50 injected into context)."),
)

_ID = Param("id", "string", P, True, "UUID of the target entity.")


def crud(
    *,
    plural: str,
    singular: str,
    label: str,
    path: str,
    create_body: tuple[Param, ...],
    update_body: tuple[Param, ...],
    domain: str,
    has_get: bool = True,
    delete_tool: str | None = "delete",
    delete_path_suffix: str = "",
) -> list[ToolSpec]:
    """Generate list/get/create/update/(delete|deactivate) specs for a resource."""
    specs: list[ToolSpec] = [
        ToolSpec(
            name=f"list_{plural}",
            description=f"List {label}s. Supports optional search/pagination.",
            method="GET",
            path=path,
            params=_LIST_QUERY,
            domain=domain,
        ),
        ToolSpec(
            name=f"create_{singular}",
            description=f"Create a new {label}.",
            method="POST",
            path=path,
            params=create_body,
            mutation=True,
            idempotent=False,
            domain=domain,
        ),
        ToolSpec(
            name=f"update_{singular}",
            description=f"Update fields of an existing {label} by id.",
            method="PATCH",
            path=f"{path}/{{id}}",
            params=(_ID, *update_body),
            mutation=True,
            domain=domain,
        ),
    ]
    if has_get:
        specs.insert(
            1,
            ToolSpec(
                name=f"get_{singular}",
                description=f"Get a single {label} by id.",
                method="GET",
                path=f"{path}/{{id}}",
                params=(_ID,),
                domain=domain,
            ),
        )
    if delete_tool == "delete":
        specs.append(
            ToolSpec(
                name=f"delete_{singular}",
                description=f"Delete a {label}. Irreversible; warn about dependents first.",
                method="DELETE",
                path=f"{path}/{{id}}",
                params=(_ID,),
                mutation=True,
                destructive=True,
                domain=domain,
            )
        )
    elif delete_tool == "deactivate":
        specs.append(
            ToolSpec(
                name=f"deactivate_{singular}",
                description=f"Deactivate (soft-delete) a {label}.",
                method="PATCH",
                path=f"{path}/{{id}}{delete_path_suffix}",
                params=(_ID,),
                mutation=True,
                destructive=True,
                domain=domain,
            )
        )
    return specs


_code = Param("code", "string", B, True, "Unique code for the entity.")
_name = Param("name", "string", B, True, "Display name.")
_name_upd = Param("name", "string", B, False, "New display name.")


def _build() -> list[ToolSpec]:
    specs: list[ToolSpec] = []

    # ---- Auth (AUTH-*) -----------------------------------------------------
    specs += [
        ToolSpec(
            "login", "Authenticate the service account and obtain a JWT.",
            "POST", "/auth/login",
            params=(
                Param("email", "string", B, True, "User email."),
                Param("password", "string", B, True, "User password."),
                Param("tenantSlug", "string", B, True, "Tenant slug."),
            ),
            idempotent=False, domain="auth",
        ),
        ToolSpec("get_current_user", "Fetch the current user's profile (id, tenant, roles).",
                 "GET", "/auth/me", domain="auth"),
    ]

    # ---- Onboarding (public) ----------------------------------------------
    specs += [
        ToolSpec("check_slug", "Check whether a tenant slug is available.",
                 "GET", "/onboarding/check-slug",
                 params=(Param("input", "string", Q, True, "Candidate slug."),),
                 domain="onboarding"),
        ToolSpec(
            "signup_tenant", "Create a new tenant and admin user atomically.",
            "POST", "/onboarding/signup",
            params=(
                Param("companyName", "string", B, True, "Company display name."),
                Param("slug", "string", B, True, "URL-safe identifier (3-50 chars)."),
                Param("baseCurrency", "string", B, True, "ISO 4217 base currency."),
                Param("timezone", "string", B, True, "IANA timezone."),
                Param("country", "string", B, True, "ISO 3166-1 alpha-2 country."),
                Param("currency", "string", B, True, "Default display currency."),
                Param("modules", "array", B, True, "Subscribed modules."),
                Param("adminEmail", "string", B, True, "Admin email."),
                Param("adminFirstName", "string", B, True, "Admin first name."),
                Param("adminLastName", "string", B, True, "Admin last name."),
                Param("adminPassword", "string", B, True, "Admin password (>=8, mixed)."),
                Param("plan", "string", B, False, "Subscription plan (default Trial)."),
            ),
            mutation=True, idempotent=False, domain="onboarding",
        ),
    ]

    # ---- Legal entities (deactivate, not delete) --------------------------
    specs += crud(
        plural="legal_entities", singular="legal_entity", label="legal entity",
        path="/entities", domain="entities",
        create_body=(
            Param("slug", "string", B, True, "URL-safe identifier, unique per tenant."),
            Param("name", "string", B, True, "Full legal name."),
            Param("country", "string", B, True, "ISO 3166-1 alpha-2 country code."),
            Param("currency", "string", B, True, "ISO 4217 currency code."),
            Param("taxIdPlaintext", "string", B, False, "Tax registration number."),
        ),
        update_body=(
            Param("name", "string", B, False, "New legal name."),
            Param("country", "string", B, False, "New country."),
            Param("currency", "string", B, False, "New currency."),
            Param("slug", "string", B, False, "New slug."),
        ),
        delete_tool="deactivate", delete_path_suffix="/deactivate",
    )

    # ---- Enterprise info & hierarchy --------------------------------------
    specs += [
        ToolSpec("get_enterprise_info", "Get enterprise name, short name, primary industry.",
                 "GET", "/enterprise/info", domain="enterprise"),
        ToolSpec(
            "upsert_enterprise_info", "Create or update the enterprise profile.",
            "POST", "/enterprise/info",
            params=(
                Param("name", "string", B, True, "Full enterprise name."),
                Param("shortName", "string", B, True, "Abbreviated name."),
                Param("primaryIndustryId", "string", B, False, "Industry dimension member id."),
            ),
            mutation=True, domain="enterprise",
        ),
        ToolSpec("get_enterprise_hierarchy", "Get the computed full org hierarchy tree.",
                 "GET", "/enterprise/hierarchy",
                 params=(Param("rebuild", "boolean", Q, False, "Force recompute."),),
                 domain="enterprise"),
        ToolSpec("rebuild_enterprise_hierarchy", "Force-rebuild the hierarchy view.",
                 "POST", "/enterprise/hierarchy/rebuild", mutation=True, domain="enterprise"),
    ]

    # ---- Branches ----------------------------------------------------------
    specs += crud(
        plural="branches", singular="branch", label="branch",
        path="/enterprise/branches", domain="structure",
        create_body=(
            _code, _name,
            Param("legalEntityId", "string", B, True, "Parent legal entity id."),
            Param("city", "string", B, False, "City of the branch."),
        ),
        update_body=(
            _name_upd,
            Param("legalEntityId", "string", B, False, "New parent legal entity id."),
            Param("city", "string", B, False, "New city."),
        ),
    )

    # ---- Business units ----------------------------------------------------
    specs += crud(
        plural="business_units", singular="business_unit", label="business unit",
        path="/enterprise/business-units", domain="structure",
        create_body=(
            _code, _name,
            Param("unitType", "string", B, False, "Unit type.", enum=("Standard", "Shared", "Virtual")),
        ),
        update_body=(
            _name_upd,
            Param("unitType", "string", B, False, "New unit type.", enum=("Standard", "Shared", "Virtual")),
        ),
    )

    # ---- Cost centers (extra budget fields) --------------------------------
    specs += crud(
        plural="cost_centers", singular="cost_center", label="cost center",
        path="/enterprise/cost-centers", domain="dimensions",
        create_body=(
            _code, _name,
            Param("annualBudget", "number", B, False, "Optional annual budget amount."),
            Param("currencyCode", "string", B, False, "ISO 4217 currency for the budget."),
        ),
        update_body=(
            _name_upd,
            Param("annualBudget", "number", B, False, "New annual budget."),
            Param("currencyCode", "string", B, False, "New budget currency."),
        ),
    )

    # ---- Departments (extra managerId) ------------------------------------
    specs += crud(
        plural="departments", singular="department", label="department",
        path="/enterprise/departments", domain="dimensions",
        create_body=(_code, _name, Param("managerId", "string", B, False, "People/HR manager id.")),
        update_body=(_name_upd,),
    )

    # ---- Simple code+name dimension members --------------------------------
    _simple = [
        ("divisions", "division", "division", "/enterprise/divisions"),
        ("profit_centers", "profit_center", "profit center", "/enterprise/profit-centers"),
        ("regions", "region", "region", "/enterprise/regions"),
        ("org_countries", "org_country", "org country", "/enterprise/org-countries"),
        ("shared_service_centers", "shared_service_center", "shared service center",
         "/enterprise/shared-service-centers"),
        ("industries", "industry", "industry", "/enterprise/industries"),
        ("sets", "set", "set", "/enterprise/sets"),
    ]
    for plural, singular, label, path in _simple:
        # industries update allows code too
        upd = (_name_upd,) if singular != "industry" else (
            Param("code", "string", B, False, "New code."), _name_upd)
        specs += crud(
            plural=plural, singular=singular, label=label, path=path, domain="dimensions",
            create_body=(_code, _name), update_body=upd,
        )

    # ---- Locations (rich address) -----------------------------------------
    _addr = (
        Param("description", "string", B, False, "Optional description."),
        Param("latitude", "number", B, False, "GPS latitude."),
        Param("longitude", "number", B, False, "GPS longitude."),
        Param("addressLine1", "string", B, False, "Street address line 1."),
        Param("addressLine2", "string", B, False, "Street address line 2."),
        Param("addressLine3", "string", B, False, "Street address line 3."),
        Param("city", "string", B, False, "City."),
        Param("state", "string", B, False, "State / province."),
        Param("county", "string", B, False, "County."),
        Param("zipCode", "string", B, False, "Postal / ZIP code."),
        Param("country", "string", B, False, "ISO country code."),
        Param("locationSetId", "string", B, False, "Group into a set."),
    )
    specs += crud(
        plural="locations", singular="location", label="location",
        path="/enterprise/locations", domain="structure",
        create_body=(_code, _name, *_addr),
        update_body=_addr,
    )

    # ---- Org assignments (never deleted; closed) --------------------------
    _ORG_TYPES = (
        "LegalEntity", "Branch", "BusinessUnit", "Division", "Department", "CostCenter",
        "ProfitCenter", "Region", "Country", "SharedServiceCenter", "Industry", "Set", "Location",
    )
    _ROLES = (
        "RollsUpToDivision", "RollsUpToRegion", "RollsUpToDepartment", "RollsUpToCostCenter",
        "RollsUpToProfitCenter", "BelongsToLegalEntity", "OperatedByLE", "ManagedByBU",
        "ServedBySSC", "ClassifiedAsIndustry", "GroupedIntoSet",
    )
    specs += [
        ToolSpec(
            "list_org_assignments", "Query org assignments by source or target entity.",
            "GET", "/enterprise/org-assignments",
            params=(
                Param("sourceType", "string", Q, False, "Source entity type.", enum=_ORG_TYPES),
                Param("sourceId", "string", Q, False, "Source entity id."),
                Param("targetType", "string", Q, False, "Target entity type.", enum=_ORG_TYPES),
                Param("targetId", "string", Q, False, "Target entity id."),
                Param("activeOnly", "boolean", Q, False, "Only currently-open assignments."),
            ),
            domain="assignments",
        ),
        ToolSpec(
            "create_org_assignment", "Create a role-typed, effective-dated edge between two org entities.",
            "POST", "/enterprise/org-assignments",
            params=(
                Param("sourceType", "string", B, True, "Source entity type.", enum=_ORG_TYPES),
                Param("sourceId", "string", B, True, "Source entity id."),
                Param("targetType", "string", B, True, "Target entity type.", enum=_ORG_TYPES),
                Param("targetId", "string", B, True, "Target entity id."),
                Param("role", "string", B, True, "Assignment role constant.", enum=_ROLES),
                Param("effectiveFrom", "string", B, False, "ISO YYYY-MM-DD (default today)."),
                Param("effectiveTo", "string", B, False, "ISO YYYY-MM-DD (default open-ended)."),
            ),
            mutation=True, idempotent=False, domain="assignments",
        ),
        ToolSpec(
            "close_org_assignment", "Close (end) an existing assignment. History is preserved.",
            "PATCH", "/enterprise/org-assignments/{id}/close",
            params=(_ID, Param("closingDate", "string", B, False, "ISO YYYY-MM-DD (default today).")),
            mutation=True, domain="assignments",
        ),
    ]

    # ---- Dimension hierarchies --------------------------------------------
    specs += [
        ToolSpec(
            "list_dimension_hierarchies", "List dimension hierarchies, optionally by type.",
            "GET", "/enterprise/dimension-hierarchies",
            params=(Param("dimensionType", "string", Q, False, "Filter by dimension type."),),
            domain="hierarchy",
        ),
        ToolSpec("get_dimension_hierarchy", "Get a hierarchy with its full node tree.",
                 "GET", "/enterprise/dimension-hierarchies/{id}", params=(_ID,), domain="hierarchy"),
        ToolSpec(
            "create_dimension_hierarchy", "Create a new hierarchy version.",
            "POST", "/enterprise/dimension-hierarchies",
            params=(
                Param("dimensionType", "string", B, True, "Dimension type.",
                      enum=("Division", "Region", "Department", "CostCenter", "ProfitCenter", "Country")),
                Param("name", "string", B, True, "Hierarchy name."),
                Param("versionLabel", "string", B, True, "Version identifier (e.g. FY2026)."),
                Param("effectiveFrom", "string", B, False, "ISO date (default today)."),
                Param("effectiveTo", "string", B, False, "ISO date (default open-ended)."),
            ),
            mutation=True, idempotent=False, domain="hierarchy",
        ),
        ToolSpec(
            "add_hierarchy_node", "Add a dimension member as a node in a hierarchy.",
            "POST", "/enterprise/dimension-hierarchies/{id}/nodes",
            params=(
                _ID,
                Param("memberId", "string", B, True, "Dimension member id to add."),
                Param("parentMemberId", "string", B, False, "Parent member id (root if omitted)."),
                Param("displayOrder", "integer", B, False, "Sibling ordering."),
            ),
            mutation=True, domain="hierarchy",
        ),
        ToolSpec(
            "move_hierarchy_node", "Move a node to a new parent within a hierarchy.",
            "PATCH", "/enterprise/dimension-hierarchies/{id}/nodes/{memberId}/parent",
            params=(
                _ID,
                Param("memberId", "string", P, True, "Member id being moved."),
                Param("parentMemberId", "string", B, False, "New parent member id."),
            ),
            mutation=True, domain="hierarchy",
        ),
        ToolSpec(
            "remove_hierarchy_node", "Remove a node from a hierarchy.",
            "DELETE", "/enterprise/dimension-hierarchies/{id}/nodes/{memberId}",
            params=(_ID, Param("memberId", "string", P, True, "Member id to remove.")),
            mutation=True, destructive=True, domain="hierarchy",
        ),
    ]

    # ---- Users (tenant-scoped) --------------------------------------------
    _T = Param("tenantId", "string", P, True, "Tenant id (filled from JWT).")
    specs += [
        ToolSpec("list_users", "List users in the tenant.",
                 "GET", "/tenants/{tenantId}/users",
                 params=(_T, *_LIST_QUERY), domain="users"),
        ToolSpec("get_user", "Get a user by id.",
                 "GET", "/tenants/{tenantId}/users/{id}", params=(_T, _ID), domain="users"),
        ToolSpec(
            "create_user", "Register a new user in the tenant.",
            "POST", "/tenants/{tenantId}/users",
            params=(
                _T,
                Param("email", "string", B, True, "Unique email within the tenant."),
                Param("firstName", "string", B, True, "First name."),
                Param("lastName", "string", B, True, "Last name."),
                Param("password", "string", B, True, "Password (>=8, mixed)."),
                Param("role", "string", B, True, "Initial role name."),
            ),
            mutation=True, idempotent=False, domain="users",
        ),
        ToolSpec(
            "assign_role_to_user", "Add a single role to a user.",
            "PATCH", "/tenants/{tenantId}/users/{id}/assign-role",
            params=(_T, _ID, Param("role", "string", B, True, "Role name to add.")),
            mutation=True, domain="users",
        ),
        ToolSpec(
            "set_user_roles", "Replace all roles on a user.",
            "PUT", "/tenants/{tenantId}/users/{id}/roles",
            params=(_T, _ID, Param("roles", "array", B, True, "Full list of role names.")),
            mutation=True, domain="users",
        ),
        ToolSpec("deactivate_user", "Deactivate a user.",
                 "PATCH", "/tenants/{tenantId}/users/{id}/deactivate",
                 params=(_T, _ID), mutation=True, destructive=True, domain="users"),
        ToolSpec("list_user_entity_access", "List entity-access grants for a user.",
                 "GET", "/tenants/{tenantId}/users/{id}/entity-access",
                 params=(_T, _ID), domain="users"),
        ToolSpec(
            "grant_entity_access", "Grant a user access to a legal entity.",
            "POST", "/tenants/{tenantId}/users/{id}/entity-access",
            params=(_T, _ID, Param("entityId", "string", B, True, "Legal entity id.")),
            mutation=True, domain="users",
        ),
        ToolSpec(
            "revoke_entity_access", "Revoke a user's access to a legal entity.",
            "DELETE", "/tenants/{tenantId}/users/{id}/entity-access/{entityId}",
            params=(_T, _ID, Param("entityId", "string", P, True, "Legal entity id.")),
            mutation=True, destructive=True, domain="users",
        ),
    ]

    # ---- Roles & permissions ----------------------------------------------
    specs += [
        ToolSpec("list_permissions", "List all system permissions grouped by category.",
                 "GET", "/permissions", domain="rbac"),
        ToolSpec("list_roles", "List all roles for the tenant.",
                 "GET", "/tenants/{tenantId}/roles", params=(_T,), domain="rbac"),
        ToolSpec("get_role", "Get role detail including permissions.",
                 "GET", "/tenants/{tenantId}/roles/{roleId}",
                 params=(_T, Param("roleId", "string", P, True, "Role id.")), domain="rbac"),
        ToolSpec(
            "create_role", "Create a new role with a set of permissions.",
            "POST", "/tenants/{tenantId}/roles",
            params=(
                _T,
                Param("name", "string", B, True, "Role name."),
                Param("permissions", "array", B, True, "Permission constants."),
            ),
            mutation=True, idempotent=False, domain="rbac",
        ),
        ToolSpec(
            "update_role_permissions", "Replace the permissions on a role.",
            "PATCH", "/tenants/{tenantId}/roles/{roleId}/permissions",
            params=(_T, Param("roleId", "string", P, True, "Role id."),
                    Param("permissions", "array", B, True, "Full permission list.")),
            mutation=True, domain="rbac",
        ),
        ToolSpec("delete_role", "Delete a role (only if no users assigned).",
                 "DELETE", "/tenants/{tenantId}/roles/{roleId}",
                 params=(_T, Param("roleId", "string", P, True, "Role id.")),
                 mutation=True, destructive=True, domain="rbac"),
    ]

    # =======================================================================
    # Cross-module business suite (Org is above; below are HR / PM / Sales).
    # These target the wider Nexus Enterprise Suite. Where a module's real API
    # is still in development, the tool routes cleanly and works against the
    # mock backend; point it at the live route once that module ships.
    # =======================================================================

    # ---- HR module ---------------------------------------------------------
    specs += crud(
        plural="employees", singular="employee", label="employee",
        path="/hr/employees", domain="hr",
        create_body=(
            _code, _name,
            Param("email", "string", B, False, "Work email."),
            Param("title", "string", B, False, "Job title."),
            Param("departmentId", "string", B, False, "Department id."),
            Param("managerId", "string", B, False, "Line manager id."),
        ),
        update_body=(
            _name_upd,
            Param("title", "string", B, False, "New job title."),
            Param("departmentId", "string", B, False, "New department id."),
            Param("managerId", "string", B, False, "New line manager id."),
        ),
    )
    specs += crud(
        plural="job_positions", singular="job_position", label="job position",
        path="/hr/positions", domain="hr",
        create_body=(_code, _name, Param("grade", "string", B, False, "Pay grade / band.")),
        update_body=(_name_upd, Param("grade", "string", B, False, "New grade.")),
    )
    specs += [
        ToolSpec("list_leave_requests", "List employee leave/time-off requests.",
                 "GET", "/hr/leave-requests",
                 params=(Param("employeeId", "string", Q, False, "Filter by employee id."),
                         Param("status", "string", Q, False, "Filter by status.",
                               enum=("Pending", "Approved", "Rejected")), *_LIST_QUERY),
                 domain="hr"),
        ToolSpec(
            "create_leave_request", "File a leave/time-off request for an employee.",
            "POST", "/hr/leave-requests",
            params=(
                Param("employeeId", "string", B, True, "Employee id."),
                Param("type", "string", B, True, "Leave type.",
                      enum=("Annual", "Sick", "Unpaid", "Parental")),
                Param("startDate", "string", B, True, "ISO YYYY-MM-DD."),
                Param("endDate", "string", B, True, "ISO YYYY-MM-DD."),
                Param("note", "string", B, False, "Optional note."),
            ),
            mutation=True, idempotent=False, domain="hr",
        ),
        ToolSpec("approve_leave_request", "Approve or reject a pending leave request.",
                 "PATCH", "/hr/leave-requests/{id}/decision",
                 params=(_ID, Param("decision", "string", B, True, "Decision.",
                                    enum=("Approved", "Rejected")),
                         Param("reason", "string", B, False, "Optional reason.")),
                 mutation=True, domain="hr"),
    ]

    # ---- Project Management (PM) module ------------------------------------
    specs += crud(
        plural="projects", singular="project", label="project",
        path="/pm/projects", domain="pm",
        create_body=(
            _code, _name,
            Param("status", "string", B, False, "Project status.",
                  enum=("Planned", "Active", "OnHold", "Completed", "Cancelled")),
            Param("startDate", "string", B, False, "ISO start date."),
            Param("endDate", "string", B, False, "ISO target end date."),
            Param("managerId", "string", B, False, "Project manager id."),
            Param("budget", "number", B, False, "Project budget."),
        ),
        update_body=(
            _name_upd,
            Param("status", "string", B, False, "New status.",
                  enum=("Planned", "Active", "OnHold", "Completed", "Cancelled")),
            Param("endDate", "string", B, False, "New target end date."),
            Param("managerId", "string", B, False, "New project manager id."),
        ),
    )
    specs += [
        ToolSpec("list_project_tasks", "List tasks, optionally within a project.",
                 "GET", "/pm/tasks",
                 params=(Param("projectId", "string", Q, False, "Filter by project id."),
                         Param("assigneeId", "string", Q, False, "Filter by assignee."),
                         Param("status", "string", Q, False, "Filter by status."), *_LIST_QUERY),
                 domain="pm"),
        ToolSpec(
            "create_project_task", "Create a task inside a project.",
            "POST", "/pm/tasks",
            params=(
                Param("projectId", "string", B, True, "Parent project id."),
                Param("title", "string", B, True, "Task title."),
                Param("assigneeId", "string", B, False, "Assignee (employee/user id)."),
                Param("dueDate", "string", B, False, "ISO due date."),
                Param("priority", "string", B, False, "Priority.",
                      enum=("Low", "Medium", "High", "Urgent")),
            ),
            mutation=True, idempotent=False, domain="pm",
        ),
        ToolSpec("update_project_task", "Update a task's status/assignee/due date.",
                 "PATCH", "/pm/tasks/{id}",
                 params=(_ID, Param("status", "string", B, False, "New status.",
                                    enum=("Todo", "InProgress", "Blocked", "Done")),
                         Param("assigneeId", "string", B, False, "New assignee id."),
                         Param("dueDate", "string", B, False, "New due date.")),
                 mutation=True, domain="pm"),
        ToolSpec("delete_project_task", "Delete a task.",
                 "DELETE", "/pm/tasks/{id}", params=(_ID,),
                 mutation=True, destructive=True, domain="pm"),
    ]

    # ---- Sales / CRM module ------------------------------------------------
    specs += crud(
        plural="customers", singular="customer", label="customer",
        path="/crm/customers", domain="sales",
        create_body=(
            _code, _name,
            Param("email", "string", B, False, "Primary contact email."),
            Param("industryId", "string", B, False, "Industry classification id."),
            Param("ownerId", "string", B, False, "Account owner (user id)."),
        ),
        update_body=(_name_upd, Param("ownerId", "string", B, False, "New account owner id.")),
    )
    specs += [
        ToolSpec("list_leads", "List sales leads.",
                 "GET", "/crm/leads",
                 params=(Param("status", "string", Q, False, "Filter by status.",
                               enum=("New", "Working", "Qualified", "Unqualified")), *_LIST_QUERY),
                 domain="sales"),
        ToolSpec(
            "create_lead", "Create a new sales lead.",
            "POST", "/crm/leads",
            params=(
                Param("name", "string", B, True, "Lead / contact name."),
                Param("email", "string", B, False, "Contact email."),
                Param("source", "string", B, False, "Lead source."),
                Param("ownerId", "string", B, False, "Owner (user id)."),
            ),
            mutation=True, idempotent=False, domain="sales",
        ),
        ToolSpec("convert_lead", "Convert a qualified lead into a customer + opportunity.",
                 "POST", "/crm/leads/{id}/convert",
                 params=(_ID, Param("opportunityName", "string", B, False, "Name for the new opportunity."),
                         Param("amount", "number", B, False, "Opportunity amount.")),
                 mutation=True, idempotent=False, domain="sales"),
        ToolSpec("list_opportunities", "List sales opportunities.",
                 "GET", "/crm/opportunities",
                 params=(Param("customerId", "string", Q, False, "Filter by customer."),
                         Param("stage", "string", Q, False, "Filter by pipeline stage."), *_LIST_QUERY),
                 domain="sales"),
        ToolSpec(
            "create_opportunity", "Create a sales opportunity for a customer.",
            "POST", "/crm/opportunities",
            params=(
                Param("name", "string", B, True, "Opportunity name."),
                Param("customerId", "string", B, True, "Customer id."),
                Param("amount", "number", B, False, "Deal amount."),
                Param("stage", "string", B, False, "Pipeline stage.",
                      enum=("Prospecting", "Qualification", "Proposal", "Negotiation", "ClosedWon", "ClosedLost")),
                Param("closeDate", "string", B, False, "Expected close date (ISO)."),
            ),
            mutation=True, idempotent=False, domain="sales",
        ),
        ToolSpec("update_opportunity", "Update an opportunity's stage/amount/close date.",
                 "PATCH", "/crm/opportunities/{id}",
                 params=(_ID, Param("stage", "string", B, False, "New stage."),
                         Param("amount", "number", B, False, "New amount."),
                         Param("closeDate", "string", B, False, "New close date.")),
                 mutation=True, domain="sales"),
    ]

    # ---- Health ------------------------------------------------------------
    specs.append(ToolSpec("health_check", "Check ERP backend health (DB + Redis).",
                          "GET", "/health", domain="system"))
    return specs


ALL_TOOLS: list[ToolSpec] = _build()
TOOLS_BY_NAME: dict[str, ToolSpec] = {t.name: t for t in ALL_TOOLS}

# ---------------------------------------------------------------------------
# Business-module taxonomy. Each tool's fine-grained `domain` rolls up to a
# coarse-grained business module. Deployments can enable/disable whole modules
# (e.g. run only `org`+`finance` against the live API, or all in a demo) via
# settings.enabled_modules -> ToolRegistry filters on this.
# ---------------------------------------------------------------------------
DOMAIN_TO_MODULE: dict[str, str] = {
    "auth": "core",
    "system": "core",
    "onboarding": "core",
    "users": "admin",
    "rbac": "admin",
    "enterprise": "org",
    "entities": "org",
    "structure": "org",
    "dimensions": "org",
    "assignments": "org",
    "hierarchy": "org",
    "hr": "hr",
    "pm": "pm",
    "sales": "sales",
}

ALL_MODULES: tuple[str, ...] = tuple(dict.fromkeys(DOMAIN_TO_MODULE.values()))


def module_of(spec: ToolSpec) -> str:
    # Explicit module (set by plugins) wins; built-ins derive from their domain.
    return spec.module or DOMAIN_TO_MODULE.get(spec.domain, "core")


def tool_count() -> int:
    return len(ALL_TOOLS)


def module_counts() -> dict[str, int]:
    out: dict[str, int] = {}
    for t in ALL_TOOLS:
        out[module_of(t)] = out.get(module_of(t), 0) + 1
    return out
