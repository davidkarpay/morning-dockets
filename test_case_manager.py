import pytest
import asyncio
from datetime import datetime, timedelta
import pandas as pd
import tempfile
from pathlib import Path
import json

from csv_parser import CSVParser
from report_generator import ReportGenerator
from auth import AuthService

class TestCSVParser:
    def setup_method(self):
        self.parser = CSVParser()
    
    def test_normalize_header(self):
        assert self.parser.normalize_header('ï»¿"Proc\'d"') == "Proc'd"
        assert self.parser.normalize_header('  Case Number  ') == "Case Number"
        assert self.parser.normalize_header('"Name"') == "Name"
    
    def test_sentence_case(self):
        assert self.parser.sentence_case("POSSESSION OF COCAINE") == "Possession of cocaine"
        assert self.parser.sentence_case("DUI WITH PROPERTY DAMAGE") == "DUI with property damage"
        assert self.parser.sentence_case("DRIVING WITH SUSPENDED DL") == "Driving with suspended DL"
        assert self.parser.sentence_case("FTA ON WRITTEN PROMISE") == "FTA on written promise"
    
    def test_parse_charges(self):
        row = pd.Series({
            'statute_description': 'POSSESSION OF COCAINE,POSSESSION OF PARAPHERNALIA',
            'statute_number': '893.13(6A),893.147(1)'
        })
        charges = self.parser.parse_charges(row)
        
        assert len(charges) == 2
        assert charges[0]['count'] == 1
        assert charges[0]['statute_number'] == '893.13(6A)'
        assert charges[0]['description'] == 'Possession of cocaine'
        assert charges[1]['count'] == 2
        assert charges[1]['statute_number'] == '893.147(1)'
        assert charges[1]['description'] == 'Possession of paraphernalia'
    
    def test_calculate_speedy_trial(self):
        offense_date = pd.to_datetime('2025-01-01')
        
        speedy_date, days = self.parser.calculate_speedy_trial(offense_date, 'felony')
        assert days == 175
        assert speedy_date == offense_date + pd.Timedelta(days=175)
        
        speedy_date, days = self.parser.calculate_speedy_trial(offense_date, 'misdemeanor')
        assert days == 90
        assert speedy_date == offense_date + pd.Timedelta(days=90)
    
    def test_detect_speedy_waiver(self):
        data = {
            'case_number': ['CASE-001', 'CASE-001', 'CASE-001'],
            'court_date': ['2025-01-01', '2025-02-01', '2025-03-01'],
            'court_event_type': ['ARRAIGNMENT', 'DEFENSE CONTINUANCE WITH SPEEDY WAIVED', 'TRIAL'],
            'speedy': ['', 'waived', '']
        }
        df = pd.DataFrame(data)
        
        waived, waiver_date = self.parser.detect_speedy_waiver(df, 'CASE-001')
        assert waived == True
        assert waiver_date == pd.to_datetime('2025-02-01')

class TestReportGenerator:
    def setup_method(self):
        self.generator = ReportGenerator()
    
    def test_format_date(self):
        assert self.generator.format_date('2025-08-12') == '08/12/2025'
        assert self.generator.format_date(pd.to_datetime('2025-08-12')) == '08/12/2025'
        assert self.generator.format_date(None) == 'N/A'
        assert self.generator.format_date(pd.NaT) == 'N/A'
    
    def test_format_charges(self):
        charges = [
            {'count': 1, 'statute_number': '893.13', 'description': 'Possession of cocaine'},
            {'count': 2, 'statute_number': '893.147', 'description': 'Possession of paraphernalia'}
        ]
        formatted = self.generator.format_charges(charges)
        
        assert len(formatted) == 2
        assert formatted[0] == 'Count 1 — 893.13: Possession of cocaine'
        assert formatted[1] == 'Count 2 — 893.147: Possession of paraphernalia'

class TestAuth:
    def test_password_hashing(self):
        password = "SecurePassword123!"
        hash = AuthService.hash_password(password)
        
        assert hash != password
        assert AuthService.verify_password(password, hash)[0] == True
        assert AuthService.verify_password("WrongPassword", hash)[0] == False
    
    def test_email_token_generation(self):
        token1 = AuthService.create_email_token()
        token2 = AuthService.create_email_token()
        
        assert token1 != token2
        assert len(token1) > 20
    
    def test_session_token(self):
        user_id = 123
        token = AuthService.create_session_token(user_id)
        
        verified_id = AuthService.verify_session_token(token)
        assert verified_id == user_id
        
        invalid_token = "invalid.token.here"
        assert AuthService.verify_session_token(invalid_token) is None

class TestEndToEnd:
    @pytest.fixture
    def sample_csv_data(self):
        return """Case Number,Name,State Attorney,Public Defender,Defense Attorney,Court Date,Court Event Type,Statute Description,Statute #,Offense Date,Speedy,Jail Cell,Jail/Ofen #,Division,Judge,Courtroom
50-2025-CF-001234,DOE JOHN,SMITH JANE,JONES BOB,,2025-08-12,ARRAIGNMENT,POSSESSION OF COCAINE,893.13(6A),2025-04-01,,M-E-06-B-37-F,20250401001,W: Felony,NUTT JAMES,11F
50-2025-CF-001234,DOE JOHN,SMITH JANE,JONES BOB,,2025-09-15,PC - PLEA CONFERENCE,POSSESSION OF COCAINE,893.13(6A),2025-04-01,waived,M-E-06-B-37-F,20250401001,W: Felony,NUTT JAMES,11F
50-2025-MM-002345,SMITH ALICE,DAVIS MIKE,,WILLIAMS SARAH,2025-08-13,TRIAL,DUI,316.193(1),2025-05-15,,,20250515002,M: Misdemeanor,BROWN LISA,5A"""
    
    def test_full_pipeline(self, sample_csv_data, tmp_path):
        csv_file = tmp_path / "test_cases.csv"
        csv_file.write_text(sample_csv_data)
        
        parser = CSVParser()
        df = parser.parse_csv_files([str(csv_file)])
        cases = parser.process_data(df)
        
        assert len(cases) == 2
        assert cases[0]['case_number'] == '50-2025-CF-001234'
        assert len(cases[0]['hearings']) == 2
        assert cases[0]['speedy_waived'] == True
        
        generator = ReportGenerator()
        
        docx_bytes = generator.generate_docx(cases)
        assert len(docx_bytes) > 0
        
        pdf_bytes = generator.generate_pdf(cases)
        assert len(pdf_bytes) > 0

if __name__ == "__main__":
    pytest.main([__file__, "-v"])