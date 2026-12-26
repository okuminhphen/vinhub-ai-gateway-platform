package provider

import (
	"encoding/json"
	"errors"
	"maps"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/pyjson"
)

// Khai báo tool của Gemini chỉ nhận một phần JSON Schema: không có $ref, không có danh sách kiểu, null phải viết thành
// nullable. Các luật dưới đây theo LiteLLM để model nhận cùng một schema dù request đi qua Go hay Python.

const (
	// $ref lặp nhiều tầng có thể nở ra gấp bội. Schema thật chỉ có vài trăm node.
	maxSchemaNodes = 20_000
	// Gemini từ chối request có tổng độ dài enum quá lớn khi trong đó có enum số nguyên.
	maxEnumCharacters = 2000
	maxExactInteger   = 1<<53 - 1
)

var errUnsupportedSchema = errors.New("the tool schema cannot be written for Gemini")

type geminiDeclaration struct {
	Name        string         `json:"name"`
	Description *string        `json:"description,omitempty"`
	Parameters  *pyjson.Object `json:"parameters,omitempty"`
}

func geminiDeclarations(tools json.RawMessage) ([]geminiDeclaration, error) {
	writer := schemaWriter{integerEnums: true}
	declarations, err := writer.declarations(tools)
	if writer.wroteIntegerEnum && writer.enumCharacters > maxEnumCharacters {
		writer = schemaWriter{}
		return writer.declarations(tools)
	}
	return declarations, err
}

// schemaWriter đổi các schema của một request.
type schemaWriter struct {
	integerEnums     bool // có gửi enum số nguyên hay không
	wroteIntegerEnum bool
	enumCharacters   int
	nodes            int
}

func (w *schemaWriter) declarations(tools json.RawMessage) ([]geminiDeclaration, error) {
	var asked []struct {
		Function struct {
			Name        string          `json:"name"`
			Description *string         `json:"description"`
			Parameters  json.RawMessage `json:"parameters"`
		} `json:"function"`
	}
	if err := json.Unmarshal(tools, &asked); err != nil {
		return nil, err
	}
	declarations := make([]geminiDeclaration, len(asked))
	for i, tool := range asked {
		declarations[i] = geminiDeclaration{Name: tool.Function.Name, Description: tool.Function.Description}
		if len(tool.Function.Parameters) == 0 || string(tool.Function.Parameters) == "null" {
			continue
		}
		schema, err := pyjson.Read(string(tool.Function.Parameters))
		if err != nil {
			return nil, err
		}
		if declarations[i].Parameters, err = w.write(schema, schemaScope{}); err != nil {
			return nil, err
		}
	}
	return declarations, nil
}

// schemaScope giữ các định nghĩa mà $ref trỏ tới được, và tên những định nghĩa đang mở để dừng ở schema đệ quy.
type schemaScope struct {
	definitions map[string]any
	open        []string
}

// resolve đi theo $ref tới định nghĩa. $ref không có định nghĩa hoặc trỏ lại định nghĩa đang mở thì trả chính node đó.
func (s schemaScope) resolve(value any) (*pyjson.Object, schemaScope, error) {
	for {
		node, ok := value.(*pyjson.Object)
		if !ok {
			return nil, s, errUnsupportedSchema
		}
		for _, key := range []string{"$defs", "definitions"} {
			if own, ok := node.Get(key).(*pyjson.Object); ok {
				merged := maps.Clone(s.definitions)
				if merged == nil {
					merged = map[string]any{}
				}
				maps.Insert(merged, own.All())
				s.definitions = merged
			}
		}
		reference, _ := node.Get("$ref").(string)
		name := reference[strings.LastIndexByte(reference, '/')+1:]
		target, found := s.definitions[name]
		if !found || slices.Contains(s.open, name) {
			return node, s, nil
		}
		s.open = append(slices.Clip(s.open), name)
		value = target
	}
}

// write trả schema viết lại cho Gemini. Schema gốc giữ nguyên vì một định nghĩa có thể được dùng ở nhiều chỗ.
func (w *schemaWriter) write(value any, scope schemaScope) (*pyjson.Object, error) {
	if w.nodes++; w.nodes > maxSchemaNodes {
		return nil, errUnsupportedSchema
	}
	node, scope, err := scope.resolve(value)
	if err != nil {
		return nil, err
	}
	if branches := schemaBranches(node); len(branches) > 0 {
		return w.writeBranches(node, branches, scope)
	}

	written := &pyjson.Object{}
	for _, field := range []string{
		"title", "description", "default", "example", "nullable", "pattern", "minimum", "maximum", "minLength",
		"maxLength", "minItems", "maxItems", "minProperties", "maxProperties", "propertyOrdering",
	} {
		if node.Has(field) {
			written.Set(field, node.Get(field))
		}
	}
	if format := node.Get("format"); format == "enum" || format == "date-time" {
		written.Set("format", format)
	}
	kind := schemaType(node)
	if values, ok := node.Get("enum").([]any); ok {
		if values, ok = w.enum(kind, values); ok {
			written.Set("enum", values)
		}
	}
	if err := w.writeItems(written, node.Get("items"), kind, scope); err != nil {
		return nil, err
	}
	if required := node.Get("required"); required != nil {
		written.Set("required", required)
	}
	if properties := node.Get("properties"); properties != nil {
		kind = "object"
		if err := w.writeProperties(written, properties, scope); err != nil {
			return nil, err
		}
	}
	if kind == "" && !node.Has("oneOf") && !node.Has("allOf") {
		kind = "object"
	}
	if kind != "" {
		written.Set("type", kind)
	}
	return written, nil
}

