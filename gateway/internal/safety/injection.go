package safety

import (
	"context"
	"strings"

	"golang.org/x/text/unicode/norm"
)

// InjectionFlag là cờ an toàn ghi vào trace khi nghi có prompt injection.
const InjectionFlag = "prompt_injection"

// Ký tự vô hình hay được chèn vào giữa từ để né bộ lọc.
var invisible = strings.NewReplacer("\u200b", "", "\u200c", "", "\u200d", "", "\ufeff", "", "\u00ad", "")

// DetectInjection trả tên các mẫu tấn công khớp trong các đoạn văn, theo thứ tự khai báo.
func (r *Rules) DetectInjection(ctx context.Context, texts []string) ([]string, error) {
	joined := invisible.Replace(norm.NFKC.String(strings.Join(texts, "\n")))
	return matchingNames(ctx, r.injection, []rune(joined))
}

func matchingNames(ctx context.Context, patterns []pattern, text []rune) ([]string, error) {
	var names []string
	for _, item := range patterns {
		found, err := item.matches(ctx, text)
		if err != nil {
			return nil, err
		}
		if found {
			names = append(names, item.name)
		}
	}
	return names, nil
}
