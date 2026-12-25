// Package pyjson đọc và viết JSON giống json.loads và json.dumps(ensure_ascii=False) của Python, để số byte và nội dung
// mà Gateway Go tính ra bằng đúng Gateway Python.
package pyjson

import (
	"encoding/json"
	"fmt"
	"math"
	"strconv"
	"strings"
)

// jsonObject giữ thứ tự khóa như dict của Python: khóa lặp lại thì nhận giá trị sau, giữ vị trí trước.
type jsonObject struct {
	keys   []string
	values map[string]any
}

// MapStrings sửa mọi chuỗi trong một giá trị JSON hợp lệ, khóa giữ nguyên. numbers là true thì sửa cả số. Không có gì đổi
// thì trả đúng văn bản cũ, có thay đổi thì viết lại theo cách Python viết.
func MapStrings(text string, numbers bool, change func(text string) (string, error)) (string, error) {
	value, err := read(text)
	if err != nil {
		return "", err
	}
	changed := false
	value, err = mapJSON(value, numbers, func(old string) (string, error) {
		updated, err := change(old)
		changed = changed || updated != old
		return updated, err
	})
	if err != nil {
		return "", err
	}
	if !changed {
		return text, nil
	}
	var out strings.Builder
	writeJSON(&out, value)
	return out.String(), nil
}

// Format viết lại một giá trị JSON theo cách Python viết: ", " giữa các phần tử, ": " sau khóa.
func Format(text string) (string, error) {
	value, err := read(text)
	if err != nil {
		return "", err
	}
	var out strings.Builder
	writeJSON(&out, value)
	return out.String(), nil
}

// Quote viết một chuỗi JSON.
func Quote(text string) string {
	var out strings.Builder
	writeJSONString(&out, text)
	return out.String()
}

func read(text string) (any, error) {
	decoder := json.NewDecoder(strings.NewReader(text))
	decoder.UseNumber()
	value, err := readJSON(decoder)
	if err != nil {
		return nil, fmt.Errorf("read JSON value: %w", err)
	}
	return value, nil
}

func readJSON(decoder *json.Decoder) (any, error) {
	token, err := decoder.Token()
	if err != nil {
		return nil, err
	}
	switch token {
	case json.Delim('['):
		items := []any{}
		for decoder.More() {
			item, err := readJSON(decoder)
			if err != nil {
				return nil, err
			}
			items = append(items, item)
		}
		_, err = decoder.Token()
		return items, err
	case json.Delim('{'):
		object := jsonObject{values: map[string]any{}}
		for decoder.More() {
			key, err := decoder.Token()
			if err != nil {
				return nil, err
			}
			value, err := readJSON(decoder)
			if err != nil {
				return nil, err
			}
			name, _ := key.(string)
			if _, seen := object.values[name]; !seen {
				object.keys = append(object.keys, name)
			}
			object.values[name] = value
		}
		_, err = decoder.Token()
		return object, err
	}
	return token, nil
}

func mapJSON(value any, numbers bool, change func(text string) (string, error)) (any, error) {
	var err error
	switch value := value.(type) {
	case string:
		return change(value)
	case []any:
		for i := range value {
			if value[i], err = mapJSON(value[i], numbers, change); err != nil {
				return nil, err
			}
		}
	case jsonObject:
		for _, key := range value.keys {
			if value.values[key], err = mapJSON(value.values[key], numbers, change); err != nil {
				return nil, err
			}
		}
	case json.Number:
		if !numbers {
			return value, nil
		}
		text := numberText(value, "inf")
		updated, err := change(text)
		if err != nil || updated == text {
			return value, err
		}
		return updated, nil
	}
	return value, nil
}

func writeJSON(out *strings.Builder, value any) {
	switch value := value.(type) {
	case string:
		writeJSONString(out, value)
	case []any:
		out.WriteByte('[')
		for i, item := range value {
			if i > 0 {
				out.WriteString(", ")
			}
			writeJSON(out, item)
		}
		out.WriteByte(']')
	case jsonObject:
		out.WriteByte('{')
		for i, key := range value.keys {
			if i > 0 {
				out.WriteString(", ")
			}
			writeJSONString(out, key)
			out.WriteString(": ")
			writeJSON(out, value.values[key])
		}
		out.WriteByte('}')
	case json.Number:
		out.WriteString(numberText(value, "Infinity"))
	case bool:
		out.WriteString(strconv.FormatBool(value))
	case nil:
		out.WriteString("null")
	}
}

func writeJSONString(out *strings.Builder, text string) {
	out.WriteByte('"')
	for _, char := range text {
		switch char {
		case '"', '\\':
			out.WriteByte('\\')
			out.WriteRune(char)
		case '\n':
			out.WriteString(`\n`)
		case '\r':
			out.WriteString(`\r`)
		case '\t':
			out.WriteString(`\t`)
		case '\b':
			out.WriteString(`\b`)
		case '\f':
			out.WriteString(`\f`)
		default:
			if char < 0x20 {
				fmt.Fprintf(out, `\u%04x`, char)
			} else {
				out.WriteRune(char)
			}
		}
	}
	out.WriteByte('"')
}

// numberText viết số như Python: số nguyên giữ nguyên, số thực dùng dạng ngắn nhất đọc lại được.
func numberText(number json.Number, infinity string) string {
	text := number.String()
	if !strings.ContainsAny(text, ".eE") {
		if text == "-0" {
			return "0"
		}
		return text
	}
	value, _ := number.Float64() // chỉ lỗi khi quá lớn, lúc đó giá trị là vô cực như Python
	if math.IsInf(value, 0) {
		if value < 0 {
			return "-" + infinity
		}
		return infinity
	}
	if size := math.Abs(value); size != 0 && (size < 1e-4 || size >= 1e16) {
		return strconv.FormatFloat(value, 'e', -1, 64)
	}
	text = strconv.FormatFloat(value, 'f', -1, 64)
	if !strings.Contains(text, ".") {
		text += ".0"
	}
	return text
}