func (w *schemaWriter) writeItems(written *pyjson.Object, items any, kind string, scope schemaScope) error {
	if items == nil {
		if !strings.EqualFold(kind, "array") {
			return nil
		}
		items = &pyjson.Object{} // Gemini đòi mọi mảng phải khai báo kiểu phần tử
	}
	schema, err := w.write(items, scope)
	written.Set("items", schema)
	return err
}

func (w *schemaWriter) writeProperties(written *pyjson.Object, value any, scope schemaScope) error {
	properties, ok := value.(*pyjson.Object)
	if !ok {
		return errUnsupportedSchema
	}
	if properties.Len() == 0 { // Gemini từ chối properties rỗng
		written.Delete("required")
		return nil
	}
	schemas := &pyjson.Object{}
	for name, property := range properties.All() {
		schema, err := w.write(property, scope)
		if err != nil {
			return err
		}
		schemas.Set(name, schema)
	}
	written.Set("properties", schemas)
	return nil
}

// writeBranches viết một node có nhiều nhánh. Gemini không nhận trường nào khác bên cạnh anyOf, nên tiêu đề và mô tả được
// chuyển xuống từng nhánh.
func (w *schemaWriter) writeBranches(node *pyjson.Object, branches []any, scope schemaScope) (*pyjson.Object, error) {
	inherited := &pyjson.Object{}
	for _, field := range []string{"title", "description"} {
		if text, _ := node.Get(field).(string); text != "" {
			inherited.Set(field, text)
		}
	}
	type resolved struct {
		node  *pyjson.Object
		scope schemaScope
	}
	var all, kept []resolved
	for _, value := range branches {
		branch, inner, err := scope.resolve(value)
		if err != nil {
			return nil, err
		}
		all = append(all, resolved{branch, inner})
		if schemaType(branch) != "null" {
			kept = append(kept, all[len(all)-1])
		}
	}
	if len(kept) < len(all) {
		inherited.Set("nullable", true)
	}
	if len(kept) == 0 {
		kept = all[:1]
	}
	written := make([]any, len(kept))
	for i, branch := range kept {
		own := &pyjson.Object{}
		for _, source := range []*pyjson.Object{branch.node, inherited} {
			for key, value := range source.All() {
				own.Set(key, value)
			}
		}
		schema, err := w.write(own, branch.scope)
		if err != nil {
			return nil, err
		}
		written[i] = schema
	}
	result := &pyjson.Object{}
	result.Set("anyOf", written)
	return result, nil
}

// schemaBranches trả các nhánh anyOf. Khi type là một danh sách thì mỗi kiểu thành một nhánh.
func schemaBranches(node *pyjson.Object) []any {
	kinds, _ := node.Get("type").([]any)
	if len(kinds) < 2 {
		branches, _ := node.Get("anyOf").([]any)
		return branches
	}
	branches := make([]any, len(kinds))
	for i, kind := range kinds {
		branch := &pyjson.Object{}
		branch.Set("type", kind)
		switch kind {
		case "object", "array":
			for _, field := range []string{
				"properties", "required", "items", "minItems", "maxItems", "minProperties", "maxProperties",
			} {
				if node.Has(field) {
					branch.Set(field, node.Get(field))
				}
			}
		case "integer":
			if values, ok := node.Get("enum").([]any); ok {
				branch.Set("enum", slices.DeleteFunc(slices.Clone(values), func(value any) bool { return value == nil }))
			}
		}
		branches[i] = branch
	}
	return branches
}

func schemaType(node *pyjson.Object) string {
	kind := node.Get("type")
	if kinds, ok := kind.([]any); ok && len(kinds) == 1 {
		kind = kinds[0]
	}
	text, _ := kind.(string)
	return text
}

// enum trả các giá trị mà Gemini nhận. Gemini chỉ có enum của chuỗi và số nguyên, giá trị số nguyên cũng viết thành chuỗi.
func (w *schemaWriter) enum(kind string, values []any) ([]any, bool) {
	written := make([]any, len(values))
	switch {
	case strings.EqualFold(kind, "string"):
		for i, value := range values {
			if value != "" { // Gemini từ chối chuỗi rỗng, null thì được
				written[i] = value
			}
		}
	case strings.EqualFold(kind, "integer") && w.integerEnums && len(values) > 0:
		for i, value := range values {
			text, ok := exactInteger(value)
			if !ok {
				return nil, false
			}
			written[i] = text
		}
		w.wroteIntegerEnum = true
	default:
		return nil, false
	}
	for _, value := range written {
		if text, ok := value.(string); ok {
			w.enumCharacters += utf8.RuneCountInString(text)
		} else {
			w.enumCharacters += len("null")
		}
	}
	return written, true
}

var shortInteger = regexp.MustCompile(`^-?[0-9]{1,16}$`)

func exactInteger(value any) (string, bool) {
	text, ok := value.(string)
	if number, isNumber := value.(json.Number); isNumber {
		text, ok = number.String(), true
	}
	if !ok || !shortInteger.MatchString(text) {
		return "", false
	}
	number, err := strconv.ParseInt(text, 10, 64)
	if err != nil || number < -maxExactInteger || number > maxExactInteger {
		return "", false
	}
	return strconv.FormatInt(number, 10), true
}
