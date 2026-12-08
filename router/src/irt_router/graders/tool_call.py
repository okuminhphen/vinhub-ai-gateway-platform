"""Chấm tool_call: lời gọi hàm của model so với lời gọi chuẩn của nguồn.

Hai nhánh theo grading_metadata.format:
  - "bfcl"  -> `grade_bfcl` (AST checker kiểu Berkeley Function-Calling Leaderboard; port từ scripts/gateway/bfcl_grader.py)
  - còn lại -> `grade_tool` (port từ scripts/irt/graders.py): so dạng chuẩn (canonical_calls) có alias tham số, replay_steps,
                phụ thuộc $var_N, quyết định không gọi tool (no_call: cannot_answer / request_for_info).

Câu trả lời nhận các dạng: JSON lời gọi [{"name","arguments"}], {"tool_calls":[...]} (OpenAI), dạng native_tool_v1
({"format":"native_tool_v1","tool_calls":[...],"text":"...","steps":[...]}), và (BFCL) cú pháp gọi hàm Python f(a="x").
"""
from __future__ import annotations

import ast
import copy
import json
import re
import unicodedata
from collections import Counter
from decimal import InvalidOperation

from .base import alias_variants, norm, obj, strip_schema_unit, val

NATIVE = "native_tool_v1"
ASK = re.compile(r"\?|vui lòng|cho (?:tôi|mình|em) biết|cung cấp|xác nhận|please|provide|specify|let me know", re.I)
_CALL_ERRORS = (ValueError, TypeError, KeyError, InvalidOperation)


# ---------------------------------------------------------------- đọc lời gọi
def parse_calls(response) -> list[dict]:
    """Danh sách lời gọi [{name, arguments, label?}] từ JSON; không phải danh sách lời gọi -> ValueError."""
    x = obj(response)
    if isinstance(x, dict) and "tool_calls" in x:
        x = x["tool_calls"]
    if isinstance(x, dict) and ("name" in x or "function" in x):
        x = [x]
    if not isinstance(x, list):
        raise ValueError("không phải danh sách lời gọi")
    result = []
    for c in x:
        if not isinstance(c, dict):
            raise ValueError("lời gọi không hợp lệ")
        if "function" in c:
            c = c["function"]
        args = c.get("arguments", c.get("parameters", {}))
        if isinstance(args, str):
            args = json.loads(args)
        if not isinstance(args, dict) or not isinstance(c.get("name"), str):
            raise ValueError("lời gọi không hợp lệ")
        result.append(dict(name=c["name"], arguments=args, **({"label": c["label"]} if c.get("label") else {})))
    return result


def _fn(t):
    """Định nghĩa tool ở dạng OpenAI {"type":"function","function":{...}} hoặc dạng trần {name,...}."""
    return t.get("function", t) if isinstance(t, dict) else t


def _defs(tools) -> dict:
    return {_fn(t)["name"]: _fn(t) for t in tools or []}


def native_response(calls, text: str = "", steps=None) -> str:
    """Dạng chuỗi hóa của một lượt gọi tool native: calls từ trường `tool_calls` của API, cộng phần chữ."""
    d = {"format": NATIVE, "tool_calls": calls or [], "text": text or ""}
    if steps is not None:
        d["steps"] = steps
    return json.dumps(d, ensure_ascii=False)


def as_native(response):
    """Dict native_tool_v1 nếu câu trả lời ở dạng đó, ngược lại None."""
    if isinstance(response, dict):
        x = response
    else:
        try:
            x = obj(response)
        except (ValueError, TypeError):
            return None
    return x if isinstance(x, dict) and x.get("format") == NATIVE else None


# ---------------------------------------------------------------- khớp mềm cho replay_steps
_SOFT_STOP = frozenset({
    "the", "of", "in", "at", "a", "an", "hotel", "hotels", "airport", "airports",
    "international", "city", "station", "downtown", "center", "centre", "area", "de", "la",
})


def _soft_words(s) -> set[str]:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.replace("đ", "d").replace("Đ", "D")
    s = re.sub(r"[^\w\s]|_", " ", s.casefold())
    return {w for w in s.split() if w and w not in _SOFT_STOP}


