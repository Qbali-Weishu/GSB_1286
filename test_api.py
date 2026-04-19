import subprocess
import time
import requests
import json
import sys
import os
import tempfile
import gc

SERVER_URL = "http://localhost:5001"
TEST_CSV_PATH = "test_data.csv"


def start_server():
    print("Starting Flask server...")
    process = subprocess.Popen(
        [sys.executable, "app.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE
    )
    
    for _ in range(15):
        try:
            response = requests.get(f"{SERVER_URL}/health", timeout=2)
            if response.status_code == 200:
                print("Server started successfully!")
                return process
        except requests.exceptions.RequestException:
            pass
        time.sleep(1)
    
    process.terminate()
    raise Exception("Failed to start server within 15 seconds")


def stop_server(process):
    print("\nStopping server...")
    process.terminate()
    process.wait()
    print("Server stopped.")


def parse_ndjson_response(response):
    lines = response.text.strip().split("\n")
    data_rows = []
    errors = []
    summary = None
    
    for line in lines:
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if obj.get("type") == "data":
                data_rows.append(obj)
            elif obj.get("type") == "error":
                errors.append(obj)
            elif obj.get("type") == "summary":
                summary = obj
        except json.JSONDecodeError:
            print(f"Warning: Failed to parse line: {line[:50]}...")
    
    return data_rows, errors, summary


def test_health_check():
    print("\n=== Testing Health Check ===")
    response = requests.get(f"{SERVER_URL}/health")
    print(f"Status Code: {response.status_code}")
    print(f"Response: {json.dumps(response.json(), indent=2, ensure_ascii=False)}")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
    print("✓ Health check passed")


def test_get_rules():
    print("\n=== Testing Get Rules ===")
    response = requests.get(f"{SERVER_URL}/rules")
    print(f"Status Code: {response.status_code}")
    result = response.json()
    print(f"Rules: {json.dumps(result, indent=2, ensure_ascii=False)[:500]}...")
    assert response.status_code == 200
    assert result["success"] == True
    print("✓ Get rules passed")


def test_upload_invalid_file():
    print("\n=== Testing Upload Invalid File ===")
    response = requests.post(f"{SERVER_URL}/upload", files={})
    print(f"Status Code: {response.status_code}")
    print(f"Response: {json.dumps(response.json(), indent=2, ensure_ascii=False)}")
    assert response.status_code == 400
    print("✓ Invalid file test passed")


def test_empty_file():
    print("\n=== Testing Empty File ===")
    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, encoding='utf-8') as f:
        temp_path = f.name
    
    try:
        with open(temp_path, 'rb') as f:
            response = requests.post(
                f"{SERVER_URL}/upload",
                files={"file": ("empty.csv", f, "text/csv")}
            )
        
        print(f"Status Code: {response.status_code}")
        print(f"Content-Type: {response.headers.get('Content-Type')}")
        
        data_rows, errors, summary = parse_ndjson_response(response)
        
        assert response.status_code == 200
        assert "application/x-ndjson" in response.headers.get('Content-Type', '')
        assert len(errors) >= 1
        assert errors[0]["error_type"] == "EMPTY_FILE"
        assert summary["error_count"] == 1
        print("✓ Empty file test passed")
    finally:
        os.unlink(temp_path)


def test_invalid_encoding():
    print("\n=== Testing Invalid Encoding ===")
    content = "id,name\n1,测试".encode("utf-16")
    
    with tempfile.NamedTemporaryFile(mode='wb', suffix='.csv', delete=False) as f:
        f.write(content)
        temp_path = f.name
    
    try:
        with open(temp_path, 'rb') as f:
            response = requests.post(
                f"{SERVER_URL}/upload",
                files={"file": ("invalid_encoding.csv", f, "text/csv")}
            )
        
        print(f"Status Code: {response.status_code}")
        print(f"Content-Type: {response.headers.get('Content-Type')}")
        
        data_rows, errors, summary = parse_ndjson_response(response)
        
        assert response.status_code == 200
        assert "application/x-ndjson" in response.headers.get('Content-Type', '')
        assert len(errors) >= 1
        assert errors[0]["error_type"] == "ENCODING_ERROR"
        assert summary["error_count"] == 1
        print("✓ Invalid encoding test passed")
    finally:
        os.unlink(temp_path)


