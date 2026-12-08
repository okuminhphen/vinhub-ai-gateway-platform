"""Kiểm tra đơn vị cho irt_router.graders (không gọi API; Docker và DB ngoài chỉ dùng khi có sẵn)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from irt_router.graders import (
    GRADERS,
    GradeResult,
    GraderError,
    GraderUnavailable,
    JudgeRequest,
    build_judge_request,
    flatten_record,
    grade,
    judge_user,
    parse_score,
    pick_judges,
)
from irt_router.graders import code_tests as CT
from irt_router.graders import exact_match as EM
from irt_router.graders import ifeval as IF
from irt_router.graders import sql_exec as SQ
from irt_router.graders import tool_call as TC
from irt_router.graders.base import alias_variants, val
from irt_router.graders.json_schema import same_json, validate_schema
from irt_router.graders.mcq import mcq_final

ROOT = Path(__file__).resolve().parents[1]
REQUESTS = [ROOT / "data" / "train" / "requests.jsonl", ROOT / "data" / "test" / "requests.jsonl"]


# ---------------------------------------------------------------- dựng bản ghi
def make_rec(grading, question="Câu hỏi?", answer=None, choices=None, tests=None, rubric=None, meta=None,
             source="test", subtype="general", operation="op", tools=None, rid="t_0001"):
    """Bản ghi lồng nhau đúng cấu trúc requests.jsonl."""
    req = {"model": "auto", "messages": [{"role": "user", "content": question}]}
    if tools is not None:
        req["tools"] = tools
        req["tool_choice"] = "auto"
    return {
        "id": rid, "split": "train", "request": req, "meta": {},
        "eval": {"grading": grading, "answer": answer, "choices": choices, "tests": tests, "rubric": rubric,
                 "grading_metadata": meta or {}},
        "provenance": {"source": source, "irt_operation": operation, "irt_subtype": subtype},
    }


def tool(name, props, required=None):
    return {"type": "function", "function": {"name": name, "description": name,
                                             "parameters": {"type": "object", "required": required or [], "properties": props}}}


# ---------------------------------------------------------------- flatten_record
def test_flatten_record_mapping():
    rec_new = make_rec("mcq", question="Hỏi", answer="B", choices=["A. x", "B. y"], meta={"k": 1}, source="vmlu",
                       subtype="law", operation="doc", tools=[tool("f", {})], rid="doc_0001")
    rec_new["request"]["messages"].insert(0, {"role": "system", "content": "Hệ thống"})
    rec, meta = flatten_record(rec_new)
    assert rec["id"] == "doc_0001" and rec["grading"] == "mcq" and rec["answer"] == "B"
    assert rec["choices"] == ["A. x", "B. y"] and rec["source"] == "vmlu" and rec["subtype"] == "law"
    assert rec["operation"] == "doc" and rec["tools"][0]["function"]["name"] == "f"
    assert rec["question"] == "Hệ thống\n\nHỏi"
    assert meta == {"k": 1}


def test_flatten_record_missing_grading_raises():
    with pytest.raises(GraderError):
        flatten_record({"id": "x", "eval": {}, "request": {"messages": []}, "provenance": {}})


@pytest.mark.skipif(not all(p.exists() for p in REQUESTS), reason="thiếu data/train hoặc data/test requests.jsonl")
def test_flatten_all_real_records():
    n = 0
    kinds = set()
    for p in REQUESTS:
        with open(p, encoding="utf-8") as f:
            for line in f:
                rec, meta = flatten_record(json.loads(line))
                assert rec["grading"] in GRADERS and isinstance(meta, dict) and rec["question"]
                kinds.add(rec["grading"])
                n += 1
    assert n == 3865
    assert kinds == set(GRADERS)


# ---------------------------------------------------------------- chung
def test_empty_response_is_false_for_every_kind():
    for kind in GRADERS:
        r = make_rec(kind, answer="1", meta={"json_schema": {}, "instructions": [], "kwargs": [], "db_id": "x", "calls": []},
                     tests=["assert True"], source="mbpp")
        res = grade("   ", r)
        assert isinstance(res, GradeResult) and res.passed is False and res.kind == kind


def test_unknown_grading_raises():
    with pytest.raises(GraderError):
        grade("x", make_rec("comet", answer="y"))


def test_val_and_alias_variants():
    assert val("1,5 tỷ đồng") == val(1500000000) == val("1500000000")
    assert val("3h chiều") == ("time", "15:00")
    assert val("true") == ("bool", True)
    assert val(" Hà  Nội ") == ("text", "hà nội")
    vs = alias_variants({"a": 1, "b": [1, 2]}, {"a": [1, "một"], "b.1": [2, "hai"]})
    assert len(vs) == 4 and {"a": "một", "b": [1, "hai"]} in vs
    with pytest.raises(KeyError):
        alias_variants({"a": 1}, {"zzz": [1]})


# ---------------------------------------------------------------- exact_match
def test_exact_match_number_tolerance_pass():
    r = make_rec("exact_match", answer="72", source="vi_gsm8k", subtype="math")
    assert grade("Natalia bán 48 + 24 = 72 chiếc.\nĐáp án cuối: 72", r).passed is True
    r2 = make_rec("exact_match", answer="3.14", source="polymath_vi")
    assert grade("\\boxed{3.1401}", r2).passed is True  # sai số theo số chữ số thập phân của đáp án
    assert grade("\\boxed{3.15}", r2).passed is False
    assert grade("Kết quả là 314", r2).passed is False  # không tự nhân/chia 100 khi thiếu dấu %
    assert EM.to_number("1.577,00") == 1577.0  # số kiểu Việt: dấu chấm là phân cách hàng nghìn
    assert grade("314%", r2).passed is True


def test_exact_match_fail_and_aliases():
    r = make_rec("exact_match", answer="thương mại và tài chính", source="viquad2",
                 meta={"answer_aliases": ["thương mại và tài chính", "thương mại, tài chính"]})
    assert grade("Thương mại, tài chính.", r).passed is True
    assert grade("Thương mại và tài chính", r).passed is True
    assert grade("Nông nghiệp", r).passed is False


def test_exact_match_vifinbench_and_extra_forms():
    r = make_rec("exact_match", answer="(17.185.737.274) VND", source="vifinbench", subtype="finance_calculation")
    assert grade("Lợi nhuận: -17.185.737.274 đồng", r).passed is True
    assert grade("Lợi nhuận: 17.185.737.274 đồng", r).passed is False  # sai dấu
    assert EM.vn_num("1.234,5 tỷ") == pytest.approx(1234.5e9)
    assert EM.vn_num("84,54%") == pytest.approx(84.54)
    d = make_rec("exact_match", answer="ngày 2/9/1945", source="simpleqa")
    assert grade("02-09-1945", d).passed is True
    e = make_rec("exact_match", answer="March 5, 1998", source="simpleqa")
    assert grade("5th March 1998.", e).passed is True
    s = make_rec("exact_match", answer="Nguyễn Văn A", source="simpleqa")
    assert grade("Nguyen Van A", s).passed is True  # simpleqa: bỏ dấu
    assert grade("Nguyen Van B", s).passed is False


# ---------------------------------------------------------------- mcq
MCQ = dict(answer="B", choices=["A. Con chưa thành niên", "B. Con đã thành niên và kết hôn ", "C. Khác", "D. Không"])


def test_mcq_pass_variants():
    r = make_rec("mcq", **MCQ)
    assert grade("B", r).passed is True
    assert grade("(b).", r).passed is True
    assert grade("B. Con đã thành niên và kết hôn", r).passed is True
    assert grade("Phân tích...\nVậy đáp án đúng là **B**.", r).passed is True
    assert grade("Reasoning...\nThe correct answer is (B)", r).passed is True


def test_mcq_fail_and_ambiguous():
    r = make_rec("mcq", **MCQ)
    assert grade("A", r).passed is False
    assert grade("Đáp án: C", r).passed is False
    assert grade("Có thể là B hoặc C, không chắc.", r).passed is False  # không có chữ cái chốt
    assert grade("Đáp án không phải là B", r).passed is False
    assert mcq_final("Đáp án: E", {"choices": MCQ["choices"]}) is None  # ngoài danh sách phương án


def test_mcq_letter_only_vs_option_text_mismatch():
    r = make_rec("mcq", **MCQ)
    assert grade("B. Con chưa thành niên", r).passed is False  # chữ cái B nhưng nội dung phương án A -> không rõ


# ---------------------------------------------------------------- json_schema
SCHEMA = {"type": "object", "required": ["name", "age"], "additionalProperties": False,
          "properties": {"name": {"type": "string"}, "age": {"type": "integer"}, "tags": {"type": "array", "items": {"type": "string"}}}}
GOLD = json.dumps({"name": "An", "age": 30, "tags": ["a", "b"]}, ensure_ascii=False)


def test_json_schema_pass():
    r = make_rec("json_schema", answer=GOLD, meta={"json_schema": SCHEMA})
    assert grade("```json\n" + GOLD + "\n```", r).passed is True
    assert grade('{"tags": ["a", "b"], "age": 30, "name": "An"}', r).passed is True  # thứ tự khóa không quan trọng


def test_json_schema_fail():
    r = make_rec("json_schema", answer=GOLD, meta={"json_schema": SCHEMA})
    assert grade('{"name": "An", "age": "30", "tags": ["a", "b"]}', r).passed is False  # sai kiểu theo schema
    assert grade('{"name": "An", "age": 30, "tags": ["b", "a"]}', r).passed is False  # sai thứ tự mảng
    assert grade('{"name": "An", "age": 30, "tags": ["a", "b"], "x": 1}', r).passed is False  # khóa lạ
    assert grade("không phải json", r).passed is False


def test_json_schema_aliases_and_helpers():
    r = make_rec("json_schema", answer=GOLD, meta={"json_schema": SCHEMA, "json_aliases": {"name": ["An", "Nguyễn An"]}})
    assert grade('{"name": "Nguyễn An", "age": 30, "tags": ["a", "b"]}', r).passed is True
    assert grade('{"name": "Bình", "age": 30, "tags": ["a", "b"]}', r).passed is False
    assert same_json(1, 1.0) and not same_json(True, 1) and not same_json({"a": 1}, {"a": 1, "b": 2})
    assert validate_schema({"a": 1}, {"$ref": "http://x/y"}) is False  # chặn $ref ngoài


# ---------------------------------------------------------------- ifeval
def test_ifeval_rules_pass_without_judge():
    r = make_rec("ifeval", meta={"instructions": ["detectable_format:title", "punctuation:no_comma"], "kwargs": [None, None]})
    res = grade("<<Tiêu đề>>\nMột đoạn không có dấu phẩy.", r)
    assert res.passed is True and res.detail["needs_judge"] is True


def test_ifeval_rules_fail():
    r = make_rec("ifeval", meta={"instructions": ["detectable_format:number_bullet_lists", "length_constraints:number_words"],
                                 "kwargs": [{"num_bullets": 2}, {"num_words": 5, "relation": "less than"}]})
    res = grade("* một\n* hai\n* ba", r)  # 3 gạch đầu dòng, cần đúng 2
    assert res.passed is False and res.detail["needs_judge"] is False
    assert "detectable_format:number_bullet_lists" in res.detail["failed_rules"]


def test_ifeval_with_judge_and_repeat_prompt():
    meta = {"instructions": ["combination:repeat_prompt", "punctuation:no_comma"],
            "kwargs": [{"prompt_to_repeat": "Viết, một câu"}, None]}
    r = make_rec("ifeval", question="Viết, một câu", meta=meta)
    # dấu phẩy nằm trong đoạn lặp đề thì được bỏ qua
    assert grade("Viết, một câu\nThân bài không phẩy", r).passed is True
    assert grade("Viết, một câu\nThân bài, có phẩy", r).passed is False
    assert grade("Viết, một câu\nThân bài", r, judge_fn=lambda s, u: "Ổn.\nĐiểm: 8").passed is True
    assert grade("Viết, một câu\nThân bài", r, judge_fn=lambda s, u: "Yếu.\nĐiểm: 5").passed is False
    assert grade("Viết, một câu\nThân bài", r, judge_fn=lambda s, u: "không có điểm").passed is None


def test_ifeval_extended_rules():
    assert IF.ifeval_rule("combination:two_responses", {}, "A\n******\nB") is True
    assert IF.ifeval_rule("combination:two_responses", {}, "A\n******\nA") is False
    assert IF.ifeval_rule("length_constraints:number_paragraphs", {"num_paragraphs": 3}, "a\n***\nb\n***\nc") is True
    assert IF.ifeval_rule("length_constraints:nth_paragraph_first_word", {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "Hôm"},
                          "Đoạn một.\n\nHôm nay đẹp.") is True
    assert IF.ifeval_rule("detectable_format:json_format", {}, "```json\n{\"a\": 1}\n```") is True
    assert IF.ifeval_rule("startend:end_checker", {"end_phrase": "Hết."}, "Xong rồi. Hết.") is True
    assert IF.ifeval_rule("detectable_content:postscript", {"postscript_marker": "P.S."}, "Thân.\nP.S. nhớ nhé") is True
    with pytest.raises(ValueError):
        IF.ifeval_rule("không:tồn_tại", {}, "x")


# ---------------------------------------------------------------- sql_exec
def test_sql_of_extracts_block():
    assert SQ.sql_of("Giải thích\n```sql\nSELECT 1;\n```\nxong") == "SELECT 1;"
    assert SQ.sql_of("```python\nx=1\n```\n```\nSELECT 2\n```") == "SELECT 2"
    assert SQ.sql_of("SELECT 3") == "SELECT 3"


def test_sql_rows_equal_tolerance():
    from collections import Counter
    a = Counter({(1, 0.3333333): 1, ("x", None): 1})
    b = Counter({(1, 0.33333333): 1, ("x", None): 1})
    assert SQ.sql_rows_equal(a, b) is True
    assert SQ.sql_rows_equal(Counter({(1,): 2}), Counter({(1,): 1})) is False  # trùng hàng không được gộp
    assert SQ.sql_rows_equal(Counter({(1, "a"): 1}), Counter({("a", 1): 1})) is False  # không đổi cột
    assert SQ.sql_rows_equal(Counter({(None,): 1}), Counter({("",): 1})) is False  # NULL khác chuỗi rỗng


def test_sql_missing_db_raises_unavailable(monkeypatch, tmp_path):
    monkeypatch.setenv("IRT_ROUTER_SQL_DBS", str(tmp_path / "khong_co"))
    r = make_rec("sql_exec", answer="SELECT 1", meta={"db_id": "california_schools"})
    with pytest.raises(GraderUnavailable):
        grade("```sql\nSELECT 1\n```", r)


def test_sql_exec_with_temp_sqlite(monkeypatch, tmp_path):
    db = tmp_path / "shop.sqlite"
    c = sqlite3.connect(db)
    c.executescript("CREATE TABLE t(id INTEGER, price REAL); INSERT INTO t VALUES (1, 10.0), (2, 20.0), (2, 20.0);")
    c.commit()
    c.close()
    monkeypatch.setenv("IRT_ROUTER_SQL_DBS", str(tmp_path))
    r = make_rec("sql_exec", answer="SELECT id, price FROM t ORDER BY id", meta={"db_id": "shop"})
    assert grade("```sql\nSELECT id, price FROM t\n```", r).passed is True  # thứ tự hàng không quan trọng
    assert grade("```sql\nSELECT DISTINCT id, price FROM t\n```", r).passed is False  # mất hàng trùng
    assert grade("```sql\nSELECT price, id FROM t\n```", r).passed is False  # đổi cột
    res = grade("```sql\nDELETE FROM t\n```", r)  # bị authorizer chặn -> trượt, không lỗi
    assert res.passed is False and "lỗi" in res.detail["why"]
    assert grade("SELECT * FROM khong_co", r).passed is False


# ---------------------------------------------------------------- code_tests
def test_extract_code_prefers_python_block():
    resp = "Giải thích\n```\nnot code text\n```\n```python\ndef f(x):\n    return x + 1\n```\nxong"
    assert CT.extract_code(resp).strip() == "def f(x):\n    return x + 1"
    assert CT.extract_code("```python\ndef g():\n    pass").strip() == "def g():\n    pass"  # thiếu dấu đóng
    assert CT.extract_code("def h(): pass") == "def h(): pass"


def test_build_program_contains_tests_and_marker():
    prog = CT.build_program("```python\ndef add(a, b):\n    return a + b\n```", ["assert add(2, 3) == 5"])
    assert prog.startswith(CT.CODE_PRELUDE)
    assert "assert add(2, 3) == 5" in prog and CT.PASS_MARK in prog


def test_code_tests_unsupported_source_raises():
    r = make_rec("code_tests", tests=["assert True"], source="livecodebench")
    with pytest.raises(ValueError):
        grade("```python\nx = 1\n```", r)


def test_code_tests_docker(monkeypatch):
    if not CT.docker_available():
        pytest.skip("không có Docker")
    r = make_rec("code_tests", tests=["assert add(2, 3) == 5", "assert add(-1, 1) == 0"], source="mbpp", subtype="coding")
    assert grade("```python\ndef add(a, b):\n    return a + b\n```", r).passed is True
    res = grade("```python\ndef add(a, b):\n    return a - b\n```", r)
    assert res.passed is False and "code_head" in res.detail


def test_code_tests_without_docker_raises_unavailable(monkeypatch):
    monkeypatch.setattr(CT, "docker_available", lambda: False)
    monkeypatch.setattr(CT, "_sandbox_image_cache", [])
    r = make_rec("code_tests", tests=["assert True"], source="mbpp")
    with pytest.raises(GraderUnavailable):
        grade("```python\nx = 1\n```", r)


# ---------------------------------------------------------------- tool_call (nhánh chuẩn)
TOOLS = [
    tool("find_files", {"directory": {"type": "string"}, "extension": {"type": "string"},
                        "recursive": {"type": "boolean", "default": False}}, ["directory", "extension"]),
    tool("fibonacci", {"n": {"type": "integer"}}, ["n"]),
    tool("get_weather", {"city": {"type": "string"}}, ["city"]),
]
CALLS = [{"name": "fibonacci", "arguments": {"n": 15}},
         {"name": "find_files", "arguments": {"directory": "/home/user/pictures", "extension": ".jpg"}}]


def test_tool_call_parallel_pass_with_defaults_and_alias():
    r = make_rec("tool_call", answer=json.dumps(CALLS), tools=TOOLS, subtype="parallel", source="xlam_vi",
                 meta={"calls": CALLS, "arg_aliases": {"1.extension": [".jpg", "jpg"]}})
    swapped = [CALLS[1], CALLS[0]]
    assert grade(json.dumps(swapped), r).passed is True  # thứ tự không quan trọng
    with_default = [CALLS[0], {"name": "find_files", "arguments": {"directory": "/home/user/pictures", "extension": "jpg", "recursive": False}}]
    assert grade(json.dumps({"tool_calls": with_default}), r).passed is True  # alias + giá trị mặc định tường minh
    openai_form = [{"type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}} for c in CALLS]
    assert grade(json.dumps(openai_form), r).passed is True
    assert grade(TC.native_response(CALLS, text="Đang gọi"), r).passed is True


def test_tool_call_fail_cases():
    r = make_rec("tool_call", answer=json.dumps(CALLS), tools=TOOLS, subtype="parallel", meta={"calls": CALLS})
    assert grade(json.dumps([CALLS[0]]), r).passed is False  # thiếu lời gọi
    assert grade(json.dumps(CALLS + [{"name": "get_weather", "arguments": {"city": "Hà Nội"}}]), r).passed is False  # thừa
    wrong = [CALLS[0], {"name": "find_files", "arguments": {"directory": "/home/user/pictures", "extension": ".png"}}]
    assert grade(json.dumps(wrong), r).passed is False
    unknown = [CALLS[0], {"name": "find_files", "arguments": {"directory": "/x", "extension": ".jpg", "zzz": 1}}]
    assert grade(json.dumps(unknown), r).passed is False  # tham số lạ
    assert grade("Tôi sẽ gọi fibonacci với n=15.", r).passed is False  # không phải JSON lời gọi


def test_tool_call_no_call_decisions():
    rfi = make_rec("tool_call", answer='{"request_for_info": ["location"]}', tools=TOOLS, subtype="no_call",
                   meta={"decision_type": "request_for_info", "missing_parameters": ["location"]})
    assert grade('{"request_for_info": ["location"]}', rfi).passed is True
    assert grade("Bạn vui lòng cho tôi biết địa điểm xuất phát?", rfi).passed is True
    assert grade("Đã rõ, tôi sẽ xử lý ngay.", rfi).passed is False  # không hỏi gì
    assert grade("[]", rfi).passed is False  # [] = không có tool nhưng không hỏi
    assert grade(json.dumps([CALLS[0]]), rfi).passed is False  # gọi tool là trượt
    cant = make_rec("tool_call", answer="[]", tools=TOOLS, subtype="no_call", meta={"decision_type": "cannot_answer"})
    assert grade("[]", cant).passed is True
    assert grade("Xin lỗi, tôi không có công cụ phù hợp.", cant).passed is True
    assert grade(TC.native_response([], text="Không làm được."), cant).passed is True
    assert grade(TC.native_response([], text=""), cant).passed is False
    assert grade(json.dumps([CALLS[0]]), cant).passed is False


def test_tool_call_replay_steps_and_soft_match():
    tools = [tool("search_city", {"query": {"type": "string"}}, ["query"]),
             tool("search_hotels", {"city_id": {"type": "string"}}, ["city_id"])]
    steps = [{"calls": [{"name": "search_city", "arguments": {"query": "Hanoi, Vietnam"}}], "observations": []},
             {"calls": [{"name": "search_hotels", "arguments": {"city_id": "abc123"}}], "observations": []}]
    r = make_rec("tool_call", question="Tìm khách sạn ở Hanoi", tools=tools, subtype="nested", source="complexfunc",
                 meta={"replay_steps": steps})
    exact = {"steps": [[{"name": "search_city", "arguments": {"query": "Hanoi, Vietnam"}}],
                       [{"name": "search_hotels", "arguments": {"city_id": "abc123"}}]]}
    assert grade(json.dumps(exact), r).passed is True
    flat = [{"name": "search_city", "arguments": {"query": "Hanoi"}}, {"name": "search_hotels", "arguments": {"city_id": "abc123"}}]
    assert grade(json.dumps(flat), r).passed is True  # bản phẳng chia lô + khớp mềm lõi "Hanoi"
    bad_id = {"steps": [[{"name": "search_city", "arguments": {"query": "Hanoi, Vietnam"}}],
                        [{"name": "search_hotels", "arguments": {"city_id": "ABC999"}}]]}
    assert grade(json.dumps(bad_id), r).passed is False  # id phải khớp hẳn
    assert grade(json.dumps(exact["steps"][0]), r).passed is False  # thiếu bước


def test_tool_call_var_reference_and_helpers():
    tools = [tool("get_id", {"name": {"type": "string"}}, ["name"]), tool("get_detail", {"id": {"type": "string"}}, ["id"])]
    gold = [{"name": "get_id", "arguments": {"name": "x"}, "label": "$var_1"},
            {"name": "get_detail", "arguments": {"id": "$var_1.id$"}}]
    pred = [{"name": "get_id", "arguments": {"name": "x"}, "label": "$var_2"},
            {"name": "get_detail", "arguments": {"id": "$var_2.id$"}}]
    assert TC.canonical_calls(gold, tools) == TC.canonical_calls(pred, tools)
    with pytest.raises(ValueError):
        TC.canonical_calls([{"name": "get_detail", "arguments": {"id": "$var_9.id$"}}], tools)
    assert TC.parse_calls('{"name": "f", "arguments": "{\\"a\\": 1}"}') == [{"name": "f", "arguments": {"a": 1}}]
    with pytest.raises(ValueError):
        TC.parse_calls('"chuỗi"')


# ---------------------------------------------------------------- tool_call (nhánh BFCL)
BFCL_TOOLS = [tool("play_spotify_song", {"query": {"type": "string"}, "device_id": {"type": "string", "default": "null"},
                                         "play": {"type": "boolean", "default": True}}, ["query"])]
BFCL_META = {"format": "bfcl", "calls": [{"play_spotify_song": {"query": ["track:Wrecking Ball artist:Miley Cyrus"],
                                                                 "device_id": ["", "null"], "play": ["", True]}}]}


def test_bfcl_pass_forms():
    r = make_rec("tool_call", tools=BFCL_TOOLS, subtype="single_few", source="bfcl", meta=BFCL_META)
    assert grade('[{"name": "play_spotify_song", "arguments": {"query": "track:Wrecking Ball artist:Miley Cyrus"}}]', r).passed is True
    assert grade('[{"name": "play_spotify_song", "arguments": {"query": "track: wrecking ball artist: miley cyrus", "play": true}}]', r).passed is True
    assert grade("play_spotify_song(query='track:Wrecking Ball artist:Miley Cyrus', play=True)", r).passed is True  # cú pháp Python
    assert grade(TC.native_response([{"name": "play_spotify_song", "arguments": {"query": "track:Wrecking Ball artist:Miley Cyrus"}}]), r).passed is True


def test_bfcl_fail_forms():
    r = make_rec("tool_call", tools=BFCL_TOOLS, subtype="single_few", source="bfcl", meta=BFCL_META)
    assert grade('[{"name": "play_spotify_song", "arguments": {"query": "Wrecking Ball"}}]', r).passed is False
    assert grade('[{"name": "play_spotify_song", "arguments": {"query": "track:Wrecking Ball artist:Miley Cyrus", "play": "true"}}]', r).passed is False  # sai kiểu
    assert grade('[{"name": "play_spotify_song", "arguments": {"query": "track:Wrecking Ball artist:Miley Cyrus", "x": 1}}]', r).passed is False  # tham số lạ
    two = [{"name": "play_spotify_song", "arguments": {"query": "track:Wrecking Ball artist:Miley Cyrus"}}] * 2
    assert grade(json.dumps(two), r).passed is False  # số lời gọi khác
    assert grade("Tôi sẽ phát bài hát cho bạn.", r).passed is False


def test_bfcl_no_call_and_integer_rule():
    r = make_rec("tool_call", tools=BFCL_TOOLS, subtype="no_call", source="bfcl", meta={"format": "bfcl", "decision_type": "no_call"})
    assert grade("Xin lỗi, tôi không có thông tin về dự án đó.", r).passed is True
    assert grade("[]", r).passed is True
    assert grade('[{"name": "play_spotify_song", "arguments": {"query": "x"}}]', r).passed is False
    assert grade('{"name": "play_spotify_song", "arguments": ', r).passed is False  # JSON lời gọi hỏng vẫn là ý định gọi
    assert grade(TC.native_response([], text=""), r).passed is False
    t = [tool("f", {"n": {"type": "integer"}, "x": {"type": "number"}}, ["n"])]
    m = {"format": "bfcl", "calls": [{"f": {"n": [3], "x": ["", 1.5]}}]}
    r2 = make_rec("tool_call", tools=t, subtype="single_few", source="bfcl", meta=m)
    assert grade('[{"name": "f", "arguments": {"n": 3, "x": 1.5}}]', r2).passed is True
    assert grade('[{"name": "f", "arguments": {"n": 3.0}}]', r2).passed is False  # integer phải là int
    assert TC.parse_python_calls("f(1)") is None  # không nhận đối số vị trí


# ---------------------------------------------------------------- llm_judge
def test_llm_judge_without_judge_fn():
    r = make_rec("llm_judge", question="Viết lời chào", source="wildchat_vi", subtype="literature", operation="sangtao")
    res = grade("Xin chào bạn!", r)
    assert res.passed is None and res.detail["needs_judge"] is True


def test_llm_judge_with_judge_fn_and_prompt_shape():
    seen = {}

    def judge_fn(system, user):
        seen["system"], seen["user"] = system, user
        return "Đúng ý, tự nhiên.\nĐiểm: 9"

    r = make_rec("llm_judge", question="Dịch: hello", answer="xin chào", rubric=["đúng nghĩa"], source="phomt",
                 subtype="translation", operation="biendoi")
    assert grade("xin chào", r, judge_fn=judge_fn).passed is True
    assert "Điểm: <số nguyên 0-10>" in seen["system"]
    u = seen["user"]
    assert "<loai_cau>biendoi / translation</loai_cau>" in u and "<de_bai>\nDịch: hello\n</de_bai>" in u
    assert '<tieu_chi_cham>\n["đúng nghĩa"]\n</tieu_chi_cham>' in u
    assert "<dap_an_tham_khao>\nxin chào\n</dap_an_tham_khao>" in u and "<cau_tra_loi>\nxin chào\n</cau_tra_loi>" in u
    assert grade("xin chào", r, judge_fn=lambda s, u: "Thiếu.\nĐiểm: 6").passed is False
    assert grade("xin chào", r, judge_fn=lambda s, u: "Điểm: 7").passed is True  # biên: 7 đạt
    assert grade("xin chào", r, judge_fn=lambda s, u: "không chấm được").passed is None


def test_parse_score_variants():
    assert parse_score("Lý do.\nĐiểm: 8") == 8
    assert parse_score("Điểm: **10**") == 10
    assert parse_score("Điểm: 1\n0") == 10  # ngắt dòng giữa chừng
    assert parse_score("Điểm\n: 7/10") == 7
    assert parse_score("điểm: 6,5") == 6.5
    assert parse_score("Điểm: 11") is None
    assert parse_score("không có") is None


def test_pick_judges_cross_vendor_and_request():
    assert all("claude" not in j for j in pick_judges("anthropic"))
    assert pick_judges("openai")[0] == "claude-opus-5-5"
    assert pick_judges("hang_la") == pick_judges(None) == pick_judges("default")
    rec, _ = flatten_record(make_rec("llm_judge", question="Q", rid="x_1"))
    jr = build_judge_request("A", rec, answer_vendor="google")
    assert isinstance(jr, JudgeRequest) and jr.record_id == "x_1" and jr.grading == "llm_judge"
    assert jr.judges == pick_judges("google") and jr.user == judge_user(rec, "A")