def _is_free_text(s, prop_schema=None) -> bool:
    """Chuỗi văn bản tự do của nguồn (chỉ dùng cho khớp mềm replay_steps):
    không phải ngày/giờ, số, enum, hay id/token/mã liền không khoảng trắng."""
    if not isinstance(s, str):
        return False
    if isinstance(prop_schema, dict) and "enum" in prop_schema:
        return False
    t = s.strip()
    if not t:
        return False
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?", t):
        return False
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", t):
        return False
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", t):
        return False
    if re.fullmatch(r"\d+(?:,\d+)+", t):
        return False
    if not any(ch.isspace() for ch in t):
        if re.search(r"[\d_./+=:]", t):
            return False
        if len(t) >= 2 and t.isupper():
            return False
        if "-" in t and t.islower():
            return False
        for part in re.split(r"[,-]", t):
            if any(ch.isupper() for ch in part[1:]) and any(ch.islower() for ch in part):
                return False
    return True


def _canonical_single_args(call, defs):
    if not isinstance(call, dict) or call.get("name") not in defs:
        raise ValueError("hàm không có trong danh sách tool")
    raw_args = call.get("arguments", {})
    if not isinstance(raw_args, dict):
        raise ValueError("arguments không hợp lệ")
    p = defs[call["name"]].get("parameters") or {}
    props = p.get("properties", p)
    if not isinstance(props, dict):
        raise ValueError("schema tham số không hợp lệ")
    args = dict(raw_args)
    for k, v in props.items():
        if isinstance(v, dict) and "default" in v and k not in p.get("required", []):
            args.setdefault(k, v["default"])
    if not set(p.get("required", [])) <= set(args):
        raise ValueError("thiếu tham số bắt buộc")
    if any(k not in props for k in args):
        raise ValueError("tham số lạ")

    def expand(v, desc=None):
        if isinstance(v, str) and desc:
            v = strip_schema_unit(v, desc)
        if isinstance(v, dict):
            return ("dict", tuple(sorted((k, expand(x)) for k, x in v.items())))
        if isinstance(v, list):
            return ("list", tuple(expand(x) for x in v))
        return val(v)

    canon = {k: expand(v, props[k].get("description") if isinstance(props.get(k), dict) else None) for k, v in args.items()}
    return call["name"], props, args, canon


def replay_call_equiv(pred_call, gold_call, tools, question: str = "") -> bool:
    """Hai lời gọi tương đương cho replay_steps: cùng tên tool, cùng tập khóa tham số,
    và từng tham số bằng nhau theo canonical hoặc (với chuỗi văn bản tự do của nguồn):
    (a) lõi nguồn (trước dấu phẩy đầu) ⊆ từ của pred; (b) mọi từ thừa của pred không có trong nguồn đều có trong đề bài."""
    try:
        defs = _defs(tools)
        pn, props, p_raw, p_can = _canonical_single_args(pred_call, defs)
        gn, _, g_raw, g_can = _canonical_single_args(gold_call, defs)
    except _CALL_ERRORS:
        return False
    if pn != gn or set(p_can) != set(g_can):
        return False
    wq = None
    for k in g_can:
        if p_can[k] == g_can[k]:
            continue
        if isinstance(p_raw[k], str) and isinstance(g_raw[k], str) and _is_free_text(g_raw[k], props.get(k)):
            wp, wg = _soft_words(p_raw[k]), _soft_words(g_raw[k])
            core = _soft_words(g_raw[k].split(",", 1)[0]) or wg
            if wq is None:
                wq = _soft_words(question) if question else set()
            if core and wp and core <= wp and (wp - wg) <= wq:
                continue
        return False
    return True


def _bipartite(preds, golds, ok) -> bool:
    """Có ghép 1-1 toàn bộ preds vào golds theo quan hệ ok(p, g)? (Kuhn / DFS)."""
    adj = [[j for j, g in enumerate(golds) if ok(p, g)] for p in preds]
    match = [-1] * len(golds)

    def dfs(u, seen):
        for v in adj[u]:
            if not seen[v]:
                seen[v] = True
                if match[v] == -1 or dfs(match[v], seen):
                    match[v] = u
                    return True
        return False

    return all(dfs(i, [False] * len(golds)) for i in range(len(preds)))


