from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.models.user import User
from app.models.vendor_alias import VendorAlias
from app.routers.auth import get_current_user
from app.schemas.settings import VendorAliasCreate, VendorAliasResponse

router = APIRouter(prefix="/settings", tags=["Settings"])


@router.get("/vendor-aliases", response_model=List[VendorAliasResponse])
def list_vendor_aliases(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.query(VendorAlias).order_by(VendorAlias.canonical_name.asc()).all()


@router.post("/vendor-aliases", response_model=VendorAliasResponse)
def create_vendor_alias(req: VendorAliasCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    alias_name = req.alias_name.strip()
    canonical_name = req.canonical_name.strip()
    if not alias_name or not canonical_name:
        raise HTTPException(status_code=400, detail="Both names are required.")
    if alias_name.lower() == canonical_name.lower():
        raise HTTPException(status_code=400, detail="These are already the same name - enter the two different spellings that should be treated as one vendor.")

    # alias_name has no DB-level uniqueness constraint, and
    # normalize_vendor_alias_map builds a plain {alias: canonical} dict
    # with no defined row order - registering the same alias_name twice
    # with two DIFFERENT canonical_name values would silently make it
    # arbitrary (DB-order-dependent) which mapping verification actually
    # uses, with no warning to the user that the earlier rule stopped
    # taking effect.
    existing = next((a for a in db.query(VendorAlias).all() if a.alias_name.strip().lower() == alias_name.lower()), None)
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f'"{alias_name}" is already registered as an alias for "{existing.canonical_name}" - delete that rule first if you want to change what it maps to.',
        )

    entry = VendorAlias(alias_name=alias_name, canonical_name=canonical_name)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


@router.delete("/vendor-aliases/{alias_id}")
def delete_vendor_alias(alias_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    entry = db.query(VendorAlias).filter(VendorAlias.id == alias_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Alias not found.")
    db.delete(entry)
    db.commit()
    return {"detail": "Deleted."}
