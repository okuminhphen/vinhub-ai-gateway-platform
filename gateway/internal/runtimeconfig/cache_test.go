package runtimeconfig

import "testing"

func TestResponseCacheCompatibility(t *testing.T) {
	for _, tc := range []struct {
		name   string
		local  bool
		change func(*Config)
		want   string
	}{
		{"ready", true, func(*Config) {}, ""},
		{"no key", false, func(*Config) {}, "response_cache"},
		{"old bundle", true, func(c *Config) { c.ResponseCache = nil }, "response_cache"},
		{"no activation", true, func(c *Config) { c.ActivationID = "" }, "response_cache"},
		{"no policy", true, func(c *Config) { c.PolicyVersion = "" }, "response_cache"},
		{"no fingerprint", true, func(c *Config) { c.ResponseCache.Fingerprint = "" }, "response_cache"},
		{"no auto fingerprint", true, func(c *Config) { c.ResponseCache.AutoFingerprint = "" }, "response_cache"},
		{"unconfigured backend", true, func(c *Config) { c.ResponseCache.Ready = false }, "response_cache"},
		{"no ttl", true, func(c *Config) { c.ResponseCache.TTLSeconds = 0 }, "response_cache"},
		{"excessive ttl", true, func(c *Config) { c.ResponseCache.TTLSeconds = 86401 }, "response_cache"},
		{"experiment", true, func(c *Config) { c.Unsupported = append(c.Unsupported, "routing_experiment") }, "routing_experiment"},
		{"fault injection", true, func(c *Config) { c.Unsupported = append(c.Unsupported, "fault_injection") }, "fault_injection"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			c := Config{PolicyVersion: "v1", ActivationID: "x", Unsupported: []string{"response_cache"}, ResponseCache: &ResponseCache{Ready: true, Fingerprint: "fp", AutoFingerprint: "auto", TTLSeconds: 60}}
			tc.change(&c)
			c.EnableResponseCache(tc.local)
			if tc.want == "" && len(c.Unsupported) != 0 || tc.want != "" && (len(c.Unsupported) != 1 || c.Unsupported[0] != tc.want) {
				t.Fatalf("unsupported = %v", c.Unsupported)
			}
		})
	}
}