def _replay_step_match(pred_batch, gold_batch, tools, question: str = "") -> bool:
    """Khớp 1-1 giữa hai lô lời gọi cùng bước replay_steps bằng replay_call_equiv."""
    if len(pred_batch) != len(gold_batch):
        return False
    if not pred_batch:
        return True
    if any(not any(replay_call_equiv(p, g, tools, question) for g in gold_batch) for p in pred_batch):
        return False
    return _bipartite(pred_batch, gold_batch, lambda p, g: replay_call_equiv(p, g, tools, question))


def replay_match(call, remaining, tools, question: str = ""):
    """Chỉ số lời gọi nguồn trong `remaining` tương đương `call` (canonical trước, rồi khớp mềm), không có -> None.
    Dùng cho replay ngoại tuyến."""
    try:
        p = parse_calls([call])[0]
        c = canonical_calls([p], tools)
    except _CALL_ERRORS:
        return None
    for j, g in enumerate(remaining):
        try:
            if canonical_calls([dict(name=g["name"], arguments=g.get("arguments", {}))], tools) == c:
                return j
        except _CALL_ERRORS:
            continue
    for j, g in enumerate(remaining):
        try:
            if replay_call_equiv(p, dict(name=g["name"], arguments=g.get("arguments", {})), tools, question):
                return j
        except _CALL_ERRORS:
            continue
    return None


# ---------------------------------------------------------------- dạng chuẩn
def canonical_calls(calls, tools) -> Counter:
    """Túi (Counter) các lời gọi ở dạng chuẩn: điền mặc định, kiểm bắt buộc / tham số lạ, chuẩn hóa giá trị,
    giải tham chiếu $var_N.<trường>$ sang lời gọi có nhãn tương ứng."""
    defs = _defs(tools)
    labels = {c.get("label"): c for c in calls if c.get("label")}
    cache = {}
    active = set()

    def canonical(c):
        ck = id(c)
        if ck in cache:
            return cache[ck]
        if ck in active:
            raise ValueError("tham chiếu vòng giữa các lời gọi")
        active.add(ck)
        if c["name"] not in defs:
            raise ValueError("hàm không có trong danh sách tool")
        p = defs[c["name"]].get("parameters") or {}
        props = p.get("properties", p)
        if not isinstance(props, dict):
            raise ValueError("schema tham số không hợp lệ")
        args = dict(c["arguments"])
        for k, v in props.items():
            if isinstance(v, dict) and "default" in v and k not in p.get("required", []):
                args.setdefault(k, v["default"])
        if not set(p.get("required", [])) <= set(args):
            raise ValueError("thiếu tham số bắt buộc")
        if any(k not in props for k in args):
            raise ValueError("tham số lạ")

        def expand(v, desc=None):
            if isinstance(v, str):
                m = re.fullmatch(r"(\$var_\d+)\.([^$]+)\$", v)
                if m:
                    if m[1] not in labels:
                        raise ValueError("tham chiếu tới lời gọi không tồn tại")
                    return ("ref", canonical(labels[m[1]]), m[2])
                if desc:
                    v = strip_schema_unit(v, desc)
            if isinstance(v, dict):
                return ("dict", tuple(sorted((k, expand(x)) for k, x in v.items())))
            if isinstance(v, list):
                return ("list", tuple(expand(x) for x in v))
            return val(v)

        result = (
            c["name"],
            tuple(sorted((k, expand(v, props[k].get("description") if isinstance(props.get(k), dict) else None))
                         for k, v in args.items())),
        )
        active.remove(ck)
        cache[ck] = result
        return result

    return Counter(canonical(c) for c in calls)


def _tool_alias_variants(gold, meta):
    """arg_aliases: {"<chỉ số lời gọi vàng>.<tham số>[.<...>]": [vàng, tương đương...]}."""
    return alias_variants(gold, meta.get("arg_aliases"), lambda p: [p[0], "arguments", *p[1:]])


def _replay_variants(meta):
    steps = [s["calls"] for s in meta["replay_steps"]]
    if not meta.get("arg_aliases"):
        return [steps]
    flat = [c for s in steps for c in s]
    out = []
    for v in _tool_alias_variants(flat, meta):
        it = iter(v)
        out.append([[next(it) for _ in s] for s in steps])
    return out


