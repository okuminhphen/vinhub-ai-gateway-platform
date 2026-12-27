// Package config đọc cấu hình của Gateway từ biến môi trường.
package config

import (
	"errors"
	"fmt"
	"log/slog"
	"net/url"
	"time"

	"github.com/caarlos0/env/v11"
)

// Environment dùng cùng tên biến và cùng giá trị với FastAPI.
type Environment string

// Các môi trường mà FastAPI cũng nhận.
const (
	Development Environment = "development"
	Test        Environment = "test"
	Production  Environment = "production"
)

// UnmarshalText từ chối giá trị lạ, để gõ sai tên môi trường thì Gateway không khởi động.
func (e *Environment) UnmarshalText(text []byte) error {
	switch value := Environment(text); value {
	case Development, Test, Production:
		*e = value
		return nil
	}
	return fmt.Errorf("must be development, test or production")
}

// Config là toàn bộ cấu hình lúc khởi động.
type Config struct {
	Environment Environment `env:"APP_ENV" envDefault:"development"`
	// Mặc định chỉ nghe trên máy này. Image Docker đặt ":8100".
	Address  string     `env:"GATEWAY_ADDRESS" envDefault:"127.0.0.1:8100"`
	LogLevel slog.Level `env:"GATEWAY_LOG_LEVEL" envDefault:"INFO"`
	// Thời gian chờ request đang chạy khi tắt. Phải dài hơn thời gian tối đa của một request (60 giây).
	ShutdownTimeout time.Duration `env:"GATEWAY_SHUTDOWN_TIMEOUT" envDefault:"70s"`
	// Địa chỉ FastAPI: nơi lấy gói cấu hình và nhận request mà Gateway Go chưa phục vụ được.
	AIServiceURL url.URL `env:"AI_SERVICE_URL" envDefault:"http://127.0.0.1:8000"`

	// Khóa riêng để ký token nội bộ, dạng "kid:base64url".
	InternalAuthSigningKey string `env:"INTERNAL_AUTH_SIGNING_KEY"`

	// Tài khoản này chỉ cần SELECT trên api_keys, applications và provider_credentials.
	DatabaseURL string `env:"DATABASE_URL,notEmpty"`
	// Đặt sao cho tổng số kết nối của FastAPI và các bản Gateway nhỏ hơn max_connections của PostgreSQL.
	DatabasePoolSize int32 `env:"GATEWAY_DATABASE_POOL_MAX_SIZE" envDefault:"10"`
	// Phải là Redis mà FastAPI đang dùng, vì hai bên đếm chung hạn mức.
	RedisURL               string `env:"REDIS_URL"`
	ResponseCacheKey       string `env:"F01_RESPONSE_CACHE_KEY"`
	ResponseCacheURL       string `env:"F01_RESPONSE_CACHE_REDIS_URL"`
	ResponseCacheTimeoutMS int    `env:"F01_RESPONSE_CACHE_TIMEOUT_MS" envDefault:"50"`
	RateLimitPerMinute     int    `env:"GATEWAY_RATE_LIMIT_PER_MINUTE" envDefault:"60"`

	// Thư mục giữ trace khi Redis lỗi. Phải còn nguyên sau khi khởi động lại, nên production phải đặt rõ.
	TraceFolder string `env:"GATEWAY_TRACE_DIR"`

	// Cùng tên và cùng ý nghĩa với FastAPI, tính bằng giây.
	PolicyCacheTTL int `env:"POLICY_CACHE_TTL_S" envDefault:"0"`
	PolicyStaleMax int `env:"POLICY_STALE_MAX_S" envDefault:"60"`

	Router Router

	// Số lỗi liên tiếp để ngừng gọi một provider, và số giây trước khi thử gọi lại.
	CircuitFailures    int `env:"F01_CIRCUIT_FAILURES" envDefault:"5"`
	CircuitOpenSeconds int `env:"F01_CIRCUIT_OPEN_SECONDS" envDefault:"30"`

	VendorKeys VendorKeys
	// Khóa để đọc key mà Admin lưu trên dashboard, giống giá trị của FastAPI.
	KeyEncryptionKeys string `env:"PROVIDER_CREDENTIAL_ENCRYPTION_KEY"`

	// Mức suy luận cho model suy luận của OpenAI. Rỗng thì theo mặc định của từng dòng model.
	ReasoningEffort string `env:"F01_GENERATOR_REASONING_EFFORT"`
	// Máy chủ giả thay cho mọi hãng model. Đọc qua TestProviderServer.
	TestProviderURL url.URL `env:"GATEWAY_TEST_PROVIDER_URL"`
}

