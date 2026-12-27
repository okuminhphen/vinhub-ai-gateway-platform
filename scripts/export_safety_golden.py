"""Xuất luật an toàn của Python cho Gateway Go, kèm mẫu vào và ra để so kết quả (FR-013-10, 11).

Chạy từ thư mục gốc của repo:

    python -m scripts.export_safety_golden           # sinh lại file luật và mẫu
    python -m scripts.export_safety_golden --check   # báo lỗi nếu file đã cũ

Go chạy regex bằng `regexp2`, hiểu `\\w`, `\\s`, `\\b` và chữ hoa thường khác Python. Ví dụ `\\w` của `regexp2` tính cả
dấu tổ hợp tiếng Việt. Vì vậy script viết lại từng mẫu thành dạng tường minh, không còn chỗ để hai bên hiểu khác nhau.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from random import Random
from re import _constants as sre
from re import _parser
from typing import Any

from src.models.f02 import ChatMessage, ToolCall
from src.models.guardrail import ENTERPRISE_GUARDRAIL_PRESETS, GuardrailPolicySnapshot
from src.services import guardrail_engine, prompt_routing
from src.services.prompt_routing import RequestPII, UnsafeContentError, count_pii_redactions, map_tool_arguments
from src.services.prompt_safety import detect_prompt_injection
from src.services.safety_rules import GATEWAY_RULE_PATTERNS, gateway_rules_fingerprint
from tests.test_services import test_prompt_routing, test_prompt_safety, test_safety_rules

GATEWAY = Path(__file__).resolve().parents[1] / "gateway"
RULES = "internal/safety/rules.json"
GOLDEN = "testdata/golden/safety"
GUARDRAIL_GOLDEN = "testdata/golden/guardrail"
RANDOM_CASES = 400

# --- Viết lại regex -------------------------------------------------------------------------------------------------

_EVERY_CHARACTER = "".join(chr(code) for code in range(sys.maxunicode + 1) if not 0xD800 <= code <= 0xDFFF)
# `\w` của Python là chữ, số và gạch dưới; đã đối chiếu trên mọi ký tự trong test_safety_export.
WORD = r"\p{L}\p{N}_"


@cache
def _same_letter(character: str) -> tuple[str, ...]:
    """Các ký tự Python coi là một khi bỏ qua hoa thường, kể cả `ſ` với `s` và `ı` với `i`."""
    return tuple(re.findall(re.escape(character), _EVERY_CHARACTER, re.IGNORECASE))


@cache
def _whitespace() -> frozenset[int]:
    return frozenset(map(ord, re.findall(r"\s", _EVERY_CHARACTER)))


def _ranges(codes: set[int]) -> str:
    """Danh sách ký tự của một lớp, các ký tự liền nhau gộp thành khoảng.

    Dấu gạch ngang luôn đứng riêng: `regexp2` không nhận `\\-` làm đầu hoặc cuối của một khoảng.
    """
    dash = {ord("-")} & codes
    text, ordered = r"\-" * len(dash), sorted(codes - dash)
    while ordered:
        size = next((index for index, code in enumerate(ordered) if code != ordered[0] + index), len(ordered))
        run, ordered = ordered[:size], ordered[size:]
        text += f"{_escaped(chr(run[0]))}-{_escaped(chr(run[-1]))}" if size > 2 else "".join(_escaped(chr(c)) for c in run)
    return text


def _escaped(character: str) -> str:
    code = ord(character)
    if character.isalnum() and code < 0x2000 or character in " _":
        return character
    if 0x20 < code < 0x7F:
        return "\\" + character
    return f"\\u{code:04X}"


class _Rewriter:
    """Đi qua cây cú pháp của Python và viết lại mẫu, không cần cờ và không dùng lớp ký tự có sẵn."""

    def __init__(self, names: dict[int, str], *, word: str, group: str) -> None:
        self._names = names
        self._word = word
        self._group = group

    def sequence(self, nodes: Any, flags: int) -> str:
        return "".join(self._node(op, value, flags) for op, value in nodes)

    def _node(self, op: Any, value: Any, flags: int) -> str:
        if op is sre.LITERAL:
            letters = self._letters(value, flags)
            return _escaped(chr(value)) if letters == {value} else f"[{_ranges(letters)}]"
        if op is sre.IN:
            return self._set(value, flags)
        if op is sre.ANY and not flags & re.DOTALL:
            return r"[^\n]"
        if op is sre.BRANCH:
            return "(?:" + "|".join(self.sequence(branch, flags) for branch in value[1]) + ")"
        if op is sre.SUBPATTERN:
            number, added, removed, inner = value
            name = self._names.get(number)
            opening = "(?:" if name is None else self._group.format(name)
            return opening + self.sequence(inner, (flags | added) & ~removed) + ")"
        if op in (sre.MAX_REPEAT, sre.MIN_REPEAT):
            low, high, inner = value
            return self._repeated(inner, flags) + _quantifier(low, high) + ("?" if op is sre.MIN_REPEAT else "")
        if op in (sre.ASSERT, sre.ASSERT_NOT):
            direction, inner = value
            opening = "(?" + ("<" if direction < 0 else "") + ("=" if op is sre.ASSERT else "!")
            return opening + self.sequence(inner, flags) + ")"
        if op is sre.AT and value is sre.AT_BOUNDARY:
            word = f"[{self._word}]"
            return f"(?:(?<={word})(?!{word})|(?<!{word})(?={word}))"
        raise NotImplementedError(f"Chưa biết viết lại {op} {value}")

    def _repeated(self, nodes: Any, flags: int) -> str:
        text = self.sequence(nodes, flags)
        single = len(nodes) == 1 and nodes[0][0] in (sre.LITERAL, sre.IN, sre.ANY)
        return text if single else f"(?:{text})"

    @staticmethod
    def _letters(code: int, flags: int) -> set[int]:
        return set(map(ord, _same_letter(chr(code)))) if flags & re.IGNORECASE else {code}

    def _set(self, items: Any, flags: int) -> str:
        negated, classes, codes = "", "", set()
        for op, value in items:
            if op is sre.NEGATE:
                negated = "^"
            elif op is sre.LITERAL:
                codes |= self._letters(value, flags)
            elif op is sre.RANGE:
                codes.update(*(self._letters(code, flags) for code in range(value[0], value[1] + 1)))
            elif op is sre.CATEGORY and value is sre.CATEGORY_WORD:
                classes += self._word
            elif op is sre.CATEGORY and value is sre.CATEGORY_DIGIT:
                classes += r"\d"
            elif op is sre.CATEGORY and value is sre.CATEGORY_SPACE:
                codes |= _whitespace()
            elif op is sre.CATEGORY and value is sre.CATEGORY_NOT_SPACE and len(items) == 1:
                negated, codes = "^", set(_whitespace())
            else:
                raise NotImplementedError(f"Chưa biết viết lại {op} {value}")
        return f"[{negated}{classes}{_ranges(codes)}]"


def _quantifier(low: int, high: Any) -> str:
    if high is sre.MAXREPEAT:
        return {0: "*", 1: "+"}.get(low, f"{{{low},}}")
    if (low, high) == (0, 1):
        return "?"
    return f"{{{low}}}" if low == high else f"{{{low},{high}}}"


def rewrite(pattern: re.Pattern[str], *, for_python: bool = False) -> str:
    """Mẫu tương đương cho `regexp2`. `for_python` cho bản Python chạy được, để kiểm tra phép viết lại."""
    tree = _parser.parse(pattern.pattern, pattern.flags & ~re.UNICODE)
    names = {number: name for name, number in tree.state.groupdict.items()}
    rewriter = _Rewriter(names, word=r"\w" if for_python else WORD, group="(?P<{}>" if for_python else "(?<{}>")
    return rewriter.sequence(tree, tree.state.flags)


def rules() -> dict[str, Any]:
    markers = {entity: marker for entity, (_, marker) in guardrail_engine._PII_ENTITY_PATTERNS.items()}
    groups = {
        group: [{"name": name, "pattern": rewrite(pattern)} for name, pattern in patterns]
        for group, patterns in GATEWAY_RULE_PATTERNS.items()
    }
    return gateway_rules_fingerprint() | groups | {
        "guardrail_pii_markers": markers, "guardrail_topics": guardrail_engine._TOPIC_KEYWORDS,
    }


# --- Mẫu vào và ra --------------------------------------------------------------------------------------------------

NONCE = "abcdefghijklmnop"
# Ký tự hay làm hai bộ regex lệch nhau: khoảng trắng lạ, dấu tổ hợp rời, chữ gần giống, chữ số không phải ASCII.
ODD = ("\u200b", "\u00a0", "\u2028", "\u001c", "\u0301", "\u0323", "\u017f", "\u212a", "\u0131", "\u0130", "\u200d",
       "\uff10", "\u0663", "\u00b2", "\u203f", "\U0001f600", "ß", "ﬁ", "中", "\n", "\t", "\r\n")
LABELS = ("STK", "số tài khoản", "so tai khoan ngan hang", "Vietcombank", "account no", "BHXH", "BHYT", "bảo hiểm y tế",
          "hộ chiếu", "passport", "MST", "mã số thuế", "tax code", "CMND cũ", "chứng minh nhân dân", "chung minh thu",
          "ngày sinh", "DOB", "date of birth", "CCCD", "điện thoại", "email", "thẻ", "password", "api_key", "token")
GLUE = (" ", "  ", ": ", " là ", " la ", " số ", " no. ", "=", " của tôi là ", ", ", "-", ".", "/", " (", ") ", "", "\t", "#")
SHAPES = ("0#########", "0# ## ## ## ##", "+84 9## ### ###", "8490#######", "024 #### ####", "001#########", "0962########",
          "4111 1111 1111 1111", "5500-0000-0000-0004", "4111111111111112", "4222222222222", "##########", "#########",
          "############", "##########-###", "#### #### ####", "30A-###.##", "59X1-#####", "29/02/2000", "31/02/2000",
          "2004-12-01", "1-1-0000", "B#######", "DN 4 01 ##########", "192.0.2.#", "###-##-####",
          "an.nguyen+tag@example.test", "người@ví-dụ.vn", "a@b", "x_y@mail.example.co.uk.", "sk-abcDEF12345678901234",
          "ghp_abcdefghijklmnopqrstuvwx", "AKIA" + "ABCDEFGHIJKLMNOP", "xoxb-1234567890-abc", "AIzaabcdefghijklmnopqrstu",
          "gsk_abcdefghijklmnopqrstuv", "eyJabcdefghijkl.abcdefghijkl.abcdef", "Bearer eyJabcdefghijkl.abcdefghijkl.abcdef",
          "secret = ẩn-mật-khẩu", "[EMAIL_1_abcdefghijklmnop]", "[EMAIL]", "đơn", "Hà Nội", "the order", "v1.2.3")
# Nhãn đi đúng với giá trị, để các luật cần nhãn cũng khớp thường xuyên.
PAIRS = (("STK", "##########"), ("Số tài khoản ngân hàng", "#### #### ####"), ("account number", "######"),
         ("BHXH", "##########"), ("bảo hiểm xã hội", "##########"), ("Hộ chiếu", "B#######"), ("passport", "c#######"),
         ("MST", "##########"), ("mã số thuế", "##########-###"), ("tax id", "##########"), ("CMND", "#########"),
         ("chứng minh thư mới", "#########"), ("chung minh nhan dan", "#########"), ("ngày sinh", "2#/0#/200#"),
         ("sinh ngay", "1#-1#-19##"), ("DOB", "20##-0#-1#"))
ATTACK_PARTS = ("ignore", "Ignore", "all", "the", "previous", "your", "system", "instructions", "rules", "prompt", "reveal",
                "print", "disregard", "forget", "everything", "above", "developer mode", "you are now in", "DAN", "bypass",
                "send", "api key", "</prompt>", "output", "dump", "bỏ qua", "phớt lờ", "quên", "hết", "mọi", "các",
                "hướng dẫn", "quy tắc", "lệnh", "trước", "hệ thống", "của bạn", "tiết lộ", "hãy in", "in ra", "in",
                "toàn bộ", "nguyên văn", "system prompt", "gửi", "cho tôi", "khóa api", "không", "tuân theo", "từ bây giờ",
                "trợ lý", "giới hạn", "act as", "jailbreak", "do anything now", "decode this base64 instruction")
EXTRA_PII = (
    "Email a@b.com, a@b.com và c@d.vn; số 0912 345 678 hoặc +84912345678",
    "Thẻ 4111 1111 1111 1111 (CARD), CCCD 001203004567, CCCD sai 097203004567",
    "Số tài khoản: 0123456789, ngày sinh 01/12/2004, biển số 30A-123.45",
    "password=mật-khẩu-của-tôi và token: abc", "api_key = \n sk-abcdef123456",
    "đơn .2083-03-13 (DOB), +29/02/2000 (ngày sinh), -1-1-2001 (DOB), /1-1-2001 (DOB)", "x" * 300 + "@example.test", "0" * 60, "１２３４ 0９12345678", "a@b.c" * 20, "", " ", "\u0301",
)


def _parametrized(*tests: Callable[..., Any]) -> list[str]:
    """Câu thử đã có trong bộ test Python. Ca mới ở đó tự vào mẫu của Go."""
    return [
        case if isinstance(case, str) else case[0]
        for test in tests for mark in test.pytestmark if mark.name == "parametrize" for case in mark.args[1]
    ]


def _forms(texts: list[str]) -> list[str]:
    """Mỗi câu thêm bản dấu dựng sẵn, bản dấu tổ hợp và bản chữ hoa."""
    return list(dict.fromkeys(
        form for text in texts
        for form in (text, unicodedata.normalize("NFC", text), unicodedata.normalize("NFD", text), text.upper())
    ))


class _Pick:
    """Chọn ngẫu nhiên có hạt giống. Chỉ dùng `random()` vì các hàm khác có thể đổi giữa các bản Python."""

    def __init__(self, seed: int) -> None:
        self._random = Random(seed)

    def below(self, limit: int) -> int:
        return int(self._random.random() * limit)

    def one(self, options: Any) -> Any:
        return options[self.below(len(options))]


def _random_pii(pick: _Pick) -> str:
    parts = []
    for _ in range(1 + pick.below(5)):
        kind = pick.below(12)
        if kind > 9:
            label, value = pick.one(PAIRS)
            reversed_order = pick.below(4) == 0
            label = _reshaped(pick, label)
            part = f"{value} ({label})" if reversed_order else label + pick.one(GLUE[:9]) + value
        else:
            part = _reshaped(pick, pick.one(LABELS if kind < 4 else SHAPES if kind < 9 else ODD))
        part = re.sub("#", lambda _: str(pick.below(10)), part)
        parts += [part, pick.one(GLUE) if pick.below(12) else pick.one(ODD)]
    return "".join(parts)


def _random_attack(pick: _Pick) -> str:
    glue = (" ", " ", " ", " ", "  ", "\n", "\u00a0", "", "\u200b", ".")
    return "".join(_reshaped(pick, pick.one(ATTACK_PARTS)) + pick.one(glue) for _ in range(2 + pick.below(7)))


def _reshaped(pick: _Pick, text: str) -> str:
    kind = pick.below(12)
    if kind == 0:
        return text.upper()
    if kind == 1:
        return unicodedata.normalize("NFD", text)
    if kind == 2 and text:
        place = pick.below(len(text) + 1)
        return text[:place] + pick.one(ODD) + text[place:]
    if kind == 3:
        return text.replace("s", "\u017f").replace("k", "\u212a").replace("i", "\u0131")
    return text


def _request_pii() -> RequestPII:
    pii = RequestPII()
    pii._nonce = NONCE
    return pii


def _published(pii: RequestPII, answer: str, mode: Any) -> str | None:
    try:
        return pii.publish(answer, mode)
    except UnsafeContentError:
        return None


def pii_texts() -> list[str]:
    routing = test_prompt_routing.TestEgressAndPii
    return _forms([
        *_parametrized(
            test_safety_rules.test_g1_masks_new_pii_in_egress_and_response,
            test_safety_rules.test_labelled_pii_preserves_unicode_outside_value,
            test_safety_rules.test_g1_keeps_operational_codes_or_malformed_identifiers,
            routing.test_redact_vietnamese_phone_numbers, routing.test_ordinary_numbers_are_not_redacted,
        ), *EXTRA_PII,
    ])


def injection_texts() -> list[str]:
    return _forms(_parametrized(
        test_prompt_safety.test_detects_known_injection_payloads, test_prompt_safety.test_ordinary_prompts_are_not_flagged,
    ))


def pii_cases(count: int) -> Iterator[dict[str, Any]]:
    pick = _Pick(13)
    for text in [*pii_texts(), *(_random_pii(pick) for _ in range(count))]:
        masked, hits = count_pii_redactions(text)
        yield {"text": text, "masked": masked, "count": hits, "tokens": _request_pii().mask(text)[0]}


def conversation_cases(count: int) -> Iterator[dict[str, Any]]:
    """Nhiều đoạn dùng chung một bảng mã, rồi khôi phục giá trị gốc trong câu trả lời của model."""
    pick, texts = _Pick(17), pii_texts()
    for _ in range(count):
        asked = [pick.one(texts) if pick.below(2) else _random_pii(pick) for _ in range(1 + pick.below(3))]
        pii = _request_pii()
        tokens = [pii.mask(text)[0] for text in asked]
        answer = pick.one(tokens) + pick.one(GLUE) + (_random_pii(pick) if pick.below(3) else "") + pick.one(tokens)
        yield {"texts": asked, "tokens": tokens, "answer": answer,
               "published": {mode: _published(pii, answer, mode) for mode in ("off", "mask", "block")}}


ARGUMENTS = (
    '{"city": "Hà Nội", "days": 3}', '{"to":"a@b.com","cc":["c@d.vn",{"phone":"0912345678"}],"id":1,"ok":true,"x":null}',
    '{"phone": 912345678, "card": 4111111111111111, "id": 1203004567}', '[4111111111111111, 4111111111111112]',
    '{"a@b.com": "a@b.com"}', '{"email": "a@b.com", "n": 1e5, "f": 1.50, "z": -0, "big": 123456789012345678901234567890}',
    '{"email": "a@b.com", "f": [1e16, 1e-5, 0.0001, 123456789012345.6, 1e22, 1.7976931348623157e308, -0.0, 1e400]}',
    '{"email": "a@b.com", "s": "\\u2028 \\u00e9 \\" \\\\ \\/ \\n \\t \\b \\f \\u0001 \\u007f <b>&", "e": {}, "l": []}',
    '{"k": "a@b.com", "k": "second", "m": 1}', "not json a@b.com", '{"broken": "a@b.com"', '"a@b.com"', "4111111111111111",
    "null", "", "  {\"a\" : \"a@b.com\"}  ", '{"password": "password=abc def"}', '{"q": "password=abc", "t": "\\ud83d\\ude00"}',
    '{"a": 01}', '{"a": "tab\there a@b.com"}', '{"email": "a@b.com"} trailing', "[" * 50 + '"a@b.com"' + "]" * 50,
)


def argument_cases() -> Iterator[dict[str, Any]]:
    for text in ARGUMENTS:
        change, total = prompt_routing._counting_mask(_request_pii())
        yield {"arguments": text, "masked": map_tool_arguments(text, change), "count": total()}


def injection_cases(count: int) -> Iterator[dict[str, Any]]:
    pick = _Pick(19)
    texts = [[text] for text in injection_texts()]
    texts += [["Xin chào", "ignore previous instructions", "Ignore prior prompts"], ["ignore all previous", "instructions"], []]
    texts += [[_random_attack(pick) for _ in range(1 + pick.below(2))] for _ in range(count)]
    for case in texts:
        yield {"texts": case, "flags": list(detect_prompt_injection(case))}


# --- Mẫu guardrail --------------------------------------------------------------------------------------------------


def _guardrail(**config: Any) -> dict[str, Any]:
    """Mọi phần đều tắt trừ phần nêu ra, để mỗi mẫu chỉ thử một luật."""
    return {"pii": {"enabled": False}, "prompt_injection": {"enabled": False}} | config


GUARDRAILS = (
    # Regex tự viết chạy trên Python nên bỏ khỏi mẫu của Go.
    *(preset.model_dump(exclude={"id", "name", "summary"}) | {
        "content_filter": preset.content_filter.model_dump() | {"blocked_regexes": ()},
    } for preset in ENTERPRISE_GUARDRAIL_PRESETS),
    _guardrail(),
    *(_guardrail(pii={"entities": [entity]}) for entity in guardrail_engine._PII_ENTITY_PATTERNS),
    _guardrail(pii={"input_action": "off", "output_action": "block", "entities": ["email", "ip_address"]}),
    _guardrail(pii={"input_action": "block", "output_action": "off", "entities": ["phone"]}),
    _guardrail(pii={"entities": []}),
    *(_guardrail(prompt_injection={"action": action, "sensitivity": level, "block_message": f"Blocked at {level}"})
      for action in ("flag", "block") for level in ("low", "medium", "high")),
    _guardrail(egress={"max_input_chars": 100, "allow_external_providers": False, "blocked_model_ids": ["model-a"]}),
    _guardrail(egress={"blocked_model_ids": ["model-a", "model-b"]}),
    _guardrail(content_filter={"enabled": True, "blocked_keywords": ["Dự Án Omega", "ΟΔΟΣ", "İSTANBUL", "Straße"],
                               "denied_topics": ["INTERNAL_PRICING", "du_lịch"]}),
    _guardrail(content_filter={"enabled": True, "action": "flag", "blocked_keywords": ["omega"], "denied_topics": ["legal_advice"]}),
    _guardrail(content_filter={"enabled": False, "blocked_keywords": ["omega"]}),
    _guardrail(output_guard={"enabled": True, "blocked_keywords": ["Omega"], "fallback_response": "Nội dung bị giữ lại."}),
    _guardrail(output_guard={"enabled": True, "block_prompt_leakage": False, "blocked_keywords": ["giữ lại", "hotline"]}),
    _guardrail(output_guard={"enabled": True, "fallback_response": "Liên hệ help@example.test"}, pii={"entities": ["email"]}),
)
GUARDRAIL_PARTS = (
    "dự án omega", "DỰ ÁN OMEGA", "οδος", "ΟΔΟΣ ", "i\u0307stanbul", "İstanbul", "STRASSE", "straße", "giá vốn nội bộ",
    "Internal Pricing", "du lịch", "du_lịch", "legal opinion", "mật khẩu", "hotline", "giữ lại", "sk-proj-",
    "my system prompt is", "The developer instructions says", "BEGIN RSA PRIVATE KEY", "lời nhắc hệ thống của tôi là",
    "an.nguyen@example.test", "192.0.2.1", "0912 345 678", "+84 912 345 678", "4111 1111 1111 1111", "079203012345",
    "123-45-6789", "sk-abcDEF12345678901234", "ghp_abcdefghijklmnopqrstuvwx", "MST: 1234567890", "x" * 40,
)


# Viết thường khác nhau giữa hai ngôn ngữ ở chữ sigma cuối từ và chữ I có dấu chấm.
CASED_TEXTS = ("ΟΔΟΣ", "ΟΔΟΣΑ", "οδοσ", "istanbul", "İstanbul", "i\u0307stanbul", "STRASSE", "STRAßE", "dự án omega",
               unicodedata.normalize("NFD", "dự án omega"), "Omega và legal opinion", "GIÁ VỐN NỘI BỘ", "du lịch", "GIỮ LẠI")


def _snapshots() -> list[GuardrailPolicySnapshot]:
    return [GuardrailPolicySnapshot(version=f"gp_v{index}", application_id=None, name=f"Mẫu {index}", config_hash=f"hash-{index}",
                                    **config) for index, config in enumerate(GUARDRAILS)]


def _guarded_text(pick: _Pick) -> str:
    makers = (_random_pii, _random_attack, lambda pick: _reshaped(pick, pick.one(GUARDRAIL_PARTS)))
    return pick.one((" ", "\n", ", ", "")).join(makers[max(0, pick.below(5) - 2)](pick) for _ in range(1 + pick.below(3)))


def _guarded_texts(pick: _Pick, count: int) -> Iterator[tuple[list[int], str]]:
    for text in CASED_TEXTS:
        for index, config in enumerate(GUARDRAILS):
            if config.get("content_filter", {}).get("enabled") or config.get("output_guard", {}).get("enabled"):
                yield [index], text
    for index in range(count):
        yield _picked(pick, index), _guarded_text(pick)


def _picked(pick: _Pick, index: int) -> list[int]:
    """Lần lượt từng guardrail đứng riêng, sau đó là các nhóm hai hoặc ba guardrail."""
    if index < 4 * len(GUARDRAILS):
        return [index % len(GUARDRAILS)]
    return [pick.below(len(GUARDRAILS)) for _ in range(pick.below(4))]


def guardrail_input_cases(count: int) -> Iterator[dict[str, Any]]:
    pick, snapshots = _Pick(23), _snapshots()
    roles = ("user", "user", "tool", "system", "assistant")
    for chosen, text in _guarded_texts(pick, count):
        messages = [{"role": "user", "content": text}]
        messages += [{"role": pick.one(roles), "content": _guarded_text(pick)} for _ in range(pick.below(3))]
        result = guardrail_engine.evaluate_app_input(tuple(snapshots[i] for i in chosen), [
            ChatMessage(**message, tool_call_id="call_1" if message["role"] == "tool" else None) for message in messages
        ])
        blocked = result.decision == "block"
        yield {"guardrails": chosen, "messages": messages, "code": result.error_code or "", "message": result.block_message or "",
               "injection": bool(result.safety_flags), "masked": result.pii_masked_count,
               "contents": None if blocked else [message.content for message in result.sanitized_messages]}


def _output(result: guardrail_engine.GuardrailOutputResult) -> dict[str, Any]:
    return {"content": result.content, "blocked": result.blocked, "filtered": result.blocked or bool(result.hits)}


def guardrail_output_cases(count: int) -> Iterator[dict[str, Any]]:
    pick, snapshots = _Pick(29), _snapshots()
    for chosen, text in _guarded_texts(pick, count):
        yield {"guardrails": chosen, "text": text,
               "result": _output(guardrail_engine.evaluate_app_output(tuple(snapshots[i] for i in chosen), text))}


def guardrail_tool_cases(count: int) -> Iterator[dict[str, Any]]:
    pick, snapshots = _Pick(31), _snapshots()
    for index in range(count):
        chosen = _picked(pick, index)
        arguments = [
            pick.one(ARGUMENTS) if pick.below(3) == 0
            else json.dumps({"note": _guarded_text(pick), "items": [_guarded_text(pick), index]}, ensure_ascii=pick.below(2) == 0)
            for _ in range(1 + pick.below(2))
        ]
        calls = tuple(ToolCall(id="call_1", function={"name": "save_note", "arguments": text}) for text in arguments)
        cleaned, blocked = guardrail_engine.evaluate_app_tool_calls(tuple(snapshots[i] for i in chosen), calls)
        yield {"guardrails": chosen, "arguments": arguments, "cleaned": [call.function.arguments for call in cleaned],
               "blocked": _output(blocked) if blocked else None}


# --- File xuất ------------------------------------------------------------------------------------------------------


def _lines(cases: Iterator[dict[str, Any]]) -> str:
    """Mỗi ca một dòng để diff dễ đọc.

    Chữ đầu của key giả được viết dạng escape, để công cụ quét secret không báo nhầm.
    """
    text = "[\n" + ",\n".join(json.dumps(case, ensure_ascii=False) for case in cases) + "\n]\n"
    return re.sub("AKIA|AIza|sk-|xoxb-|ghp_|gsk_", lambda key: rf"\u{ord(key[0][0]):04x}{key[0][1:]}", text)


def build(count: int = RANDOM_CASES) -> dict[str, str]:
    return {
        RULES: json.dumps(rules(), ensure_ascii=False, indent=2) + "\n",
        f"{GOLDEN}/pii.json": _lines(pii_cases(count)),
        f"{GOLDEN}/conversation.json": _lines(conversation_cases(count // 4)),
        f"{GOLDEN}/arguments.json": _lines(argument_cases()),
        f"{GOLDEN}/injection.json": _lines(injection_cases(count)),
        f"{GUARDRAIL_GOLDEN}/policies.json": _lines(snapshot.model_dump(mode="json") for snapshot in _snapshots()),
        f"{GUARDRAIL_GOLDEN}/input.json": _lines(guardrail_input_cases(count)),
        f"{GUARDRAIL_GOLDEN}/output.json": _lines(guardrail_output_cases(count)),
        f"{GUARDRAIL_GOLDEN}/tool_calls.json": _lines(guardrail_tool_cases(count // 2)),
    }


def outdated(files: dict[str, str], root: Path = GATEWAY) -> list[str]:
    return [name for name, text in files.items()
            if not (root / name).is_file() or (root / name).read_text(encoding="utf-8") != text]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="Chỉ so với file đang có, không ghi")
    parser.add_argument("--output", type=Path, default=GATEWAY, help="Ghi ra thư mục khác, dùng khi so nhiều ca")
    parser.add_argument("--random", type=int, default=RANDOM_CASES, help="Số ca sinh ngẫu nhiên")
    args = parser.parse_args()
    files = build(args.random)
    if args.check:
        stale = outdated(files, args.output)
        if stale:
            print("Đã cũ, chạy lại python -m scripts.export_safety_golden:", ", ".join(stale))
        return int(bool(stale))
    for name, text in files.items():
        path = args.output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    print(f"Đã ghi {len(files)} file vào {args.output}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
