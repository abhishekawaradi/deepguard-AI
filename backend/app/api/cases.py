from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session
from fastapi import Query

from backend.app.database.database import get_db
from backend.app.database.models import Case, CaseMember, User, utc_now
from backend.app.dependencies import get_current_user
from backend.app.services.case_access import can_manage_case, case_access_clause, get_accessible_case
from backend.app.services.evidence_service import append_custody_event


router = APIRouter(
    prefix="/api/cases",
    tags=["Cases / Investigations"],
)


class CaseCreateRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    priority: str = Field(default="MEDIUM", max_length=30)


class CaseUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    status: str | None = Field(default=None, max_length=30)
    priority: str | None = Field(default=None, max_length=30)


class CaseMemberRequest(BaseModel):
    email: EmailStr
    permission: str = Field(default="reviewer", pattern="^(reviewer|analyst)$")


def serialize_case(case: Case, current_user: User | None = None) -> dict:
    permission = "unknown"
    if current_user is not None:
        if current_user.role == "admin":
            permission = "admin"
        elif case.owner_id == current_user.id:
            permission = "owner"
        else:
            member = next((item for item in case.members if item.user_id == current_user.id), None)
            permission = member.permission if member else "read_only"
    return {
        "id": case.id,
        "case_number": case.case_number,
        "title": case.title,
        "description": case.description,
        "status": case.status,
        "priority": case.priority,
        "owner_id": case.owner_id,
        "created_at": case.created_at.isoformat(),
        "updated_at": case.updated_at.isoformat(),
        "archived_at": case.archived_at.isoformat() if case.archived_at else None,
        "analysis_count": len(case.analyses),
        "current_permission": permission,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_case(
    request: CaseCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    priority = request.priority.strip().upper()

    allowed_priorities = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}

    if priority not in allowed_priorities:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid priority. Use LOW, MEDIUM, HIGH, or CRITICAL."
            ),
        )

    case_number = f"DG-{current_user.username.upper()}-{CaseNumber.next(db)}"

    case = Case(
        case_number=case_number,
        title=request.title.strip(),
        description=(
            request.description.strip()
            if request.description
            else None
        ),
        status="OPEN",
        priority=priority,
        owner_id=current_user.id,
    )

    db.add(case)
    db.commit()
    db.refresh(case)
    append_custody_event(
        db,
        action="CASE_CREATED",
        actor=current_user,
        case=case,
        details={"case_number": case.case_number, "title": case.title},
    )

    return {
        "status": "success",
        "message": "Investigation case created.",
        "case": serialize_case(case, current_user),
    }


@router.get("")
def list_cases(
    include_archived: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Case).filter(case_access_clause(current_user))
    if not include_archived:
        query = query.filter(Case.archived_at.is_(None))
    cases = query.order_by(Case.created_at.desc()).all()

    return {
        "status": "success",
        "count": len(cases),
        "cases": [serialize_case(case, current_user) for case in cases],
    }


