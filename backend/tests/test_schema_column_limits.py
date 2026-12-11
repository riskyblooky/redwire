"""A request schema must not accept a string longer than the column that
stores it: the excess used to reach the database and come back as a
generic error instead of a field-level 422."""

from __future__ import annotations

import pytest

from models.discussion import Thread
from models.engagement_role import EngagementRole
from models.group import Group
from models.skill import Skill, SkillCategory
from schemas import discussion, rbac, skill

CASES = [
    (rbac.GroupBase, Group, ("name", "description")),
    (rbac.EngagementRoleBase, EngagementRole, ("name", "description")),
    (skill.SkillCategoryCreate, SkillCategory, ("name",)),
    (skill.SkillCategoryUpdate, SkillCategory, ("name",)),
    (skill.SkillCreate, Skill, ("name",)),
    (skill.SkillUpdate, Skill, ("name",)),
    (discussion.ThreadCreate, Thread, ("title",)),
    (discussion.ThreadUpdate, Thread, ("title",)),
]


def _max_length(field):
    for m in field.metadata:
        if getattr(m, "max_length", None) is not None:
            return m.max_length
    return None


@pytest.mark.parametrize("schema,model,fields", CASES, ids=lambda c: getattr(c, "__name__", ""))
def test_schema_fits_column(schema, model, fields):
    for name in fields:
        col = model.__table__.columns[name].type.length
        limit = _max_length(schema.model_fields[name])
        assert limit is not None and col is not None and limit <= col, (schema.__name__, name, limit, col)
