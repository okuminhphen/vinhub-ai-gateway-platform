package pyjson

import (
	"fmt"
	"strings"
	"unicode"
)

var asRepr = notation{writeRepr, "True", "False", "None", "inf"}

// Repr viết một giá trị đọc bằng Read giống như str() của Python viết dict và list.
func Repr(value any) string {
	var out strings.Builder
	writeValue(&out, value, asRepr)
	return out.String()
}

func writeRepr(out *strings.Builder, text string) {
	quote := '\''
	if strings.Contains(text, "'") && !strings.Contains(text, `"`) {
		quote = '"'
	}
	out.WriteRune(quote)
	for _, char := range text {
		switch {
		case char == quote || char == '\\':
			out.WriteByte('\\')
			out.WriteRune(char)
		case char == '\n':
			out.WriteString(`\n`)
		case char == '\r':
			out.WriteString(`\r`)
		case char == '\t':
			out.WriteString(`\t`)
		case unicode.IsPrint(char):
			out.WriteRune(char)
		case char <= 0xFF:
			fmt.Fprintf(out, `\x%02x`, char)
		case char <= 0xFFFF:
			fmt.Fprintf(out, `\u%04x`, char)
		default:
			fmt.Fprintf(out, `\U%08x`, char)
		}
	}
	out.WriteRune(quote)
}

// IsSpace theo str.isspace của Python: thêm các ký tự phân cách U+001C đến U+001F so với Unicode.
func IsSpace(char rune) bool {
	return unicode.IsSpace(char) || char >= 0x1C && char <= 0x1F
}