@router.get("/{case_id}")
def get_case(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_accessible_case(db, case_id=case_id, user=current_user)

    if case is None:
        raise HTTPException(
            status_code=404,
            detail="Case not found.",
        )

    return {
        "status": "success",
        "case": serialize_case(case, current_user),
        "analyses": [
            {
                "id": analysis.id,
                "analysis_type": analysis.analysis_type,
                "filename": analysis.filename,
                "sha256": analysis.sha256,
                "prediction": analysis.prediction,
                "risk_score": analysis.risk_score,
                "risk_level": analysis.risk_level,
                "created_at": analysis.created_at.isoformat(),
            }
            for analysis in case.analyses
        ],
    }


@router.patch("/{case_id}")
def update_case(
    case_id: str,
    request: CaseUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)

    if case is None:
        raise HTTPException(
            status_code=404,
            detail="Case not found.",
        )

    if not can_manage_case(case, current_user):
        raise HTTPException(status_code=403, detail="Only the case owner or an administrator can edit case details.")

    if request.title is not None:
        case.title = request.title.strip()

    if request.description is not None:
        case.description = request.description.strip()

    if request.status is not None:
        case.status = request.status.strip().upper()

    if request.priority is not None:
        priority = request.priority.strip().upper()

        if priority not in {
            "LOW",
            "MEDIUM",
            "HIGH",
            "CRITICAL",
        }:
            raise HTTPException(
                status_code=400,
                detail="Invalid priority.",
            )

        case.priority = priority

    db.commit()
    db.refresh(case)
    append_custody_event(
        db,
        action="CASE_UPDATED",
        actor=current_user,
        case=case,
        details={"status": case.status, "priority": case.priority},
    )

    return {
        "status": "success",
        "message": "Investigation case updated.",
        "case": serialize_case(case, current_user),
    }


@router.delete("/{case_id}")
def archive_case(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a case from the active register while preserving its evidence trail."""
    case = get_accessible_case(db, case_id=case_id, user=current_user)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    if not can_manage_case(case, current_user):
        raise HTTPException(status_code=403, detail="Only the case owner or an administrator can archive a case.")
    if case.archived_at is None:
        case.archived_at = utc_now()
        append_custody_event(
            db,
            action="CASE_ARCHIVED",
            actor=current_user,
            case=case,
            details={"case_number": case.case_number, "preserved": True},
            commit=False,
        )
        db.commit()
        db.refresh(case)
    return {
        "status": "success",
        "message": "Case archived from the active register; evidence and history are preserved.",
        "case": serialize_case(case, current_user),
    }


@router.post("/{case_id}/restore")
def restore_case(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_accessible_case(db, case_id=case_id, user=current_user)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    if not can_manage_case(case, current_user):
        raise HTTPException(status_code=403, detail="Only the case owner or an administrator can restore a case.")
    if case.archived_at is not None:
        case.archived_at = None
        append_custody_event(
            db,
            action="CASE_RESTORED",
            actor=current_user,
            case=case,
            details={"case_number": case.case_number, "preserved": True},
            commit=False,
        )
        db.commit()
        db.refresh(case)
    return {
        "status": "success",
        "message": "Case restored to the active register.",
        "case": serialize_case(case, current_user),
    }


@router.get("/{case_id}/members")
def list_case_members(
    case_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    if not can_manage_case(case, current_user):
        raise HTTPException(status_code=403, detail="Only the case owner or an administrator can manage membership.")
    members = (
        db.query(CaseMember, User)
        .join(User, User.id == CaseMember.user_id)
        .filter(CaseMember.case_id == case.id)
        .order_by(CaseMember.created_at.asc())
        .all()
    )
    return {
        "case_id": case.id,
        "members": [
            {
                "user_id": member.user_id,
                "username": user.username,
                "email": user.email,
                "permission": member.permission,
                "created_at": member.created_at.isoformat(),
            }
            for member, user in members
        ],
    }


@router.put("/{case_id}/members")
def add_or_update_case_member(
    case_id: str,
    request: CaseMemberRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    if not can_manage_case(case, current_user):
        raise HTTPException(status_code=403, detail="Only the case owner or an administrator can manage membership.")
    member_user = db.query(User).filter(User.email == str(request.email).lower(), User.is_active.is_(True)).first()
    if member_user is None:
        raise HTTPException(status_code=404, detail="An active examiner account with this email was not found.")
    if member_user.id == case.owner_id:
        raise HTTPException(status_code=409, detail="The case owner already has full case access.")
    member = (
        db.query(CaseMember)
        .filter(CaseMember.case_id == case.id, CaseMember.user_id == member_user.id)
        .first()
    )
    action = "CASE_MEMBER_PERMISSION_UPDATED" if member else "CASE_MEMBER_ADDED"
    if member is None:
        member = CaseMember(
            case_id=case.id,
            user_id=member_user.id,
            permission=request.permission,
            added_by_user_id=current_user.id,
        )
        db.add(member)
    else:
        member.permission = request.permission
    db.commit()
    db.refresh(member)
    append_custody_event(
        db,
        action=action,
        actor=current_user,
        case=case,
        details={"member_user_id": member_user.id, "permission": member.permission},
    )
    return {
        "status": "success",
        "member": {
            "user_id": member_user.id,
            "username": member_user.username,
            "email": member_user.email,
            "permission": member.permission,
            "created_at": member.created_at.isoformat(),
        },
    }


@router.delete("/{case_id}/members/{member_user_id}")
def remove_case_member(
    case_id: str,
    member_user_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    case = get_accessible_case(db, case_id=case_id, user=current_user, write=True)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    if not can_manage_case(case, current_user):
        raise HTTPException(status_code=403, detail="Only the case owner or an administrator can manage membership.")
    member = (
        db.query(CaseMember)
        .filter(CaseMember.case_id == case.id, CaseMember.user_id == member_user_id)
        .first()
    )
    if member is None:
        raise HTTPException(status_code=404, detail="Case member not found.")
    db.delete(member)
    db.commit()
    append_custody_event(
        db,
        action="CASE_MEMBER_REMOVED",
        actor=current_user,
        case=case,
        details={"member_user_id": member_user_id},
    )
    return {"status": "success", "case_id": case.id, "removed_user_id": member_user_id}


class CaseNumber:
    @staticmethod
    def next(db: Session) -> int:
        count = db.query(Case).count()
        return count + 1
