import subprocess
import time
import requests
import json
import sys

SERVER_URL = "http://localhost:5001"
TEST_CSV_PATH = "test_data.csv"


def start_server():
    print("Starting Flask server...")
    process = subprocess.Popen(
        [sys.executable, "app.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE
    )
    
    for _ in range(10):
        try:
            response = requests.get(f"{SERVER_URL}/health", timeout=2)
            if response.status_code == 200:
                print("Server started successfully!")
                return process
        except requests.exceptions.RequestException:
            pass
        time.sleep(1)
    
    process.terminate()
    raise Exception("Failed to start server within 10 seconds")


def stop_server(process):
    print("\nStopping server...")
    process.terminate()
    process.wait()
    print("Server stopped.")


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
    print(f"Response: {json.dumps(response.json(), indent=2, ensure_ascii=False)}")
    assert response.status_code == 200
    assert response.json()["success"] == True
    print("✓ Get rules passed")


def test_upload_invalid_file():
    print("\n=== Testing Upload Invalid File ===")
    response = requests.post(f"{SERVER_URL}/upload", files={})
    print(f"Status Code: {response.status_code}")
    print(f"Response: {json.dumps(response.json(), indent=2, ensure_ascii=False)}")
    assert response.status_code == 400
    print("✓ Invalid file test passed")


def test_upload_and_clean():
    print("\n=== Testing Upload and Clean ===")
    
    with open(TEST_CSV_PATH, "rb") as f:
        response = requests.post(
            f"{SERVER_URL}/upload",
            files={"file": ("test_data.csv", f, "text/csv")}
        )
    
    print(f"Status Code: {response.status_code}")
    result = response.json()
    print(f"Response Count: {result.get('count')}")
    print(f"Response Data: {json.dumps(result, indent=2, ensure_ascii=False)}")
    
    assert response.status_code == 200
    assert result["success"] == True
    
    data = result["data"]
    
    print("\n=== Verifying Cleaning Rules ===")
    
    print("\n1. Testing remove_empty_rows:")
    print(f"   Original rows: 13 (including 2 empty rows)")
    print(f"   Cleaned rows: {len(data)}")
    assert len(data) == 10, f"Expected 10 rows, got {len(data)}"
    print("   ✓ Empty rows removed correctly")
    
    print("\n2. Testing trim_whitespace:")
    row1 = data[0]
    assert row1["id"] == "1", f"Expected '1', got '{row1['id']}'"
    assert row1["name"] == "张三", f"Expected '张三', got '{row1['name']}'"
    assert row1["email"] == "zhangsan@example.com", f"Expected 'zhangsan@example.com', got '{row1['email']}'"
    print("   ✓ Whitespace trimmed correctly")
    
    print("\n3. Testing boolean_conversion:")
    
    test_cases = [
        (0, "is_active", True, "是 -> True"),
        (1, "is_active", False, "否 -> False"),
        (2, "is_active", True, "对 -> True"),
        (3, "is_active", False, "错 -> False"),
        (4, "is_active", True, "真 -> True"),
        (5, "is_active", False, "假 -> False"),
        (6, "is_active", True, "有 -> True"),
        (7, "is_active", False, "无 -> False"),
        (8, "is_active", True, "YES -> True"),
        (9, "is_active", False, "NO -> False"),
    ]
    
    for idx, field, expected, desc in test_cases:
        actual = data[idx][field]
        assert actual == expected, f"Row {idx+1}: {desc} failed. Got {actual}"
        print(f"   Row {idx+1}: {desc} ✓")
    
    print("\n4. Testing phone_masking:")
    
    phone_test_cases = [
        (0, "13800138001", "138****8001"),
        (1, "  139-1234-5678  ", "139****5678"),
        (2, "136.8888.9999", "136****9999"),
        (3, "13777778888", "137****8888"),
        (4, " +86 135 6666 7777 ", "861******7777"),
        (5, "134-1111-2222", "134****2222"),
        (6, " (010) 8888-7777 ", "010****7777"),
        (7, "13333334444", "133****4444"),
        (8, "13255556666", "132****6666"),
        (9, " 131-7777-8888 ext 123 ", "131*******8123"),
    ]
    
    for idx, original, expected in phone_test_cases:
        actual = data[idx]["phone"]
        assert actual == expected, f"Row {idx+1}: Phone masking failed. Original: {original}, Expected: {expected}, Got: {actual}"
        print(f"   Row {idx+1}: {original} -> {actual} ✓")
    
    print("\n=== All Tests Passed! ===")
    return True


def main():
    server_process = None
    try:
        server_process = start_server()
        
        test_health_check()
        test_get_rules()
        test_upload_invalid_file()
        test_upload_and_clean()
        
        print("\n" + "="*50)
        print("SUCCESS: All tests passed!")
        print("="*50)
        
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
