package main

import (
	"bufio"
	"context"
	"encoding/json"
	"io"
	"strings"
	"testing"
)

func TestRunServesUntilItIsStopped(t *testing.T) {
	ctx, stop := context.WithCancel(t.Context())
	logs, output := io.Pipe()
	done := make(chan error, 1)
	go func() {
		done <- run(ctx, nil, map[string]string{"GATEWAY_ADDRESS": "127.0.0.1:0"}, output)
		_ = output.Close()
	}()
	reader := bufio.NewReader(logs)
	first, err := reader.ReadBytes('\n')
	if err != nil {
		t.Fatal(err)
	}
	var line struct {
		Address     string
		SafetyRules string `json:"safety_rules"`
	}
	if err := json.Unmarshal(first, &line); err != nil || !strings.HasPrefix(line.SafetyRules, "safety-") {
		t.Fatalf("first log line %s: %v", first, err)
	}
	go func() { _, _ = io.Copy(io.Discard, reader) }()

	if err := run(t.Context(), []string{"health"}, map[string]string{"GATEWAY_ADDRESS": line.Address}, io.Discard); err != nil {
		t.Errorf("health command: %v", err)
	}
	stop()
	if err := <-done; err != nil {
		t.Errorf("run = %v", err)
	}
	if err := run(t.Context(), []string{"health"}, map[string]string{"GATEWAY_ADDRESS": line.Address}, io.Discard); err == nil {
		t.Error("health command succeeded after the server stopped")
	}
}

func TestRunRejectsBadStarts(t *testing.T) {
	for name, test := range map[string]struct {
		args    []string
		environ map[string]string
	}{
		"configuration": {nil, map[string]string{"APP_ENV": "prod"}},
		"command":       {[]string{"serve"}, nil},
		"address":       {nil, map[string]string{"GATEWAY_ADDRESS": "127.0.0.1:notaport"}},
		"health target": {[]string{"health"}, map[string]string{"GATEWAY_ADDRESS": "8100"}},
	} {
		if err := run(t.Context(), test.args, test.environ, io.Discard); err == nil {
			t.Errorf("%s: run succeeded", name)
		}
	}
}