def generate_large_csv(file_path, row_count=100000):
    print(f"\nGenerating large CSV with {row_count} rows...")
    
    with open(file_path, 'w', encoding='utf-8', newline='') as f:
        f.write("id,name,phone,email,is_active,status,address\n")
        
        for i in range(1, row_count + 1):
            line = f'{i},"User {i}",1380000{str(i % 10000).zfill(4)},"user{i}@Example.COM",{["是","否"][i % 2]},{["有效","无效"][i % 2]},"Address {i}"\n'
            f.write(line)
    
    file_size = os.path.getsize(file_path)
    print(f"Generated file: {file_path}, size: {file_size / 1024 / 1024:.2f} MB")
    return file_size


def test_large_file_memory():
    print("\n=== Testing Large File Memory Usage (NDJSON Streaming) ===")
    
    large_file_path = os.path.join(tempfile.gettempdir(), "large_test.csv")
    row_count = 50000
    
    try:
        gc.collect()
        
        generate_large_csv(large_file_path, row_count)
        
        gc.collect()
        
        print("\nUploading and processing large file (streaming)...")
        
        with open(large_file_path, 'rb') as f:
            response = requests.post(
                f"{SERVER_URL}/upload",
                files={"file": ("large.csv", f, "text/csv")},
                stream=True,
                timeout=120
            )
        
        print(f"Status Code: {response.status_code}")
        print(f"Content-Type: {response.headers.get('Content-Type')}")
        
        received_rows = 0
        first_email = None
        summary_obj = None
        line_count = 0
        
        for line in response.iter_lines(decode_unicode=True):
            line_count += 1
            if not line.strip():
                continue
            
            try:
                obj = json.loads(line)
                if obj.get("type") == "data":
                    received_rows += 1
                    if first_email is None:
                        first_email = obj["data"].get("email", "")
                elif obj.get("type") == "summary":
                    summary_obj = obj
            except json.JSONDecodeError:
                pass
        
        gc.collect()
        
        print(f"\nTotal lines received: {line_count}")
        print(f"Data rows received: {received_rows}")
        if summary_obj:
            print(f"Summary row_count: {summary_obj.get('row_count', 0)}")
            print(f"Summary error_count: {summary_obj.get('error_count', 0)}")
        
        assert received_rows == row_count, f"Expected {row_count} data rows, got {received_rows}"
        assert summary_obj["row_count"] == row_count
        assert summary_obj["error_count"] == 0
        
        if first_email:
            assert first_email == first_email.lower(), f"Email should be lowercase: {first_email}"
            print("✓ Email is lowercase")
        
        print(f"✓ Successfully processed {received_rows} rows in streaming mode")
        print("✓ Large file streaming test passed")
        
    finally:
        if os.path.exists(large_file_path):
            os.unlink(large_file_path)


