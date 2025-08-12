# Case Management System

A secure, single-user web application for managing court case data and generating formatted reports from CSV exports.

## Features

- **Secure Authentication**: Email-verified signup/login with Argon2id password hashing
- **CSV Processing**: Upload and parse multiple ShowCase-style CSV files
- **Smart Data Normalization**: Automatic charge normalization and speedy trial calculations
- **Professional Reports**: Generate DOCX or PDF reports with Times New Roman 10pt formatting
- **No AI Required**: Deterministic report generation without token costs
- **Security First**: CSRF protection, rate limiting, secure sessions, and comprehensive input validation

## Requirements

- Python 3.11+
- Windows/Linux/macOS
- SMTP server for email verification

## Installation

1. Clone the repository:
```bash
cd case_manager
```

2. Create a virtual environment:
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. Install dependencies:
```bash
pip install -r requirements.txt
```

4. Configure environment:
```bash
cp .env.example .env
# Edit .env with your settings:
# - Set a secure SECRET_KEY
# - Configure SMTP settings for email verification
# - Optionally set FONT_PATH_TTF for custom Times New Roman font
```

## Running the Application

### Development Mode
```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

### Production Mode
```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4
```

Access the application at `http://localhost:8000`

## Usage

1. **Sign Up**: Create an account with your email
2. **Verify Email**: Click the verification link sent to your email
3. **Login**: Access the application with your credentials
4. **Upload CSVs**: Upload one or more ShowCase export CSV files
5. **Review Data**: Preview parsed data and column mappings
6. **Generate Report**: Choose format (DOCX/PDF) and orientation
7. **Download**: Get your formatted report with all requirements met

## Report Features

Each report includes:
- Table of Contents with bookmarks
- Case-by-case organization
- Hearing tiles that never split across pages
- All required fields in specified order
- Sentence-cased charge descriptions
- Calculated speedy trial dates
- Notes area for handwriting

## Testing

Run the test suite:
```bash
pytest test_case_manager.py -v
```

## Configuration

### Column Mapping
Edit `column_mapping.json` to customize CSV column recognition:
```json
{
  "case_number": ["Case Number", "Case #"],
  "defendant_name": ["Name", "Defendant Name"],
  ...
}
```

### Security Settings
Configure in `config.py`:
- `MAX_LOGIN_ATTEMPTS`: Failed login threshold (default: 5)
- `LOCKOUT_DURATION_MINUTES`: Account lockout time (default: 15)
- `TOKEN_EXPIRY_MINUTES`: Email verification expiry (default: 30)
- `MAX_UPLOAD_SIZE_MB`: Total upload limit (default: 100MB)
- `MAX_FILE_SIZE_MB`: Per-file limit (default: 25MB)

## Sample Data

The `sample_data/` directory contains three sample CSV files demonstrating:
- Multiple cases with various charges
- Different hearing types and dates
- Speedy trial waiver scenarios
- Various offense levels (felony/misdemeanor)

## Security Features

- **Password Security**: Argon2id hashing with per-user salts
- **Session Management**: Signed HTTPOnly cookies with SameSite=Strict
- **CSRF Protection**: Token validation on all state-changing operations
- **Rate Limiting**: Prevents brute force attacks
- **Input Validation**: File type/size restrictions, path traversal prevention
- **Security Headers**: CSP, X-Frame-Options, X-Content-Type-Options
- **No Client Storage**: No localStorage usage for sensitive data

## Font Configuration

For PDF generation with Times New Roman:
1. Locate your Times New Roman TTF file
2. Set `FONT_PATH_TTF` in `.env` to the full path
3. Falls back to Liberation Serif if unavailable

## Production Deployment

1. Use a reverse proxy (nginx/Apache) with HTTPS
2. Set secure environment variables
3. Configure proper SMTP credentials
4. Set `SECRET_KEY` to a cryptographically secure value
5. Enable database backups
6. Monitor logs for security events

## Troubleshooting

### Email Verification Issues
- Check SMTP credentials in `.env`
- Ensure firewall allows SMTP port (587/465)
- For Gmail, use app-specific passwords

### PDF Generation Issues
- Install system dependencies for WeasyPrint:
  - Windows: GTK+ runtime
  - Linux: `libpango-1.0-0 libpangocairo-1.0-0`
  - macOS: `brew install pango`

### Upload Errors
- Verify CSV encoding (UTF-8 with/without BOM)
- Check file size limits in config
- Ensure proper CSV structure

## License

Proprietary - All rights reserved

## Support

For issues or questions, please contact the development team.