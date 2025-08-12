import pandas as pd
import json
import re
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

class CSVParser:
    def __init__(self, column_mapping_path: str = "column_mapping.json"):
        with open(column_mapping_path, "r") as f:
            self.column_mappings = json.load(f)
        self.florida_abbreviations = {
            "DUI", "DL", "PBSO", "FHP", "K-9", "VOP", "TCATS", "FTA",
            "DWLS", "DWLSR", "BUI", "NVDL", "BMV", "FSS", "PC", "AC",
            "CF", "MM", "CT", "TR", "JP", "CJ", "CV"
        }
    
    def normalize_header(self, header: str) -> str:
        header = header.strip()
        header = re.sub(r'^[^\w]+', '', header)
        header = header.strip('"\'')
        header = header.replace('\ufeff', '')
        return header
    
    def map_columns(self, df: pd.DataFrame) -> pd.DataFrame:
        normalized_cols = {col: self.normalize_header(col) for col in df.columns}
        df = df.rename(columns=normalized_cols)
        
        mapped = {}
        for target, sources in self.column_mappings.items():
            for source in sources:
                if source in df.columns:
                    mapped[source] = target
                    break
        
        df = df.rename(columns=mapped)
        
        if "Proc'd" in df.columns or any("proc" in col.lower() for col in df.columns):
            df = df.drop(columns=[col for col in df.columns if "proc" in col.lower()], errors='ignore')
        
        return df
    
    def parse_csv_files(self, file_paths: List[str]) -> pd.DataFrame:
        dataframes = []
        
        for file_path in file_paths:
            try:
                df = pd.read_csv(file_path, encoding='utf-8-sig', sep=None, engine='python')
                
                if df.empty:
                    df = pd.read_csv(file_path, encoding='utf-8-sig', delimiter='\t')
                
                df = self.map_columns(df)
                dataframes.append(df)
                logger.info(f"Successfully parsed {file_path} with {len(df)} rows")
            except Exception as e:
                logger.error(f"Error parsing {file_path}: {e}")
                raise
        
        if not dataframes:
            raise ValueError("No valid CSV files could be parsed")
        
        combined_df = pd.concat(dataframes, ignore_index=True)
        
        if 'case_number' in combined_df.columns and 'court_date' in combined_df.columns:
            combined_df = combined_df.drop_duplicates(
                subset=['case_number', 'court_date', 'court_event_type'],
                keep='first'
            )
        
        return combined_df
    
    def sentence_case(self, text: str) -> str:
        if not text or pd.isna(text):
            return ""
        
        text = str(text).strip()
        
        words = text.split()
        if not words:
            return ""
        
        result = []
        for i, word in enumerate(words):
            upper_word = word.upper()
            if upper_word in self.florida_abbreviations:
                result.append(upper_word)
            elif i == 0:
                result.append(word[0].upper() + word[1:].lower() if len(word) > 1 else word.upper())
            else:
                result.append(word.lower())
        
        return " ".join(result)
    
    def parse_charges(self, row: pd.Series) -> List[Dict[str, str]]:
        charges = []
        
        statute_desc = row.get('statute_description', '')
        statute_num = row.get('statute_number', '')
        
        if pd.isna(statute_desc) and pd.isna(statute_num):
            return charges
        
        statute_desc = str(statute_desc) if not pd.isna(statute_desc) else ""
        statute_num = str(statute_num) if not pd.isna(statute_num) else ""
        
        desc_parts = re.split(r'[,;]|\bAND\b|\band\b', statute_desc) if statute_desc else []
        num_parts = re.split(r'[,;]', statute_num) if statute_num else []
        
        max_parts = max(len(desc_parts), len(num_parts))
        
        for i in range(max_parts):
            desc = desc_parts[i].strip() if i < len(desc_parts) else ""
            num = num_parts[i].strip() if i < len(num_parts) else ""
            
            if desc or num:
                charges.append({
                    'count': i + 1,
                    'statute_number': num,
                    'description': self.sentence_case(desc)
                })
        
        return charges if charges else [{'count': 1, 'statute_number': statute_num, 'description': self.sentence_case(statute_desc)}]
    
    def calculate_speedy_trial(self, offense_date: Any, offense_level: str = "felony") -> Tuple[Optional[datetime], int]:
        if pd.isna(offense_date):
            return None, 175
        
        try:
            if isinstance(offense_date, str):
                offense_dt = pd.to_datetime(offense_date)
            else:
                offense_dt = offense_date
            
            days = 175 if offense_level.lower() == "felony" else 90
            speedy_date = offense_dt + pd.Timedelta(days=days)
            
            return speedy_date, days
        except:
            return None, 175
    
    def detect_speedy_waiver(self, df: pd.DataFrame, case_number: str) -> Tuple[bool, Optional[datetime]]:
        case_rows = df[df['case_number'] == case_number].copy()
        
        if case_rows.empty:
            return False, None
        
        case_rows = case_rows.sort_values('court_date', na_position='last')
        
        waiver_patterns = [
            r'waive', r'waived', r'waiver', r'speedy\s+waived',
            r'defense\s+continuance.*waived'
        ]
        
        for _, row in case_rows.iterrows():
            event_type = str(row.get('court_event_type', '')).lower() if not pd.isna(row.get('court_event_type')) else ""
            speedy_field = str(row.get('speedy', '')).lower() if not pd.isna(row.get('speedy')) else ""
            
            for pattern in waiver_patterns:
                if re.search(pattern, event_type, re.IGNORECASE) or re.search(pattern, speedy_field, re.IGNORECASE):
                    try:
                        waiver_date = pd.to_datetime(row['court_date'])
                        return True, waiver_date
                    except:
                        return True, None
        
        return False, None
    
    def process_data(self, df: pd.DataFrame) -> List[Dict[str, Any]]:
        cases = {}
        
        for _, row in df.iterrows():
            case_number = row.get('case_number', 'Unknown')
            if pd.isna(case_number):
                continue
            
            if case_number not in cases:
                waived, waiver_date = self.detect_speedy_waiver(df, case_number)
                speedy_date, speedy_days = self.calculate_speedy_trial(row.get('offense_date'))
                
                cases[case_number] = {
                    'case_number': case_number,
                    'defendant_name': row.get('defendant_name', ''),
                    'speedy_waived': waived,
                    'speedy_waiver_date': waiver_date,
                    'speedy_trial_date': speedy_date,
                    'speedy_trial_days': speedy_days,
                    'hearings': []
                }
            
            hearing = {
                'court_date': row.get('court_date'),
                'court_event_type': row.get('court_event_type', ''),
                'state_attorney': row.get('state_attorney', ''),
                'public_defender': row.get('public_defender', ''),
                'defense_attorney': row.get('defense_attorney', ''),
                'charges': self.parse_charges(row),
                'offense_date': row.get('offense_date'),
                'jail_cell': row.get('jail_cell', ''),
                'offender_number': row.get('offender_number', ''),
                'division': row.get('division', ''),
                'judge': row.get('judge', ''),
                'courtroom': row.get('courtroom', ''),
                'status': row.get('status', ''),
                'notes': ''
            }
            
            cases[case_number]['hearings'].append(hearing)
        
        for case in cases.values():
            case['hearings'].sort(key=lambda x: pd.to_datetime(x['court_date']) if x['court_date'] else pd.Timestamp.min)
        
        return list(cases.values())