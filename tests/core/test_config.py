from app.core.config import Settings

def test_cors_origins_string_parsing():
    """쉼표로 구분된 문자열이 리스트로 정상 변환되는지 테스트합니다."""
    
    # 1. 띄어쓰기가 포함된 쉼표 문자열을 넣었을 때
    raw_input = "http://localhost:3000, http://localhost:5173 ,http://127.0.0.1:8000"
    result = Settings.assemble_cors_origins(raw_input)
    
    assert isinstance(result, list)
    assert len(result) == 3
    assert result[0] == "http://localhost:3000"
    assert result[1] == "http://localhost:5173"   # 양옆 띄어쓰기가 제거되어야 함
    assert result[2] == "http://127.0.0.1:8000"

def test_cors_origins_already_list():
    """이미 리스트 형태이거나 JSON 배열 문자열일 때 그대로 반환하는지 테스트합니다."""
    
    # 2. 파이썬 리스트가 들어왔을 때
    list_input = ["http://localhost:3000", "http://localhost:5173"]
    assert Settings.assemble_cors_origins(list_input) == list_input

    # 3. JSON 배열 형태의 문자열이 들어왔을 때
    json_string_input = '["http://localhost:3000"]'
    assert Settings.assemble_cors_origins(json_string_input) == json_string_input