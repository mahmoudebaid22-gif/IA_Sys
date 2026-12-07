from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api.deps import (
    AuthenticatedUser,
    assert_in_scope,
    get_db,
    record_audit_event,
    require_permission,
    user_in_scope,
)
from backend.app.models.entities import Department, Factory, ReferenceDocument
from backend.app.schemas.common import (
    DepartmentCreate,
    DepartmentOut,
    DepartmentUpdate,
    FactoryCreate,
    FactoryOut,
    FactoryUpdate,
    ReferenceDocumentCreate,
    ReferenceDocumentOut,
    ReferenceDocumentUpdate,
)

router = APIRouter(tags=["organization"])


@router.get("/factories", response_model=list[FactoryOut])
def list_factories(
    current_user: AuthenticatedUser = Depends(require_permission("org.view")),
    db: Session = Depends(get_db),
):
    rows = (
        db.execute(
            select(Factory)
            .where(Factory.organization_id == current_user.organization_id)
            .order_by(Factory.id.asc())
        )
        .scalars()
        .all()
    )
    return [
        f
        for f in rows
        if user_in_scope(
            current_user,
            target_org_id=f.organization_id,
            target_factory_id=f.id,
        )
    ]


@router.post("/factories", response_model=FactoryOut, status_code=status.HTTP_201_CREATED)
def create_factory(
    payload: FactoryCreate,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    fac = Factory(
        organization_id=current_user.organization_id,
        code=payload.code.strip(),
        name=payload.name.strip(),
        name_en=payload.name_en.strip(),
        notes=payload.notes.strip(),
    )
    db.add(fac)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Factory code already exists in this organization.",
        )
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_FACTORY",
        entity_type="factory",
        entity_id=fac.id,
        details={"code": fac.code, "name": fac.name},
    )
    db.commit()
    db.refresh(fac)
    return fac


@router.patch("/factories/{factory_id}", response_model=FactoryOut)
def update_factory(
    factory_id: int,
    payload: FactoryUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    fac = db.get(Factory, factory_id)
    if fac is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factory not found.")
    assert_in_scope(current_user, target_org_id=fac.organization_id, target_factory_id=fac.id)

    if payload.code is not None:
        fac.code = payload.code.strip()
    if payload.name is not None:
        fac.name = payload.name.strip()
    if payload.name_en is not None:
        fac.name_en = payload.name_en.strip()
    if payload.notes is not None:
        fac.notes = payload.notes.strip()
    if payload.status is not None:
        fac.status = payload.status

    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Factory code already exists in this organization.",
        )

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_FACTORY",
        entity_type="factory",
        entity_id=fac.id,
        details={"code": fac.code, "name": fac.name, "status": fac.status},
    )
    db.commit()
    db.refresh(fac)
    return fac


@router.get("/departments", response_model=list[DepartmentOut])
def list_departments(
    factory_id: int | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("org.view")),
    db: Session = Depends(get_db),
):
    stmt = select(Department).where(Department.organization_id == current_user.organization_id)
    if factory_id is not None:
        stmt = stmt.where(Department.factory_id == factory_id)
    rows = db.execute(stmt.order_by(Department.id.asc())).scalars().all()
    return [
        d
        for d in rows
        if user_in_scope(
            current_user,
            target_org_id=d.organization_id,
            target_factory_id=d.factory_id,
            target_department_id=d.id,
        )
    ]


@router.post("/departments", response_model=DepartmentOut, status_code=status.HTTP_201_CREATED)
def create_department(
    payload: DepartmentCreate,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    fac = db.get(Factory, payload.factory_id)
    if fac is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factory not found.")
    assert_in_scope(current_user, target_org_id=fac.organization_id, target_factory_id=fac.id)

    dept = Department(
        organization_id=current_user.organization_id,
        factory_id=fac.id,
        name=payload.name.strip(),
        manager_name=payload.manager_name.strip(),
        manager_email=payload.manager_email.strip(),
    )
    db.add(dept)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Department name already exists in this factory.",
        )
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_DEPARTMENT",
        entity_type="department",
        entity_id=dept.id,
        details={"factory_id": fac.id, "name": dept.name},
    )
    db.commit()
    db.refresh(dept)
    return dept


