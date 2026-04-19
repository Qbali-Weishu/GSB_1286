from flask import Flask, request, jsonify, Response, stream_with_context
import yaml
import json
import csv
import io
from cleaner import CSVCleaner, ProcessingError

app = Flask(__name__)

with open("config.yaml", "r", encoding="utf-8") as f:
    config = yaml.safe_load(f)

server_config = config.get("server", {})
app.config["MAX_CONTENT_LENGTH"] = server_config.get("max_content_length", 104857600)

ALLOWED_EXTENSIONS = {"csv"}
cleaner = CSVCleaner()


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def build_error_response(error_type: str, message: str, details: dict = None, status_code: int = 400):
    error = {
        "error": {
            "type": error_type,
            "message": message,
        }
    }
    if details:
        error["error"]["details"] = details
    return jsonify(error), status_code


@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({"status": "healthy", "message": "Service is running"}), 200


class ChunkedTextStream:
    """
    支持分块读取的文本流，用于编码检测后继续流式读取
    """
    def __init__(self, binary_stream, initial_chunk: bytes, encoding: str):
        self.binary_stream = binary_stream
        self.initial_chunk = initial_chunk
        self.encoding = encoding
        self._buffer = io.StringIO()
        self._initial_consumed = False
        self._lines = []
        self._line_index = 0
    
    def _fill_buffer(self):
        if not self._initial_consumed:
            text = self.initial_chunk.decode(self.encoding)
            self._buffer.write(text)
            self._initial_consumed = True
        
        chunk = self.binary_stream.read(8192)
        if chunk:
            text = chunk.decode(self.encoding)
            self._buffer.write(text)
        
        self._buffer.seek(0)
        content = self._buffer.read()
        self._buffer = io.StringIO()
        
        if "\n" in content or "\r" in content:
            lines = content.splitlines(keepends=True)
            if lines and not lines[-1].endswith(("\n", "\r")):
                self._buffer.write(lines[-1])
                lines = lines[:-1]
            self._lines.extend(lines)
        
        return bool(chunk) or bool(self._lines)
    
    def readline(self):
        if self._line_index < len(self._lines):
            line = self._lines[self._line_index]
            self._line_index += 1
            return line
        
        if self._fill_buffer() and self._line_index < len(self._lines):
            line = self._lines[self._line_index]
            self._line_index += 1
            return line
        
        return ""
    
    def __iter__(self):
        return self
    
    def __next__(self):
        line = self.readline()
        if not line:
            raise StopIteration
        return line


def detect_encoding_and_prepare_stream(file_stream) -> tuple:
    """
    检测文件编码，返回 (encoding, initial_chunk, error_type)
    """
    peek_size = 65536
    peeked_data = file_stream.read(peek_size)
    
    if not peeked_data:
        return None, b"", "EMPTY_FILE"
    
    detected_encoding = None
    for encoding in ["utf-8", "gbk", "gb2312", "gb18030"]:
        try:
            peeked_data.decode(encoding)
            detected_encoding = encoding
            break
        except UnicodeDecodeError:
            continue
    
    if not detected_encoding:
        return None, peeked_data, "ENCODING_ERROR"
    
    return detected_encoding, peeked_data, None


