from fastapi import FastAPI, Request, Depends, HTTPException, Form, UploadFile, File, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, FileResponse
import json
import numpy as np
import pandas as pd
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from typing import List, Optional
import uvicorn
import logging
from pathlib import Path
import uuid
from datetime import datetime
import json

from database import init_db, get_session, User, Upload, Report
from auth import AuthService
from security import SecurityHeaders, CSRFProtection, get_current_user, require_auth, validate_file_upload, limiter, rate_limiter
from csv_parser import CSVParser
from report_generator import ReportGenerator, WEASYPRINT_AVAILABLE
from config import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Case Manager")
app.add_middleware(SecurityHeaders)

templates = Jinja2Templates(directory="templates")
csrf = CSRFProtection(config.SECRET_KEY)

@app.on_event("startup")
async def startup():
    await init_db()
    logger.info("Database initialized")

@app.get("/", response_class=HTMLResponse)
async def root(request: Request, user: Optional[User] = Depends(get_current_user)):
    if user:
        return RedirectResponse(url="/dashboard", status_code=303)
    return RedirectResponse(url="/login", status_code=303)

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    csrf_token = csrf.generate_token()
    response = templates.TemplateResponse(
        "login.html",
        {"request": request, "csrf_token": csrf_token}
    )
    response.set_cookie("csrf_token", csrf_token, httponly=True, samesite="strict")
    return response

@app.post("/login")
@limiter.limit("5/minute")
async def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    csrf_token: str = Form(...),
    db: AsyncSession = Depends(get_session)
):
    stored_csrf = request.cookies.get("csrf_token")
    if not csrf.verify_token(csrf_token, stored_csrf):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    
    if not rate_limiter.check_rate_limit(f"login:{email}", 5, 300):
        raise HTTPException(status_code=429, detail="Too many login attempts")
    
    user = await AuthService.authenticate_user(db, email, password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    session_token = AuthService.create_session_token(user.id)
    response = RedirectResponse(url="/dashboard", status_code=303)
    response.set_cookie(
        "session_token",
        session_token,
        httponly=True,
        secure=True,
        samesite="strict",
        max_age=7*24*60*60
    )
    
    return response

@app.get("/signup", response_class=HTMLResponse)
async def signup_page(request: Request):
    csrf_token = csrf.generate_token()
    response = templates.TemplateResponse(
        "signup.html",
        {"request": request, "csrf_token": csrf_token}
    )
    response.set_cookie("csrf_token", csrf_token, httponly=True, samesite="strict")
    return response

@app.post("/signup")
@limiter.limit("3/hour")
async def signup(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    csrf_token: str = Form(...),
    db: AsyncSession = Depends(get_session)
):
    stored_csrf = request.cookies.get("csrf_token")
    if not csrf.verify_token(csrf_token, stored_csrf):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    
    if password != confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match")
    
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    
    existing = await db.execute(select(User).where(User.email == email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered")
    
    user = await AuthService.create_user(db, email, password)
    token = await AuthService.create_verification_token(db, user.id)
    
    base_url = f"{request.url.scheme}://{request.url.netloc}"
    AuthService.send_verification_email(email, token, base_url)
    
    return templates.TemplateResponse(
        "login.html",
        {
            "request": request,
            "csrf_token": csrf_token,
            "messages": [{"type": "success", "text": "Account created! Check your email to verify."}]
        }
    )

@app.get("/verify-email")
async def verify_email(
    token: str,
    db: AsyncSession = Depends(get_session)
):
    if await AuthService.verify_email_token(db, token):
        return RedirectResponse(url="/login?verified=true", status_code=303)
    else:
        raise HTTPException(status_code=400, detail="Invalid or expired token")

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    user: User = Depends(require_auth),
    db: AsyncSession = Depends(get_session)
):
    uploads = await db.execute(
        select(Upload)
        .where(Upload.user_id == user.id)
        .order_by(desc(Upload.uploaded_at))
        .limit(5)
    )
    recent_uploads = uploads.scalars().all()
    
    reports = await db.execute(
        select(Report)
        .where(Report.user_id == user.id)
        .order_by(desc(Report.created_at))
        .limit(5)
    )
    recent_reports = reports.scalars().all()
    
    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "current_user": user,
            "recent_uploads": recent_uploads,
            "recent_reports": recent_reports
        }
    )

@app.get("/upload", response_class=HTMLResponse)
async def upload_page(
    request: Request,
    user: User = Depends(require_auth)
):
    csrf_token = csrf.generate_token()
    response = templates.TemplateResponse(
        "upload.html",
        {"request": request, "current_user": user, "csrf_token": csrf_token}
    )
    response.set_cookie("csrf_token", csrf_token, httponly=True, samesite="strict")
    return response