// VendorKeys là key của các hãng model đặt trong biến môi trường.
type VendorKeys struct {
	OpenAI    string `env:"OPENAI_API_KEY"`
	Gemini    string `env:"GEMINI_API_KEY"`
	Anthropic string `env:"ANTHROPIC_API_KEY"`
	DeepSeek  string `env:"DEEPSEEK_API_KEY"`
	DashScope string `env:"DASHSCOPE_API_KEY"`
}

// ByReference xếp key theo tên mà gói cấu hình dùng.
func (k VendorKeys) ByReference() map[string]string {
	return map[string]string{
		"OPENAI_API_KEY": k.OpenAI, "GEMINI_API_KEY": k.Gemini, "ANTHROPIC_API_KEY": k.Anthropic,
		"DEEPSEEK_API_KEY": k.DeepSeek, "DASHSCOPE_API_KEY": k.DashScope,
	}
}

// Router là cấu hình gọi router IRT, cùng tên và cùng ý nghĩa với FastAPI.
type Router struct {
	URL          url.URL `env:"ROUTER_URL" envDefault:"http://127.0.0.1:8090"`
	Mode         string  `env:"ROUTER_MODE"`
	TimeoutMS    int     `env:"ROUTER_TIMEOUT_MS" envDefault:"2000"`
	DefaultModel string  `env:"ROUTER_DEFAULT_MODEL"`
	// Danh sách model của router được đọc lại sau thời gian này, tính bằng giây.
	CatalogTTL float64 `env:"ROUTER_CATALOG_TTL_S" envDefault:"60"`
}

// TestProviderServer trả địa chỉ máy chủ giả khi chạy test. Ở môi trường khác luôn trả nil, để không ai đổi được nơi nhận
// key và nội dung bằng một biến môi trường.
func (c Config) TestProviderServer() *url.URL {
	if c.Environment != Test || c.TestProviderURL.Host == "" {
		return nil
	}
	return &c.TestProviderURL
}

// PolicyLease là thời gian được dùng tiếp key và cấu hình đã kiểm tra khi PostgreSQL hoặc FastAPI không trả lời.
// Không bật cache thì không có thời gian này.
func (c Config) PolicyLease() time.Duration {
	if c.PolicyCacheTTL == 0 {
		return 0
	}
	return time.Duration(max(c.PolicyCacheTTL, c.PolicyStaleMax)) * time.Second
}

// Load đọc và kiểm tra cấu hình.
func Load(environ map[string]string) (Config, error) {
	cfg, err := env.ParseAsWithOptions[Config](env.Options{Environment: environ})
	if err != nil {
		return Config{}, fmt.Errorf("read configuration: %w", err)
	}
	if err := cfg.check(); err != nil {
		return Config{}, fmt.Errorf("read configuration: %w", err)
	}
	return cfg, nil
}

func (c Config) check() error {
	target := c.AIServiceURL
	switch {
	case c.ShutdownTimeout <= 0:
		return errors.New("GATEWAY_SHUTDOWN_TIMEOUT must be positive")
	case (target.Scheme != "http" && target.Scheme != "https") || target.Host == "" ||
		target.Path != "" || target.RawQuery != "" || target.User != nil:
		return errors.New("AI_SERVICE_URL must be an http(s) origin such as http://backend:8000")
	case c.DatabasePoolSize < 1:
		return errors.New("GATEWAY_DATABASE_POOL_MAX_SIZE must be positive")
	case c.RateLimitPerMinute < 0 || c.PolicyCacheTTL < 0 || c.PolicyStaleMax < 0:
		return errors.New("GATEWAY_RATE_LIMIT_PER_MINUTE, POLICY_CACHE_TTL_S and POLICY_STALE_MAX_S must not be negative")
	case (c.Router.URL.Scheme != "http" && c.Router.URL.Scheme != "https") || c.Router.URL.Host == "":
		return errors.New("ROUTER_URL must be an http(s) address such as http://router:8090")
	case c.Router.TimeoutMS < 100 || c.Router.TimeoutMS > 30_000 || !(c.Router.CatalogTTL >= 0 && c.Router.CatalogTTL <= 3600):
		return errors.New("ROUTER_TIMEOUT_MS must be from 100 to 30000 and ROUTER_CATALOG_TTL_S from 0 to 3600")
	case c.CircuitFailures < 1 || c.CircuitOpenSeconds < 1:
		return errors.New("F01_CIRCUIT_FAILURES and F01_CIRCUIT_OPEN_SECONDS must be positive")
	case c.Environment == Production && c.RedisURL == "":
		// Không có Redis thì mỗi bên đếm riêng, ứng dụng được gấp đôi hạn mức.
		return errors.New("production requires REDIS_URL")
	case c.Environment == Production && c.TraceFolder == "":
		return errors.New("production requires GATEWAY_TRACE_DIR")
	case c.Environment == Production && c.InternalAuthSigningKey == "":
		return errors.New("production requires INTERNAL_AUTH_SIGNING_KEY")
	}
	return nil
}