@app.route("/upload", methods=["POST"])
def upload_file():
    if "file" not in request.files:
        return build_error_response(
            error_type="MISSING_FILE",
            message="No file part in the request",
            status_code=400
        )
    
    file = request.files["file"]
    
    if file.filename == "":
        return build_error_response(
            error_type="EMPTY_FILENAME",
            message="No selected file",
            status_code=400
        )
    
    if not allowed_file(file.filename):
        return build_error_response(
            error_type="INVALID_TYPE",
            message="File type not allowed. Only CSV files are permitted.",
            details={"allowed_extensions": list(ALLOWED_EXTENSIONS)},
            status_code=400
        )
    
    def generate_ndjson_stream():
        row_count = 0
        error_count = 0
        errors = []
        row_number = 0
        
        try:
            encoding, initial_chunk, error_type = detect_encoding_and_prepare_stream(file.stream)
            
            if error_type == "EMPTY_FILE":
                error_detail = {
                    "type": "EMPTY_FILE",
                    "message": "The uploaded file is empty (0 bytes)",
                    "row_number": 0
                }
                yield json.dumps({
                    "type": "error",
                    "error_type": "EMPTY_FILE",
                    "message": error_detail["message"],
                    "row_number": 0
                }, ensure_ascii=False) + "\n"
                yield json.dumps({
                    "type": "summary",
                    "row_count": 0,
                    "error_count": 1,
                    "errors": [error_detail]
                }, ensure_ascii=False) + "\n"
                return
            
            if error_type == "ENCODING_ERROR":
                error_detail = {
                    "type": "ENCODING_ERROR",
                    "message": "File encoding error. Only UTF-8 and GBK/GB2312/GB18030 encodings are supported.",
                    "row_number": 0
                }
                yield json.dumps({
                    "type": "error",
                    "error_type": "ENCODING_ERROR",
                    "message": error_detail["message"],
                    "row_number": 0
                }, ensure_ascii=False) + "\n"
                yield json.dumps({
                    "type": "summary",
                    "row_count": 0,
                    "error_count": 1,
                    "errors": [error_detail]
                }, ensure_ascii=False) + "\n"
                return
            
            text_stream = ChunkedTextStream(file.stream, initial_chunk, encoding)
            
            try:
                reader = csv.DictReader(text_stream)
                
                if reader.fieldnames is None or len(reader.fieldnames) == 0:
                    error_detail = {
                        "type": "INVALID_CSV_FORMAT",
                        "message": "CSV file has no header row or invalid format",
                        "row_number": 1
                    }
                    yield json.dumps({
                        "type": "error",
                        "error_type": "INVALID_CSV_FORMAT",
                        "message": error_detail["message"],
                        "row_number": 1
                    }, ensure_ascii=False) + "\n"
                    yield json.dumps({
                        "type": "summary",
                        "row_count": 0,
                        "error_count": 1,
                        "errors": [error_detail]
                    }, ensure_ascii=False) + "\n"
                    return
                
                row_number = 1
                
                for row in reader:
                    row_number += 1
                    
                    if row is None:
                        continue
                    
                    if all(v is None or (isinstance(v, str) and v.strip() == "") for v in row.values()):
                        continue
                    
                    try:
                        processed_row, error = cleaner._process_row(row, row_number)
                        
                        if error:
                            error_count += 1
                            error_detail = {
                                "type": error.error_type,
                                "message": error.message,
                                "row_number": error.row_number
                            }
                            errors.append(error_detail)
                            yield json.dumps({
                                "type": "error",
                                "error_type": error.error_type,
                                "message": error.message,
                                "row_number": error.row_number
                            }, ensure_ascii=False) + "\n"
                        
                        if processed_row:
                            row_count += 1
                            yield json.dumps({
                                "type": "data",
                                "row_number": row_number,
                                "data": processed_row
                            }, ensure_ascii=False) + "\n"
                            
                    except Exception as e:
                        error_count += 1
                        error_detail = {
                            "type": "ROW_PROCESSING_ERROR",
                            "message": str(e),
                            "row_number": row_number
                        }
                        errors.append(error_detail)
                        yield json.dumps({
                            "type": "error",
                            "error_type": "ROW_PROCESSING_ERROR",
                            "message": str(e),
                            "row_number": row_number
                        }, ensure_ascii=False) + "\n"
                
                yield json.dumps({
                    "type": "summary",
                    "row_count": row_count,
                    "error_count": error_count,
                    "errors": errors
                }, ensure_ascii=False) + "\n"
                
            except csv.Error as e:
                error_detail = {
                    "type": "CSV_PARSE_ERROR",
                    "message": f"CSV parsing error: {str(e)}",
                    "row_number": row_number
                }
                yield json.dumps({
                    "type": "error",
                    "error_type": "CSV_PARSE_ERROR",
                    "message": str(e),
                    "row_number": row_number
                }, ensure_ascii=False) + "\n"
                yield json.dumps({
                    "type": "summary",
                    "row_count": row_count,
                    "error_count": error_count + 1,
                    "errors": errors + [error_detail]
                }, ensure_ascii=False) + "\n"
            
        except Exception as e:
            error_detail = {
                "type": "PROCESSING_ERROR",
                "message": str(e),
                "row_number": row_number
            }
            yield json.dumps({
                "type": "error",
                "error_type": "PROCESSING_ERROR",
                "message": str(e),
                "row_number": row_number
            }, ensure_ascii=False) + "\n"
            yield json.dumps({
                "type": "summary",
                "row_count": row_count,
                "error_count": error_count + 1,
                "errors": errors + [error_detail]
            }, ensure_ascii=False) + "\n"
    
    return Response(
        stream_with_context(generate_ndjson_stream()),
        mimetype="application/x-ndjson; charset=utf-8",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Transfer-Encoding": "chunked"
        }
    )


@app.route("/rules", methods=["GET"])
def get_rules():
    return jsonify({
        "success": True,
        "rules": cleaner.rules
    }), 200


if __name__ == "__main__":
    host = server_config.get("host", "0.0.0.0")
    port = server_config.get("port", 5000)
    app.run(host=host, port=port, debug=True)
