"""Shared authorization rules for owner, team-member, and administrator access."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import or_, select, true
from sqlalchemy.orm import Session

from backend.app.database.models import Case, CaseMember, User


def case_access_clause(user: User):
    if user.role == "admin":
        return true()
    member_case_ids = select(CaseMember.case_id).where(CaseMember.user_id == user.id)
    return or_(Case.owner_id == user.id, Case.id.in_(member_case_ids))


def get_accessible_case(
    db: Session,
    *,
    case_id: str,
    user: User,
    write: bool = False,
) -> Case | None:
    case = db.query(Case).filter(Case.id == case_id).first()
    if case is None:
        return None
    if write and case.archived_at is not None:
        return None
    if user.role == "admin" or case.owner_id == user.id:
        return case
    member = (
        db.query(CaseMember)
        .filter(CaseMember.case_id == case.id, CaseMember.user_id == user.id)
        .first()
    )
    if member is None or (write and member.permission != "analyst"):
        return None
    return case


def can_manage_case(case: Case, user: User) -> bool:
    return user.role == "admin" or case.owner_id == user.id


def require_accessible_case(db: Session, *, case_id: str, user: User, write: bool = False) -> Case:
    case = get_accessible_case(db, case_id=case_id, user=user, write=write)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    return case