def _compare_calls(pred, rec, meta) -> bool:
    gold = meta["calls"] if "calls" in meta else parse_calls(rec["answer"])
    if meta.get("argument_alternatives"):
        pred = copy.deepcopy(pred)
        for alt in meta["argument_alternatives"]:
            i, *path = alt["path"]
            matches = [c for c in pred if c["name"] == gold[i]["name"]]
            if len(matches) != 1:
                return False
            pp, gg = matches[0], gold[i]
            try:
                for part in path[:-1]:
                    pp = pp[part]
                    gg = gg[part]
                leaf = path[-1]
                if val(pp[leaf]) in [val(x) for x in alt["values"]]:
                    pp[leaf] = gg[leaf]
            except (KeyError, IndexError, TypeError):
                return False
    p = canonical_calls(pred, rec["tools"])
    return any(p == canonical_calls(g, rec["tools"]) for g in _tool_alias_variants(gold, meta))


# ---------------------------------------------------------------- native / no_call
def grade_native_tool(nat, rec, meta) -> bool:
    """Gọi hàm native: lời gọi chỉ lấy từ trường tool_calls của API (JSON trong phần chữ không tính là lời gọi)."""
    calls = parse_calls(nat.get("tool_calls") or [])
    text = str(nat.get("text") or "")
    if rec["subtype"] == "no_call":
        if calls or not text.strip():
            return False  # lượt rỗng không phải một quyết định
        if meta.get("decision_type") == "request_for_info":
            return bool(ASK.search(text))
        return True
    if meta.get("replay_steps"):
        steps = nat.get("steps")
        if not isinstance(steps, list) or len(steps) != len(meta["replay_steps"]):
            return False
        q = rec.get("question", "")
        return any(
            all(_replay_step_match(parse_calls(b), s, rec["tools"], q) for b, s in zip(steps, v))
            for v in _replay_variants(meta)
        )
    if not calls:
        return False
    return _compare_calls(calls, rec, meta)


def _rfi_text(v) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, (list, tuple)):
        return " ".join(_rfi_text(x) for x in v)
    if isinstance(v, dict):
        return " ".join(f"{k} {_rfi_text(x)}" for k, x in v.items())
    return "" if v is None else str(v)


def _text_no_call(response):
    """Câu trả lời chữ không gọi tool -> ('empty'|'ask'|'text', text); None nếu gọi tool hoặc không phải quyết định.
    [] / {"tool_calls": []} = tường minh 'không có tool'; {"request_for_info": X} = câu hỏi tường minh (X không rỗng);
    văn xuôi không có JSON kiểu lời gọi = chữ thường, như trường `text` của API."""
    try:
        x = obj(response)
    except (ValueError, TypeError):
        s = str(response or "")
        if re.search(r'"name"\s*:|"function"\s*:|"tool_calls"\s*:|"request_for_info"\s*:', s):
            return None
        return ("text", s)
    if isinstance(x, list):
        return ("empty", "") if not x else None
    if isinstance(x, dict):
        if set(x) == {"request_for_info"}:
            return ("ask", _rfi_text(x["request_for_info"]))
        if "tool_calls" in x and not x["tool_calls"] and "steps" not in x:
            t = " ".join(str(x[k]) for k in ("text", "content", "message") if isinstance(x.get(k), str))
            return ("text", t) if t.strip() else ("empty", "")
    return None


def grade_chat_no_call(response, rec, meta) -> bool:
    """Vàng = 'không gọi tool'. Cùng luật với nhánh no_call của grade_native_tool:
    gọi tool nào cũng trượt; quyết định không rỗng thì đạt; vàng request_for_info còn cần một câu hỏi thật."""
    d = _text_no_call(response)
    if d is None:
        return False  # một lời gọi (hoặc đối tượng không phải quyết định)
    kind, text = d
    rfi = meta.get("decision_type") == "request_for_info"
    if kind == "empty":
        return not rfi  # [] tường minh = 'không có tool phù hợp', nhưng không hỏi gì
    if not text.strip():
        return False  # câu hỏi rỗng / lượt rỗng không phải quyết định
    if kind == "ask":
        return True  # {"request_for_info": ...} tự nó là câu hỏi
    return bool(ASK.search(text)) if rfi else True


