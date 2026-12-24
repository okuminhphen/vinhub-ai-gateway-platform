package config

import (
	"log/slog"
	"net/url"
	"testing"
	"time"
)

func TestDefaultsAreSafeForADeveloperMachine(t *testing.T) {
	cfg, err := Load(map[string]string{})
	want := Config{Development, "127.0.0.1:8100", slog.LevelInfo, 70 * time.Second, url.URL{Scheme: "http", Host: "127.0.0.1:8000"}}
	if err != nil || cfg != want {
		t.Errorf("Load = %+v, %v; want %+v", cfg, err, want)
	}
}

func TestEnvironmentOverridesDefaults(t *testing.T) {
	cfg, err := Load(map[string]string{
		"APP_ENV": "production", "GATEWAY_ADDRESS": ":9000", "GATEWAY_LOG_LEVEL": "debug", "GATEWAY_SHUTDOWN_TIMEOUT": "5s",
		"AI_SERVICE_URL": "https://backend.test",
	})
	want := Config{Production, ":9000", slog.LevelDebug, 5 * time.Second, url.URL{Scheme: "https", Host: "backend.test"}}
	if err != nil || cfg != want {
		t.Errorf("Load = %+v, %v; want %+v", cfg, err, want)
	}
}

func TestBadValuesStopTheStart(t *testing.T) {
	for _, bad := range [][2]string{
		{"APP_ENV", "prod"}, {"GATEWAY_LOG_LEVEL", "loud"}, {"GATEWAY_SHUTDOWN_TIMEOUT", "0s"},
		{"AI_SERVICE_URL", "backend:8000"}, {"AI_SERVICE_URL", "http://"}, {"AI_SERVICE_URL", "http://backend/v1"},
	} {
		if cfg, err := Load(map[string]string{bad[0]: bad[1]}); err == nil || cfg != (Config{}) {
			t.Errorf("%s=%s was accepted: %+v", bad[0], bad[1], cfg)
		}
	}
}
