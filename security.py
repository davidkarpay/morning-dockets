from fastapi import Request, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
import secrets
import hashlib
import hmac
from typing import Optional
from auth import AuthService
from database import get_session, User
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import logging

logger = logging.getLogger(__name__)

limiter = Limiter(key_func=get_remote_address)

class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://unpkg.com; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "font-src 'self' data:; "
            "connect-src 'self'"
        )
        
        return response

class CSRFProtection:
    def __init__(self, secret_key: str):
        self.secret_key = secret_key
    
    def generate_token(self) -> str:
        token = secrets.token_hex(32)
        return token
    
    def verify_token(self, token: str, session_token: str) -> bool:
        return secrets.compare_digest(token, session_token)
    
    def create_hash(self, token: str) -> str:
        return hmac.new(
            self.secret_key.encode(),
            token.encode(),
            hashlib.sha256
        ).hexdigest()

async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_session)
) -> Optional[User]:
    token = request.cookies.get("session_token")
    
    if not token:
        return None
    
    user_id = AuthService.verify_session_token(token)
    
    if not user_id:
        return None
    
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user or not user.is_verified:
        return None
    
    return user

async def require_auth(user: Optional[User] = Depends(get_current_user)) -> User:
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user

def validate_file_upload(filename: str, file_size: int, max_size: int, allowed_extensions: set) -> bool:
    if file_size > max_size:
        raise HTTPException(
            status_code=413,
            detail=f"File size exceeds maximum allowed size of {max_size / (1024*1024):.1f}MB"
        )
    
    file_ext = filename.lower().split('.')[-1] if '.' in filename else ''
    if f".{file_ext}" not in allowed_extensions:
        raise HTTPException(
            status_code=400,
            detail=f"File type not allowed. Allowed types: {', '.join(allowed_extensions)}"
        )
    
    dangerous_patterns = ['..', '/', '\\', '\x00', '%00', '%2e%2e']
    for pattern in dangerous_patterns:
        if pattern in filename:
            raise HTTPException(
                status_code=400,
                detail="Invalid filename"
            )
    
    return True

class RateLimiter:
    def __init__(self):
        self.attempts = {}
    
    def check_rate_limit(self, key: str, max_attempts: int, window_seconds: int) -> bool:
        import time
        current_time = time.time()
        
        if key not in self.attempts:
            self.attempts[key] = []
        
        self.attempts[key] = [
            t for t in self.attempts[key] 
            if current_time - t < window_seconds
        ]
        
        if len(self.attempts[key]) >= max_attempts:
            return False
        
        self.attempts[key].append(current_time)
        return True

rate_limiter = RateLimiter()