def grade_tool(response, rec, meta) -> bool:
    """Nhánh không phải BFCL (port nguyên từ scripts/irt/graders.grade_tool)."""
    nat = as_native(response)
    if nat is not None:
        try:
            return grade_native_tool(nat, rec, meta)
        except _CALL_ERRORS:
            return False
    if rec["subtype"] == "no_call":
        try:
            return grade_chat_no_call(response, rec, meta)
        except _CALL_ERRORS:
            return False
    try:
        if meta.get("replay_steps"):
            pred = obj(response)
            if isinstance(pred, dict):
                pred = pred.get("steps")
            if not isinstance(pred, list):
                return False
            # Bản ghi phẳng đầy đủ được chia lô theo các lô lời gọi của nguồn.
            if pred and isinstance(pred[0], dict) and "name" in pred[0]:
                batches = []
                start = 0
                for step in meta["replay_steps"]:
                    n = len(step["calls"])
                    batches.append(pred[start:start + n])
                    start += n
                if start != len(pred):
                    return False
                pred = batches
            if len(pred) != len(meta["replay_steps"]):
                return False
            q = rec.get("question", "")
            return any(
                all(_replay_step_match(parse_calls(batch), step, rec["tools"], q) for batch, step in zip(pred, v))
                for v in _replay_variants(meta)
            )
        pred = parse_calls(response)
        return _compare_calls(pred, rec, meta)
    except _CALL_ERRORS:
        return False


# ---------------------------------------------------------------- nhánh BFCL
_STD = re.compile(r"[ ,./\-_*^]")


def std(s: str) -> str:
    """Chuẩn hóa chuỗi kiểu BFCL: bỏ khoảng trắng và , . / - _ * ^, chữ thường, ' -> "."""
    return _STD.sub("", s).lower().replace("'", '"')


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _type_ok(v, schema) -> bool:
    t = (schema or {}).get("type")
    if t is None:
        return True
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return _is_num(v)
    if t == "boolean":
        return isinstance(v, bool)
    if t == "string":
        return isinstance(v, str)
    if t == "array":
        return isinstance(v, list)
    if t == "object":
        return isinstance(v, dict)
    return True


def _bfcl_match(v, cand, schema=None) -> bool:
    """v khớp MỘT giá trị chấp nhận cand (cand không phải danh sách phương án, trừ khi là giá trị mảng)."""
    if isinstance(cand, dict):
        if not isinstance(v, dict):
            return False
        props = (schema or {}).get("properties") or {}
        if any(k not in cand for k in v):
            return False
        for k, alts in cand.items():
            alts = alts if isinstance(alts, list) else [alts]
            if k not in v:
                if "" not in alts:
                    return False
                continue
            if not any(_bfcl_match(v[k], a, props.get(k)) for a in alts if a != ""):
                return False
        return True
    if isinstance(cand, list):
        if not isinstance(v, list) or len(v) != len(cand):
            return False
        item = (schema or {}).get("items")
        return all(_bfcl_match(a, b, item) for a, b in zip(v, cand))
    if isinstance(cand, bool):
        return isinstance(v, bool) and v == cand
    if _is_num(cand):
        return _is_num(v) and abs(float(v) - float(cand)) <= 1e-9 * max(1.0, abs(float(cand)))
    if isinstance(cand, str):
        return isinstance(v, str) and std(v) == std(cand)
    if cand is None:
        return v is None
    return False


def _bfcl_call_ok(pred, gold_name, gold_args, defs) -> bool:
    if pred["name"] != gold_name or gold_name not in defs:
        return False
    params = defs[gold_name].get("parameters") or {}
    props = params.get("properties") or {}
    args = pred["arguments"]
    if any(k not in props or k not in gold_args for k in args):
        return False
    if any(k not in args for k in params.get("required") or []):
        return False
    for k, alts in gold_args.items():
        alts = alts if isinstance(alts, list) else [alts]
        if k not in args:
            if "" not in alts:
                return False
            continue
        v = args[k]
        if v is None and None in alts:
            continue  # nguồn cho phép null (= dùng mặc định)
        if isinstance(v, str) and any(isinstance(x, str) and x != "" and std(x) == std(v) for x in alts) \
                and not _type_ok(v, props.get(k)):
            continue  # giá trị chữ nguồn liệt kê sẵn (vd "dontcare" cho boolean)
        if not _type_ok(v, props.get(k)):
            return False
        if not any(_bfcl_match(v, x, props.get(k)) for x in alts if x != ""):
            return False
    return True