@router.patch("/departments/{department_id}", response_model=DepartmentOut)
def update_department(
    department_id: int,
    payload: DepartmentUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    dept = db.get(Department, department_id)
    if dept is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found.")
    assert_in_scope(
        current_user,
        target_org_id=dept.organization_id,
        target_factory_id=dept.factory_id,
        target_department_id=dept.id,
    )

    if payload.name is not None:
        dept.name = payload.name.strip()
    if payload.manager_name is not None:
        dept.manager_name = payload.manager_name.strip()
    if payload.manager_email is not None:
        dept.manager_email = payload.manager_email.strip()
    if payload.status is not None:
        dept.status = payload.status

    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Department name already exists in this factory.",
        )

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_DEPARTMENT",
        entity_type="department",
        entity_id=dept.id,
        details={"name": dept.name, "status": dept.status},
    )
    db.commit()
    db.refresh(dept)
    return dept


@router.get("/reference-documents", response_model=list[ReferenceDocumentOut])
def list_reference_documents(
    factory_id: int | None = Query(default=None),
    department_id: int | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("org.view")),
    db: Session = Depends(get_db),
):
    stmt = select(ReferenceDocument).where(ReferenceDocument.organization_id == current_user.organization_id)
    if factory_id is not None:
        stmt = stmt.where(ReferenceDocument.factory_id == factory_id)
    if department_id is not None:
        stmt = stmt.where(ReferenceDocument.department_id == department_id)
    rows = db.execute(stmt.order_by(ReferenceDocument.id.asc())).scalars().all()
    return [
        doc
        for doc in rows
        if user_in_scope(
            current_user,
            target_org_id=doc.organization_id,
            target_factory_id=doc.factory_id,
            target_department_id=doc.department_id,
        )
    ]


@router.post("/reference-documents", response_model=ReferenceDocumentOut, status_code=status.HTTP_201_CREATED)
def create_reference_document(
    payload: ReferenceDocumentCreate,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    fac = db.get(Factory, payload.factory_id)
    if fac is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factory not found.")
    dept = db.get(Department, payload.department_id)
    if dept is None or dept.factory_id != fac.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Department not found in the specified factory.",
        )
    assert_in_scope(
        current_user,
        target_org_id=fac.organization_id,
        target_factory_id=fac.id,
        target_department_id=dept.id,
    )

    doc = ReferenceDocument(
        organization_id=current_user.organization_id,
        factory_id=fac.id,
        department_id=dept.id,
        doc_code=payload.doc_code.strip(),
        doc_title=payload.doc_title.strip(),
        issue_no=(payload.issue_no or "1").strip(),
        rev_no=(payload.rev_no or "0").strip(),
    )
    db.add(doc)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document code already exists in this department.",
        )

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="CREATE_REFERENCE_DOCUMENT",
        entity_type="reference_document",
        entity_id=doc.id,
        details={"doc_code": doc.doc_code, "department_id": dept.id},
    )
    db.commit()
    db.refresh(doc)
    return doc


@router.patch("/reference-documents/{doc_id}", response_model=ReferenceDocumentOut)
def update_reference_document(
    doc_id: int,
    payload: ReferenceDocumentUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    doc = db.get(ReferenceDocument, doc_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reference document not found.")
    assert_in_scope(
        current_user,
        target_org_id=doc.organization_id,
        target_factory_id=doc.factory_id,
        target_department_id=doc.department_id,
    )

    if payload.doc_code is not None:
        doc.doc_code = payload.doc_code.strip()
    if payload.doc_title is not None:
        doc.doc_title = payload.doc_title.strip()
    if payload.issue_no is not None:
        doc.issue_no = payload.issue_no.strip()
    if payload.rev_no is not None:
        doc.rev_no = payload.rev_no.strip()
    if payload.status is not None:
        doc.status = payload.status

    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document code already exists in this department.",
        )

    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="UPDATE_REFERENCE_DOCUMENT",
        entity_type="reference_document",
        entity_id=doc.id,
        details={"doc_code": doc.doc_code, "status": doc.status},
    )
    db.commit()
    db.refresh(doc)
    return doc


@router.delete("/reference-documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reference_document(
    doc_id: int,
    current_user: AuthenticatedUser = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    doc = db.get(ReferenceDocument, doc_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reference document not found.")
    assert_in_scope(
        current_user,
        target_org_id=doc.organization_id,
        target_factory_id=doc.factory_id,
        target_department_id=doc.department_id,
    )

    doc_code = doc.doc_code
    db.delete(doc)
    record_audit_event(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="DELETE_REFERENCE_DOCUMENT",
        entity_type="reference_document",
        entity_id=doc_id,
        details={"doc_code": doc_code},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
