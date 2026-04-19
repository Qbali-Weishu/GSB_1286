import csv
import re
import yaml
from io import TextIOWrapper
from typing import Generator, Dict, Any, Optional, Tuple
from dataclasses import dataclass


@dataclass
class ProcessingError:
    row_number: int
    error_type: str
    message: str
    raw_data: Optional[Dict] = None


class CSVCleaner:
    PHONE_PATTERNS = {
        "international": re.compile(r"^(\+?\d{1,3})[-\s]?(\d{3,4})[-\s]?(\d{4})[-\s]?(\d{0,4})$"),
        "mobile": re.compile(r"^1[3-9]\d{9}$"),
        "landline": re.compile(r"^(0\d{2,3})[-\s]?(\d{7,8})$"),
        "landline_with_paren": re.compile(r"^\((0\d{2,3})\)[-\s]?(\d{7,8})$"),
        "extension": re.compile(r"^(.*?)(?:ext|转|分机)[\s#-]*(\d+)$", re.IGNORECASE),
    }

    def __init__(self, config_path: str = "config.yaml"):
        self.config = self._load_config(config_path)
        self.rules = self.config.get("cleaning_rules", {})
        
    def _load_config(self, config_path: str) -> Dict:
        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    
    def _is_empty_row(self, row: Dict[str, str]) -> bool:
        if not row:
            return True
        return all(value is None or (isinstance(value, str) and value.strip() == "") for value in row.values())
    
    def _trim_whitespace(self, row: Dict[str, str]) -> Dict[str, str]:
        return {key: value.strip() if isinstance(value, str) else value for key, value in row.items()}
    
    def _lowercase_email(self, row: Dict[str, Any]) -> Dict[str, Any]:
        email_fields = ["email", "e-mail", "mail", "email_address", "contact_email"]
        for key in row:
            if isinstance(row[key], str) and (key.lower() in email_fields or "email" in key.lower()):
                row[key] = row[key].lower()
        return row
    
    def _convert_boolean(self, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        if not isinstance(value, str):
            return value
        
        value_lower = value.strip().lower()
        if value_lower == "":
            return None
        
        bool_config = self.rules.get("boolean_conversion", {})
        true_values = [v.lower() for v in bool_config.get("true_values", [])]
        false_values = [v.lower() for v in bool_config.get("false_values", [])]
        
        if value_lower in true_values:
            return True
        elif value_lower in false_values:
            return False
        else:
            return value
    
    def _parse_phone_number(self, phone: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        if not isinstance(phone, str):
            return None, None, None
        
        phone = phone.strip()
        if not phone:
            return None, None, None
        
        extension = None
        ext_match = self.PHONE_PATTERNS["extension"].search(phone)
        if ext_match:
            phone = ext_match.group(1).strip()
            extension = ext_match.group(2)
        
        digits_only = re.sub(r"[-\s().]", "", phone)
        
        if phone.startswith("+"):
            int_match = self.PHONE_PATTERNS["international"].match(phone.replace("-", "").replace(" ", ""))
            if int_match:
                country_code = int_match.group(1)
                if not country_code.startswith("+"):
                    country_code = "+" + country_code
                main_number = int_match.group(2) + int_match.group(3) + (int_match.group(4) or "")
                return f"{country_code}{main_number}", extension, "international"
        
        if self.PHONE_PATTERNS["mobile"].match(digits_only):
            return digits_only, extension, "mobile"
        
        landline_match = self.PHONE_PATTERNS["landline"].match(digits_only)
        if landline_match:
            area_code = landline_match.group(1)
            number = landline_match.group(2)
            return f"{area_code}{number}", extension, "landline"
        
        paren_match = self.PHONE_PATTERNS["landline_with_paren"].match(phone)
        if paren_match:
            area_code = paren_match.group(1)
            number = paren_match.group(2).replace("-", "").replace(" ", "")
            return f"{area_code}{number}", extension, "landline"
        
        return digits_only if digits_only else None, extension, "unknown"
    
    def _mask_phone_number(self, normalized_phone: str, phone_type: str) -> str:
        if not normalized_phone:
            return ""
        
        phone_config = self.rules.get("phone_masking", {})
        mask_char = phone_config.get("mask_character", "*")
        
        if phone_type == "mobile":
            if len(normalized_phone) == 11:
                return normalized_phone[:3] + mask_char * 4 + normalized_phone[7:]
            else:
                visible_start = phone_config.get("visible_start", 3)
                visible_end = phone_config.get("visible_end", 4)
                if len(normalized_phone) > visible_start + visible_end:
                    return normalized_phone[:visible_start] + mask_char * (len(normalized_phone) - visible_start - visible_end) + normalized_phone[-visible_end:]
                return normalized_phone
        
        elif phone_type == "international":
            plus_match = re.match(r"^(\+\d{1,3})(\d+)$", normalized_phone)
            if plus_match:
                country_code = plus_match.group(1)
                main_number = plus_match.group(2)
                if len(main_number) > 4:
                    masked_main = main_number[:3] + mask_char * (len(main_number) - 7) + main_number[-4:] if len(main_number) > 7 else main_number[:3] + mask_char * (len(main_number) - 3)
                    return f"{country_code}{masked_main}"
            return normalized_phone
        
        elif phone_type == "landline":
            if len(normalized_phone) >= 10:
                if normalized_phone.startswith("0"):
                    if normalized_phone[1] in "12":
                        area_code_len = 3
                    else:
                        area_code_len = 4
                else:
                    area_code_len = 3
                
                area_code = normalized_phone[:area_code_len]
                number = normalized_phone[area_code_len:]
                if len(number) > 6:
                    visible_start = 2
                    visible_end = 4
                    masked_number = number[:visible_start] + mask_char * (len(number) - visible_start - visible_end) + number[-visible_end:]
                    return f"{area_code}{masked_number}"
                elif len(number) > 4:
                    masked_number = number[:2] + mask_char * (len(number) - 4)
                    return f"{area_code}{masked_number}"
            return normalized_phone
        
        else:
            if len(normalized_phone) > 6:
                return normalized_phone[:2] + mask_char * (len(normalized_phone) - 4) + normalized_phone[-2:]
            return normalized_phone
    
    def _format_phone_result(self, masked_phone: str, extension: str, phone_type: str) -> Dict[str, Any]:
        result = {
            "value": masked_phone,
            "type": phone_type,
        }
        if extension:
            result["extension"] = extension
        return result
    
    def _mask_phone(self, phone: str) -> Any:
        if not isinstance(phone, str):
            return phone
        
        normalized, extension, phone_type = self._parse_phone_number(phone)
        
        if not normalized:
            return self._format_phone_result("", extension, "empty") if extension else ""
        
        masked = self._mask_phone_number(normalized, phone_type)
        
        return self._format_phone_result(masked, extension, phone_type)
    
    def process_row(self, row: Dict[str, str], row_number: int) -> Tuple[Optional[Dict[str, Any]], Optional[ProcessingError]]:
        if row is None:
            return None, None
        
        if self.rules.get("remove_empty_rows", {}).get("enabled", True):
            if self._is_empty_row(row):
                return None, None
        
        if self.rules.get("trim_whitespace", {}).get("enabled", True):
            row = self._trim_whitespace(row)
        
        row = self._lowercase_email(row)
        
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
        
        return row, None
    
    def clean_stream(self, file_stream, encoding: str = "utf-8") -> Generator[Tuple[Optional[Dict[str, Any]], Optional[ProcessingError]], None, None]:
        text_stream = TextIOWrapper(file_stream, encoding=encoding, newline="")
        reader = csv.DictReader(text_stream)
        
        row_number = 1
        for row in reader:
            row_number += 1
            try:
                processed_row, error = self.process_row(row, row_number)
                yield processed_row, error
            except Exception as e:
                error = ProcessingError(
                    row_number=row_number,
                    error_type="ROW_PROCESSING_ERROR",
                    message=str(e),
                    raw_data=row
                )
                yield None, error
    
    def clean_file(self, file_path: str, encoding: str = "utf-8") -> Generator[Tuple[Optional[Dict[str, Any]], Optional[ProcessingError]], None, None]:
        with open(file_path, "r", encoding=encoding, newline="") as f:
            yield from self.clean_stream(f, encoding)