def parse_python_calls(response):
    """Cú pháp gọi hàm Python (dạng gốc của BFCL): `f(a="x")` hoặc `[f(a=1), g(b=2)]`, có thể nằm trong khối ```.
    Chỉ nhận đối số có tên và giá trị hằng; khác đi -> None."""
    s = str(response or "").strip()
    m = re.fullmatch(r"```[a-zA-Z]*\s*(.*?)\s*```", s, re.S)
    if m:
        s = m.group(1).strip()
    try:
        node = ast.parse(s, mode="eval").body
        items = node.elts if isinstance(node, (ast.List, ast.Tuple)) else [node]
    except (SyntaxError, ValueError):
        try:  # nhiều lời gọi, mỗi lời gọi một dòng
            body = ast.parse(s, mode="exec").body
        except (SyntaxError, ValueError):
            return None
        if not body or not all(isinstance(b, ast.Expr) for b in body):
            return None
        items = [b.value for b in body]
    out = []
    for c in items:
        if not isinstance(c, ast.Call) or c.args:
            return None
        try:
            out.append({"name": ast.unparse(c.func),
                        "arguments": {k.arg: ast.literal_eval(k.value) for k in c.keywords if k.arg}})
        except (ValueError, TypeError, SyntaxError):
            return None
    return out or None


def extract_calls(response):
    """-> (calls | None, text). calls=None nghĩa là câu trả lời không phải lời gọi tool."""
    nat = as_native(response)
    if nat is not None:
        return (parse_calls(nat.get("tool_calls") or []) or None), str(nat.get("text") or "")
    try:
        return parse_calls(response), ""
    except (ValueError, TypeError, KeyError, AttributeError):
        py = parse_python_calls(response)
        if py:
            return py, ""
        return None, str(response or "")


def grade_bfcl(response, rec, meta) -> bool:
    """Luật BFCL: số lời gọi bằng số chuẩn, ghép 1-1 không kể thứ tự; tên đúng, đủ bắt buộc, không tham số lạ,
    đúng kiểu schema, chuỗi so sau std(). decision_type = no_call: không gọi tool và có trả lời bằng chữ."""
    defs = _defs(rec.get("tools"))
    if meta.get("decision_type") == "no_call":
        try:
            calls, text = extract_calls(response)
        except (ValueError, TypeError, KeyError):
            return False
        if calls:
            return False
        s = str(response or "").strip()
        if not s:
            return False
        if as_native(response) is not None:  # native_tool_v1 với tool_calls rỗng: luôn có khóa "tool_calls"
            return bool(text.strip())
        if calls is None and re.search(r'"name"\s*:|"function"\s*:|"tool_calls"\s*:', s):
            return False  # JSON lời gọi hỏng vẫn là ý định gọi tool
        return True
    try:
        calls, _ = extract_calls(response)
    except (ValueError, TypeError, KeyError):
        return False
    if not calls:
        return False
    golds = [(n, a) for c in meta["calls"] for n, a in c.items()]
    if len(calls) != len(golds):
        return False
    return _bipartite(calls, golds, lambda p, g: _bfcl_call_ok(p, g[0], g[1], defs))


# ---------------------------------------------------------------- điểm vào
def grade_tool_call(response, rec: dict, meta: dict) -> tuple[bool, dict]:
    """Phân nhánh bfcl / không bfcl. Câu trả lời rỗng -> False."""
    if not str(response or "").strip():
        return False, {"why": "câu trả lời rỗng"}
    if meta.get("format") == "bfcl":
        return grade_bfcl(response, rec, meta), {"branch": "bfcl"}
    return grade_tool(response, rec, meta), {"branch": "canonical"}
