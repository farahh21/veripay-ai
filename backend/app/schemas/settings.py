from datetime import datetime
from pydantic import BaseModel, ConfigDict


class VendorAliasCreate(BaseModel):
    alias_name: str
    canonical_name: str


class VendorAliasResponse(BaseModel):
    id: int
    alias_name: str
    canonical_name: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
