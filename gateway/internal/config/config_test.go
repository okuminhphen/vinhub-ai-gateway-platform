package config

import (
	"log/slog"
	"testing"
	"time"
)

func TestDefaultsAreSafeForADeveloperMachine(t *testing.T) {
	cfg, err := Load(map[string]string{})
	want := Config{Development, "127.0.0.1:8100", slog.LevelInfo, 70 * time.Second}
	if err != nil || cfg != want {
		t.Errorf("Load = %+v, %v; want %+v", cfg, err, want)
	}
}

func TestEnvironmentOverridesDefaults(t *testing.T) {
	cfg, err := Load(map[string]string{
		"APP_ENV": "production", "GATEWAY_ADDRESS": ":9000", "GATEWAY_LOG_LEVEL": "debug", "GATEWAY_SHUTDOWN_TIMEOUT": "5s",
	})
	want := Config{Production, ":9000", slog.LevelDebug, 5 * time.Second}
	if err != nil || cfg != want {
		t.Errorf("Load = %+v, %v; want %+v", cfg, err, want)
	}
}

func TestBadValuesStopTheStart(t *testing.T) {
	for name, value := range map[string]string{
		"APP_ENV": "prod", "GATEWAY_LOG_LEVEL": "loud", "GATEWAY_SHUTDOWN_TIMEOUT": "0s",
	} {
		if cfg, err := Load(map[string]string{name: value}); err == nil || cfg != (Config{}) {
			t.Errorf("%s=%s was accepted: %+v", name, value, cfg)
		}
	}
}
