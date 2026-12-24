// Package config đọc cấu hình của Gateway từ biến môi trường.
package config

import (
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
}

// Load đọc và kiểm tra cấu hình.
func Load(environ map[string]string) (Config, error) {
	cfg, err := env.ParseAsWithOptions[Config](env.Options{Environment: environ})
	if err != nil {
		return Config{}, fmt.Errorf("read configuration: %w", err)
	}
	if cfg.ShutdownTimeout <= 0 {
		return Config{}, fmt.Errorf("read configuration: GATEWAY_SHUTDOWN_TIMEOUT must be positive")
	}
	if target := cfg.AIServiceURL; (target.Scheme != "http" && target.Scheme != "https") || target.Host == "" ||
		target.Path != "" || target.RawQuery != "" || target.User != nil {
		return Config{}, fmt.Errorf("read configuration: AI_SERVICE_URL must be an http(s) origin such as http://backend:8000")
	}
	return cfg, nil
}
