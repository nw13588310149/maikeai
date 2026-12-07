from fastapi import Depends
from sqlalchemy.orm import Session
from ..core.db import get_db
from ..core.security import current_user
from ..models import User, Workspace
from .service import get_or_create_workspace, grant_trial

def current_workspace(user: User=Depends(current_user), db: Session=Depends(get_db)) -> Workspace:
    ws = get_or_create_workspace(db, user)
    grant_trial(db, ws)
    db.commit()
    return ws
