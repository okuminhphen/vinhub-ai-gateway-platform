// Package pyjson đọc và viết JSON giống json.loads và json.dumps(ensure_ascii=False) của Python, để số byte và nội dung
// mà Gateway Go tính ra bằng đúng Gateway Python.
package pyjson

import (
	"encoding/json"
	"fmt"
	"iter"
	"math"
	"slices"
	"strconv"
	"strings"
)

// Object giữ thứ tự khóa như dict của Python: khóa lặp lại thì nhận giá trị sau, giữ vị trí trước.
type Object struct {
	keys   []string
	values map[string]any
}

// Get trả giá trị của key, nil khi không có.
func (o *Object) Get(key string) any { return o.values[key] }

// Has cho biết object có key, kể cả khi giá trị là null.
func (o *Object) Has(key string) bool {
	_, ok := o.values[key]
	return ok
}

// Set thêm hoặc thay giá trị của key.
func (o *Object) Set(key string, value any) {
	if !o.Has(key) {
		o.keys = append(o.keys, key)
	}
	if o.values == nil {
		o.values = map[string]any{}
	}
	o.values[key] = value
}

// Delete bỏ key nếu có.
func (o *Object) Delete(key string) {
	delete(o.values, key)
	o.keys = slices.DeleteFunc(o.keys, func(other string) bool { return other == key })
}

// All duyệt các khóa theo thứ tự.
func (o *Object) All() iter.Seq2[string, any] {
	return func(yield func(string, any) bool) {
		for _, key := range o.keys {
			if !yield(key, o.values[key]) {
				return
			}
		}
	}
}

// Len là số khóa.
func (o *Object) Len() int { return len(o.keys) }

// MarshalJSON để dùng được Object bên trong một giá trị đưa cho encoding/json.
func (o *Object) MarshalJSON() ([]byte, error) {
	var out strings.Builder
	writeValue(&out, o, asJSON)
	return []byte(out.String()), nil
}

// MapStrings sửa mọi chuỗi trong một giá trị JSON hợp lệ, khóa giữ nguyên. numbers là true thì sửa cả số. Không có gì đổi
// thì trả đúng văn bản cũ, có thay đổi thì viết lại theo cách Python viết.
func MapStrings(text string, numbers bool, change func(text string) (string, error)) (string, error) {
	value, err := Read(text)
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
	writeValue(&out, value, asJSON)
	return out.String(), nil
}

// Format viết lại một giá trị JSON theo cách Python viết: ", " giữa các phần tử, ": " sau khóa.
func Format(text string) (string, error) {
	value, err := Read(text)
	if err != nil {
		return "", err
	}
	var out strings.Builder
	writeValue(&out, value, asJSON)
	return out.String(), nil
}

// Quote viết một chuỗi JSON.
func Quote(text string) string {
	var out strings.Builder
	writeJSONString(&out, text)
	return out.String()
}

// Read đọc một giá trị JSON hợp lệ thành string, json.Number, bool, nil, []any hoặc *Object.
func Read(text string) (any, error) {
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
		object := &Object{}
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
			object.Set(name, value)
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
	case *Object:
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

// notation là phần khác nhau giữa json.dumps và repr của Python.
type notation struct {
	text                    func(out *strings.Builder, text string)
	yes, no, null, infinity string
}

var asJSON = notation{writeJSONString, "true", "false", "null", "Infinity"}

func writeValue(out *strings.Builder, value any, as notation) {
	switch value := value.(type) {
	case string:
		as.text(out, value)
	case []any:
		out.WriteByte('[')
		for i, item := range value {
			if i > 0 {
				out.WriteString(", ")
			}
			writeValue(out, item, as)
		}
		out.WriteByte(']')
	case *Object:
		out.WriteByte('{')
		for i, key := range value.keys {
			if i > 0 {
				out.WriteString(", ")
			}
			as.text(out, key)
			out.WriteString(": ")
			writeValue(out, value.values[key], as)
		}
		out.WriteByte('}')
	case json.Number:
		out.WriteString(numberText(value, as.infinity))
	case bool:
		if value {
			out.WriteString(as.yes)
		} else {
			out.WriteString(as.no)
		}
	case nil:
		out.WriteString(as.null)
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
