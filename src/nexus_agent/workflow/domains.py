"""Concrete domain playbooks for the Nexus Finance ERP."""
from __future__ import annotations

from .engine import Workflow, WorkflowRegistry, WorkflowStep

REORG = Workflow(
    name="org-reorg",
    description="Move an org entity from one parent to another, preserving history.",
    triggers=("reorg", "reorganise", "reorganize", "move business unit", "move division",
              "move branch", "move department", "move cost center"),
    steps=(
        WorkflowStep(1, "list_org_assignments", "Find the current active assignment for the entity.", group=1),
        WorkflowStep(2, "close_org_assignment", "Close the existing assignment (effectiveTo = move date).", group=2),
        WorkflowStep(3, "create_org_assignment", "Create the new assignment to the new parent.", group=2),
    ),
    notes="Steps 2 and 3 are one atomic reorg. If step 3 fails after step 2, warn the user "
          "the entity is currently unassigned and offer to re-create the original assignment.",
)

STANDUP_LEGAL_ENTITY = Workflow(
    name="standup-legal-entity",
    description="Stand up a new legal entity with a branch and a cost center.",
    triggers=("new legal entity with", "set up a new legal entity", "legal entity with a branch",
              "with a branch and cost center", "onboard a legal entity"),
    steps=(
        WorkflowStep(1, "create_legal_entity", "Create the legal entity (need slug, name, country, currency).", group=1),
        WorkflowStep(2, "create_branch", "Create the branch under the new legal entity's id.", group=2),
        WorkflowStep(3, "create_cost_center", "Create the cost center.", group=3),
    ),
    notes="Resolve the new legalEntityId from step 1 before step 2. Confirm after each group.",
)

TENANT_ONBOARDING = Workflow(
    name="tenant-onboarding",
    description="Provision a brand-new tenant and its admin user.",
    triggers=("new tenant", "create a tenant", "onboard a tenant", "sign up", "signup"),
    steps=(
        WorkflowStep(1, "check_slug", "Verify the requested slug is available.", group=1),
        WorkflowStep(2, "signup_tenant", "Create the tenant + admin atomically once the slug is free.", group=1),
    ),
    notes="If the slug is taken, suggest close alternatives and re-check before signup.",
)


def default_registry() -> WorkflowRegistry:
    return WorkflowRegistry([REORG, STANDUP_LEGAL_ENTITY, TENANT_ONBOARDING])
