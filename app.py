from flask import Flask, request, jsonify
from werkzeug.utils import secure_filename
import yaml
import os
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


@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({"status": "healthy", "message": "Service is running"}), 200


@app.route("/upload", methods=["POST"])
def upload_file():
    if "file" not in request.files:
        return jsonify({"error": "No file part", "code": "MISSING_FILE"}), 400
    
    file = request.files["file"]
    
    if file.filename == "":
        return jsonify({"error": "No selected file", "code": "EMPTY_FILENAME"}), 400
    
    if not allowed_file(file.filename):
        return jsonify({"error": "File type not allowed. Only CSV files are permitted.", "code": "INVALID_TYPE"}), 400
    
    try:
        cleaned_data = []
        for row in cleaner.clean_stream(file.stream):
            cleaned_data.append(row)
        
        return jsonify({
            "success": True,
            "count": len(cleaned_data),
            "data": cleaned_data
        }), 200
    
    except UnicodeDecodeError:
        return jsonify({
            "error": "File encoding error. Please ensure the file is UTF-8 encoded.",
            "code": "ENCODING_ERROR"
        }), 400
    except Exception as e:
        return jsonify({
            "error": f"An error occurred while processing the file: {str(e)}",
            "code": "PROCESSING_ERROR"
        }), 500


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
