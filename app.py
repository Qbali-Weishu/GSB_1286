from flask import Flask, request, jsonify, Response, stream_with_context
import yaml
import json
import io
import csv
from cleaner import CSVCleaner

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


def detect_encoding(binary_stream) -> tuple:
    peek_size = 65536
    peeked_data = binary_stream.peek(peek_size)
    
    if not peeked_data:
        return None, "EMPTY_FILE"
    
    detected_encoding = None
    for encoding in ["utf-8", "gbk", "gb2312", "gb18030"]:
        try:
            peeked_data.decode(encoding)
            detected_encoding = encoding
            break
        except UnicodeDecodeError:
            continue
    
    if not detected_encoding:
        return None, "ENCODING_ERROR"
    
    return detected_encoding, None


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
        
        binary_stream = io.BufferedReader(file.stream)
        
        encoding, error_type = detect_encoding(binary_stream)
        
        if error_type == "EMPTY_FILE":
            yield json.dumps({
                "type": "error",
                "error_type": "EMPTY_FILE",
                "message": "The uploaded file is empty (0 bytes)",
                "row_number": 0
            }, ensure_ascii=False) + "\n"
            yield json.dumps({
                "type": "summary",
                "row_count": 0,
                "error_count": 1,
                "errors": [{"type": "EMPTY_FILE", "message": "The uploaded file is empty (0 bytes)", "row_number": 0}]
            }, ensure_ascii=False) + "\n"
            return
        
        if error_type == "ENCODING_ERROR":
            yield json.dumps({
                "type": "error",
                "error_type": "ENCODING_ERROR",
                "message": "File encoding error. Only UTF-8 and GBK/GB2312/GB18030 encodings are supported.",
                "row_number": 0
            }, ensure_ascii=False) + "\n"
            yield json.dumps({
                "type": "summary",
                "row_count": 0,
                "error_count": 1,
                "errors": [{"type": "ENCODING_ERROR", "message": "File encoding error. Only UTF-8 and GBK/GB2312/GB18030 encodings are supported.", "row_number": 0}]
            }, ensure_ascii=False) + "\n"
            return
        
        text_stream = io.TextIOWrapper(binary_stream, encoding=encoding, newline="")
        reader = csv.DictReader(text_stream)
        
        if reader.fieldnames is None or len(reader.fieldnames) == 0:
            yield json.dumps({
                "type": "error",
                "error_type": "INVALID_CSV_FORMAT",
                "message": "CSV file has no header row or invalid format",
                "row_number": 1
            }, ensure_ascii=False) + "\n"
            yield json.dumps({
                "type": "summary",
                "row_count": 0,
                "error_count": 1,
                "errors": [{"type": "INVALID_CSV_FORMAT", "message": "CSV file has no header row or invalid format", "row_number": 1}]
            }, ensure_ascii=False) + "\n"
            return
        
        row_number = 1
        errors_list = []
        
        for row in reader:
            row_number += 1
            
            if row is None:
                continue
            
            try:
                processed_row, error = cleaner.process_row(row, row_number)
                
                if error:
                    error_count += 1
                    error_info = {
                        "type": error.error_type,
                        "message": error.message,
                        "row_number": error.row_number
                    }
                    errors_list.append(error_info)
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
                error_info = {
                    "type": "ROW_PROCESSING_ERROR",
                    "message": str(e),
                    "row_number": row_number
                }
                errors_list.append(error_info)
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
            "errors": errors_list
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