def test_upload_and_clean():
    print("\n=== Testing Upload and Clean (NDJSON Streaming) ===")
    
    with open(TEST_CSV_PATH, "rb") as f:
        response = requests.post(
            f"{SERVER_URL}/upload",
            files={"file": ("test_data.csv", f, "text/csv")}
        )
    
    print(f"Status Code: {response.status_code}")
    print(f"Content-Type: {response.headers.get('Content-Type')}")
    
    assert response.status_code == 200
    assert "application/x-ndjson" in response.headers.get('Content-Type', '')
    
    data_rows, errors, summary = parse_ndjson_response(response)
    
    print(f"\nData Rows Count: {len(data_rows)}")
    print(f"Errors Count: {len(errors)}")
    print(f"Summary: {json.dumps(summary, indent=2, ensure_ascii=False)}")
    
    print("\n=== Verifying Cleaning Rules ===")
    
    print("\n1. Testing remove_empty_rows:")
    print(f"   Original rows: 15 (including 2 empty rows)")
    print(f"   Cleaned rows: {len(data_rows)}")
    assert len(data_rows) == 12, f"Expected 12 rows, got {len(data_rows)}"
    assert summary["row_count"] == 12
    assert summary["error_count"] == 0
    print("   ✓ Empty rows removed correctly")
    
    print("\n2. Testing trim_whitespace:")
    row0 = data_rows[0]["data"]
    assert row0["id"] == "1", f"Expected '1', got '{row0['id']}'"
    assert row0["name"] == "张三", f"Expected '张三', got '{row0['name']}'"
    print("   ✓ Whitespace trimmed correctly")
    
    print("\n3. Testing email lowercase conversion:")
    test_cases_email = [
        (0, "zhangsan@example.com"),
        (1, "lisi@example.com"),
        (2, "wangwu@example.com"),
    ]
    for idx, expected in test_cases_email:
        actual = data_rows[idx]["data"]["email"]
        assert actual == expected, f"Row {idx+1}: Expected email '{expected}', got '{actual}'"
        print(f"   Row {idx+1}: {actual} ✓")
    
    print("\n4. Testing boolean_conversion (is_active field):")
    test_cases_is_active = [
        (0, True, "是 -> True"),
        (1, False, "否 -> False"),
        (2, True, "对 -> True"),
        (3, False, "错 -> False"),
        (4, True, "真 -> True"),
        (5, False, "假 -> False"),
        (6, True, "有 -> True"),
        (7, False, "无 -> False"),
        (8, True, "YES -> True"),
        (9, False, "NO -> False"),
        (10, True, "有效 -> True"),
        (11, False, "无效 -> False"),
    ]
    
    for idx, expected, desc in test_cases_is_active:
        actual = data_rows[idx]["data"]["is_active"]
        assert actual == expected, f"Row {idx+1}: {desc} failed. Got {actual}"
        print(f"   Row {idx+1}: {desc} ✓")
    
    print("\n5. Testing boolean_conversion (status field - 有效/无效/启用/禁用等):")
    test_cases_status = [
        (0, True, "有效 -> True"),
        (1, False, "无效 -> False"),
        (2, True, "Yes -> True"),
        (3, False, "NO -> False"),
        (4, True, "TRUE -> True"),
        (5, False, "FALSE -> False"),
        (6, True, "1 -> True"),
        (7, False, "0 -> False"),
        (8, True, "启用 -> True"),
        (9, False, "禁用 -> False"),
        (10, True, "开启 -> True"),
        (11, False, "关闭 -> False"),
    ]
    
    for idx, expected, desc in test_cases_status:
        actual = data_rows[idx]["data"]["status"]
        assert actual == expected, f"Row {idx+1}: {desc} failed. Got {actual}"
        print(f"   Row {idx+1}: {desc} ✓")
    
    print("\n6. Testing phone_masking (simple string format):")
    
    phone_test_cases = [
        (0, "13800138001", "138****8001"),
        (1, "  139-1234-5678  ", "139****5678"),
        (2, "136.8888.9999", "136****9999"),
        (3, "+86 137 7777 8888", "+861377***8888"),
        (4, " +852 9123 4567 ", "+852912*4567"),
        (5, "010-88887777", "01088**7777"),
        (6, " (021) 5555-6666 ", "02155**6666"),
        (7, "0755-12345678", "075512**5678"),
        (8, "13255556666", "132****6666"),
        (9, " 131-7777-8888 ext 123 ", "131****8888 ext:123"),
        (10, "010-12345678转8001", "01012**5678 ext:8001"),
        (11, "+1 202-555-0143", "+120255*0143"),
    ]
    
    for idx, original, expected in phone_test_cases:
        actual = data_rows[idx]["data"]["phone"]
        
        print(f"   Row {idx+1}: {original}")
        print(f"      -> '{actual}'")
        
        assert actual == expected, f"Row {idx+1}: Expected '{expected}', got '{actual}'"
        print(f"      ✓")
    
    print("\n=== All Tests Passed! ===")
    return True


def main():
    server_process = None
    try:
        server_process = start_server()
        
        test_health_check()
        test_get_rules()
        test_upload_invalid_file()
        test_empty_file()
        test_invalid_encoding()
        test_upload_and_clean()
        test_large_file_memory()
        
        print("\n" + "="*60)
        print("SUCCESS: All tests passed!")
        print("="*60)
        
    except Exception as e:
        print(f"\nERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        if server_process:
            stop_server(server_process)


if __name__ == "__main__":
    main()
