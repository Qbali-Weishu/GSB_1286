import csv
import re
import yaml
from io import TextIOWrapper
from typing import Generator, Dict, Any, List, Optional


class CSVCleaner:
    def __init__(self, config_path: str = "config.yaml"):
        self.config = self._load_config(config_path)
        self.rules = self.config.get("cleaning_rules", {})
        
    def _load_config(self, config_path: str) -> Dict:
        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    
    def _is_empty_row(self, row: Dict[str, str]) -> bool:
        if not row:
            return True
        return all(value.strip() == "" for value in row.values())
    
    def _trim_whitespace(self, row: Dict[str, str]) -> Dict[str, str]:
        return {key: value.strip() if isinstance(value, str) else value for key, value in row.items()}
    
    def _convert_boolean(self, value: str) -> Optional[bool]:
        if not isinstance(value, str):
            return value
        
        value_lower = value.strip().lower()
        
        bool_config = self.rules.get("boolean_conversion", {})
        true_values = [v.lower() for v in bool_config.get("true_values", [])]
        false_values = [v.lower() for v in bool_config.get("false_values", [])]
        
        if value_lower in true_values:
            return True
        elif value_lower in false_values:
            return False
        else:
            return value
    
    def _mask_phone(self, phone: str) -> str:
        if not isinstance(phone, str):
            return phone
        
        phone_config = self.rules.get("phone_masking", {})
        mask_char = phone_config.get("mask_character", "*")
        visible_start = phone_config.get("visible_start", 3)
        visible_end = phone_config.get("visible_end", 4)
        
        digits = re.sub(r"\D", "", phone)
        
        if len(digits) <= visible_start + visible_end:
            return phone
        
        start_part = digits[:visible_start]
        end_part = digits[-visible_end:]
        middle_length = len(digits) - visible_start - visible_end
        middle_mask = mask_char * middle_length
        
        return start_part + middle_mask + end_part
    
    def _process_row(self, row: Dict[str, str]) -> Optional[Dict[str, Any]]:
        if self.rules.get("remove_empty_rows", {}).get("enabled", True):
            if self._is_empty_row(row):
                return None
        
        if self.rules.get("trim_whitespace", {}).get("enabled", True):
            row = self._trim_whitespace(row)
        
        if self.rules.get("boolean_conversion", {}).get("enabled", True):
            target_fields = self.rules["boolean_conversion"].get("target_fields", [])
            for field in target_fields:
                if field in row:
                    row[field] = self._convert_boolean(row[field])
        
        if self.rules.get("phone_masking", {}).get("enabled", True):
            target_fields = self.rules["phone_masking"].get("target_fields", [])
            for field in target_fields:
                if field in row:
                    row[field] = self._mask_phone(row[field])
        
        return row
    
    def clean_stream(self, file_stream, encoding: str = "utf-8") -> Generator[Dict[str, Any], None, None]:
        text_stream = TextIOWrapper(file_stream, encoding=encoding, newline="")
        reader = csv.DictReader(text_stream)
        
        for row in reader:
            processed_row = self._process_row(row)
            if processed_row is not None:
                yield processed_row
    
    def clean_file(self, file_path: str, encoding: str = "utf-8") -> Generator[Dict[str, Any], None, None]:
        with open(file_path, "r", encoding=encoding, newline="") as f:
            yield from self.clean_stream(f, encoding)
