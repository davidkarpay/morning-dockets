from datetime import datetime, timedelta, timezone
from typing import Optional
import secrets
import argon2
from argon2 import PasswordHasher
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from jose import jwt, JWTError
from database import User, EmailVerification
from config import config
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import logging

logger = logging.getLogger(__name__)
ph = PasswordHasher()

class AuthService:
    @staticmethod
    def hash_password(password: str) -> str:
        return ph.hash(password)
    
    @staticmethod
    def verify_password(password: str, hash: str) -> bool:
        try:
            ph.verify(hash, password)
            if ph.check_needs_rehash(hash):
                return True, ph.hash(password)
            return True, None
        except argon2.exceptions.VerifyMismatchError:
            return False, None
    
    @staticmethod
    def create_email_token() -> str:
        return secrets.token_urlsafe(32)
    
    @staticmethod
    def create_session_token(user_id: int) -> str:
        expire = datetime.now(timezone.utc) + timedelta(days=7)
        data = {
            "sub": str(user_id),
            "exp": expire,
            "iat": datetime.now(timezone.utc)
        }
        return jwt.encode(data, config.SECRET_KEY, algorithm="HS256")
    
    @staticmethod
    def verify_session_token(token: str) -> Optional[int]:
        try:
            payload = jwt.decode(token, config.SECRET_KEY, algorithms=["HS256"])
            user_id = int(payload.get("sub"))
            return user_id
        except (JWTError, ValueError):
            return None
    
    @staticmethod
    async def create_user(db: AsyncSession, email: str, password: str) -> User:
        password_hash = AuthService.hash_password(password)
        user = User(email=email, password_hash=password_hash)
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user
    
    @staticmethod
    async def authenticate_user(db: AsyncSession, email: str, password: str) -> Optional[User]:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        
        if not user:
            return None
        
        now = datetime.now(timezone.utc)
        if user.locked_until and user.locked_until > now:
            return None
        
        verified, new_hash = AuthService.verify_password(password, user.password_hash)
        
        if not verified:
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= config.MAX_LOGIN_ATTEMPTS:
                user.locked_until = now + timedelta(minutes=config.LOCKOUT_DURATION_MINUTES)
            await db.commit()
            return None
        
        if new_hash:
            user.password_hash = new_hash
        
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login = now
        await db.commit()
        
        if not user.is_verified:
            return None
        
        return user
    
    @staticmethod
    async def create_verification_token(db: AsyncSession, user_id: int) -> str:
        token = AuthService.create_email_token()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=config.TOKEN_EXPIRY_MINUTES)
        
        verification = EmailVerification(
            user_id=user_id,
            token=token,
            expires_at=expires_at
        )
        db.add(verification)
        await db.commit()
        
        return token
    
    @staticmethod
    async def verify_email_token(db: AsyncSession, token: str) -> bool:
        result = await db.execute(
            select(EmailVerification).where(
                EmailVerification.token == token,
                EmailVerification.used == False
            )
        )
        verification = result.scalar_one_or_none()
        
        if not verification:
            return False
        
        if verification.expires_at < datetime.now(timezone.utc):
            return False
        
        verification.used = True
        await db.execute(
            update(User).where(User.id == verification.user_id).values(is_verified=True)
        )
        await db.commit()
        
        return True
    
    @staticmethod
    def send_verification_email(email: str, token: str, base_url: str):
        try:
            verification_url = f"{base_url}/verify-email?token={token}"
            
            msg = MIMEMultipart()
            msg["From"] = config.SMTP_FROM
            msg["To"] = email
            msg["Subject"] = "Verify Your Email - Case Manager"
            
            body = f"""
            <html>
            <body>
                <h2>Welcome to Case Manager</h2>
                <p>Please click the link below to verify your email address:</p>
                <p><a href="{verification_url}">Verify Email</a></p>
                <p>Or copy this link: {verification_url}</p>
                <p>This link will expire in {config.TOKEN_EXPIRY_MINUTES} minutes.</p>
            </body>
            </html>
            """
            
            msg.attach(MIMEText(body, "html"))
            
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT) as server:
                if config.SMTP_USE_TLS:
                    server.starttls()
                server.login(config.SMTP_USER, config.SMTP_PASSWORD)
                server.send_message(msg)
            
            return True
        except Exception as e:
            logger.error(f"Failed to send verification email: {e}")
            return False