@app.post("/upload")
async def upload_files(
    request: Request,
    files: List[UploadFile] = File(...),
    csrf_token: str = Form(...),
    user: User = Depends(require_auth),
    db: AsyncSession = Depends(get_session)
):
    stored_csrf = request.cookies.get("csrf_token")
    if not csrf.verify_token(csrf_token, stored_csrf):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    
    total_size = 0
    for f in files:
        content = await f.read()
        total_size += len(content)
        await f.seek(0)
    
    if total_size > config.MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=413, detail=f"Total size exceeds {config.MAX_UPLOAD_SIZE_MB}MB")
    
    upload_ids = []
    file_paths = []
    
    for file in files:
        validate_file_upload(file.filename, file.size, config.MAX_FILE_SIZE, config.ALLOWED_EXTENSIONS)
        
        file_id = str(uuid.uuid4())
        file_path = config.UPLOAD_DIR / f"{user.id}_{file_id}.csv"
        
        content = await file.read()
        file_path.write_bytes(content)
        
        upload = Upload(
            user_id=user.id,
            filename=file.filename,
            file_path=str(file_path),
            file_size=len(content),
            processed=False
        )
        db.add(upload)
        await db.flush()
        
        upload_ids.append(upload.id)
        file_paths.append(str(file_path))
    
    await db.commit()
    
    parser = CSVParser()
    try:
        df = parser.parse_csv_files(file_paths)
        cases = parser.process_data(df)
        
        preview_df = df.head(20).fillna("")  # Replace NaN with empty strings
        preview_data = {
            "upload_ids": upload_ids,
            "file_count": len(files),
            "row_count": len(df),
            "case_count": len(cases),
            "hearing_count": sum(len(c['hearings']) for c in cases),
            "columns": list(preview_df.columns),
            "preview_rows": preview_df.to_dict('records')
        }
        
        for upload_id in upload_ids:
            await db.execute(
                select(Upload).where(Upload.id == upload_id).execution_options(synchronize_session="fetch")
            )
            upload = await db.get(Upload, upload_id)
            upload.processed = True
            upload.file_metadata = {"cases": len(cases)}
        
        await db.commit()
        
        # Convert the preview data to a JSON-safe format
        import json
        
        def safe_json_default(obj):
            if pd.isna(obj) or (isinstance(obj, float) and (np.isnan(obj) or np.isinf(obj))):
                return None
            if hasattr(obj, 'isoformat'):  # datetime objects
                return obj.isoformat()
            return str(obj)
        
        # Create a safe JSON representation
        json_str = json.dumps(preview_data, default=safe_json_default)
        safe_data = json.loads(json_str)
        
        return JSONResponse(safe_data)
    
    except Exception as e:
        logger.error(f"Error processing uploads: {e}")
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/generate-report", response_class=HTMLResponse)
async def generate_report_page(
    request: Request,
    uploads: str,
    user: User = Depends(require_auth),
    db: AsyncSession = Depends(get_session)
):
    upload_ids = [int(x) for x in uploads.split(',')]
    
    uploads_result = await db.execute(
        select(Upload).where(Upload.id.in_(upload_ids), Upload.user_id == user.id)
    )
    upload_records = uploads_result.scalars().all()
    
    file_paths = [u.file_path for u in upload_records]
    parser = CSVParser()
    df = parser.parse_csv_files(file_paths)
    cases = parser.process_data(df)
    
    csrf_token = csrf.generate_token()
    response = templates.TemplateResponse(
        "generate_report.html",
        {
            "request": request,
            "current_user": user,
            "csrf_token": csrf_token,
            "upload_ids": uploads,
            "case_count": len(cases),
            "hearing_count": sum(len(c['hearings']) for c in cases),
            "weasyprint_available": WEASYPRINT_AVAILABLE
        }
    )
    response.set_cookie("csrf_token", csrf_token, httponly=True, samesite="strict")
    return response

@app.post("/generate-report")
async def generate_report(
    request: Request,
    upload_ids: str = Form(...),
    format: str = Form(...),
    orientation: str = Form(...),
    csrf_token: str = Form(...),
    user: User = Depends(require_auth),
    db: AsyncSession = Depends(get_session)
):
    stored_csrf = request.cookies.get("csrf_token")
    if not csrf.verify_token(csrf_token, stored_csrf):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    
    upload_id_list = [int(x) for x in upload_ids.split(',')]
    
    uploads_result = await db.execute(
        select(Upload).where(Upload.id.in_(upload_id_list), Upload.user_id == user.id)
    )
    upload_records = uploads_result.scalars().all()
    
    if not upload_records:
        raise HTTPException(status_code=404, detail="No uploads found")
    
    file_paths = [u.file_path for u in upload_records]
    parser = CSVParser()
    df = parser.parse_csv_files(file_paths)
    cases = parser.process_data(df)
    
    generator = ReportGenerator(font_path=config.FONT_PATH_TTF)
    
    if format == "docx":
        report_bytes = generator.generate_docx(cases, orientation)
        filename = f"case_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.docx"
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        report_bytes = generator.generate_pdf(cases, orientation)
        filename = f"case_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        media_type = "application/pdf"
    
    report_path = config.UPLOAD_DIR / f"{user.id}_{filename}"
    report_path.write_bytes(report_bytes)
    
    report = Report(
        user_id=user.id,
        upload_ids=upload_id_list,
        format=format,
        orientation=orientation,
        file_path=str(report_path),
        file_metadata={"case_count": len(cases), "hearing_count": sum(len(c['hearings']) for c in cases)}
    )
    db.add(report)
    await db.commit()
    
    return FileResponse(
        path=report_path,
        media_type=media_type,
        filename=filename
    )

@app.get("/logout")
async def logout(request: Request):
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("session_token")
    return response

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)