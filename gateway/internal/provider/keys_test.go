package provider

import (
	"bytes"
	"context"
	"encoding/base64"
	"errors"
	"slices"
	"testing"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/store"
)

// Bản mã do cryptography.fernet của Python tạo từ "irt_openai:<ref>:synthetic-managed-key", bằng key là các byte 0–31.
const (
	sealedRef = "credential_abababababababababababababababab"
	sealed    = "gAAAAABlU_EAAAAAAAAAAAAAAAAAAAAAAHNUppvd0tJb86EWe4FosC-2qgry0uDtpXatnceEx9EmP4iGNKcuJekZyn2rxNHadiEAoFopWi" +
		"L7yBeVFcC-O-18H6yBvUqPzDkbkdUQB8b9dU9c1iD7vmJ1M_wnT7NrPLhOaGwBFvQUhhsWgcv-8o0="
)

func encryptionKey(first byte) string {
	secret := make([]byte, 32)
	for i := range secret {
		secret[i] = first + byte(i)
	}
	return base64.URLEncoding.EncodeToString(secret)
}

type sealedKeys struct {
	rows  map[store.FindProviderKeyParams][]byte
	calls int
}

func (s *sealedKeys) FindProviderKey(_ context.Context, reference store.FindProviderKeyParams) ([]byte, error) {
	s.calls++
	if row, ok := s.rows[reference]; ok {
		return slices.Clone(row), nil
	}
	return nil, errors.New("no rows for postgres://user@host")
}

func newTestKeys(t *testing.T, text, encryptionKeys string) (*Keys, *sealedKeys) {
	t.Helper()
	database := &sealedKeys{rows: map[store.FindProviderKeyParams][]byte{
		{Ref: sealedRef, ProviderID: "irt_openai"}: []byte(text),
		{Ref: sealedRef, ProviderID: "irt_google"}: []byte(text),
	}}
	keys, err := NewKeys(map[string]string{"OPENAI_API_KEY": " synthetic-key\n"}, database, encryptionKeys)
	if err != nil {
		t.Fatal(err)
	}
	return keys, database
}

func TestKeyFromTheEnvironment(t *testing.T) {
	keys, database := newTestKeys(t, sealed, "")
	key, err := keys.Key(t.Context(), &runtimeconfig.Model{SecretRef: "OPENAI_API_KEY"})
	if err != nil || key != "synthetic-key" || database.calls != 0 {
		t.Errorf("Key = %q, %v after %d queries; want synthetic-key without a query", key, err, database.calls)
	}
	for _, reference := range []string{"", "GEMINI_API_KEY", "PATH"} {
		if key, err := keys.Key(t.Context(), &runtimeconfig.Model{SecretRef: reference}); !errors.Is(err, errNoKey) {
			t.Errorf("Key(%q) = %q, %v; want errNoKey", reference, key, err)
		}
	}
}

func TestStoredKey(t *testing.T) {
	// Key cũ vẫn đọc được trong lúc xoay khóa.
	keys, database := newTestKeys(t, sealed, encryptionKey(1)+", "+encryptionKey(0))
	for range 2 {
		key, err := keys.Key(t.Context(), &runtimeconfig.Model{SecretRef: sealedRef, ProviderID: "irt_openai"})
		if err != nil || key != "synthetic-managed-key" {
			t.Fatalf("Key = %q, %v; want synthetic-managed-key", key, err)
		}
	}
	if database.calls != 1 {
		t.Errorf("the database was asked %d times, want once", database.calls)
	}
	if key, err := keys.Key(t.Context(), &runtimeconfig.Model{SecretRef: sealedRef, ProviderID: "irt_google"}); !errors.Is(err, errUnreadable) {
		t.Errorf("Key = %q, %v; a key copied to another provider must be refused", key, err)
	}
	missing := &runtimeconfig.Model{SecretRef: sealedRef, ProviderID: "irt_alibaba"}
	if key, err := keys.Key(t.Context(), missing); err != errKeyDatabase { //nolint:errorlint // lỗi gốc không được đi kèm
		t.Errorf("Key = %q, %v; want errKeyDatabase alone", key, err)
	}
}

func TestDamagedStoredKeyIsRefused(t *testing.T) {
	data, err := base64.URLEncoding.DecodeString(sealed)
	if err != nil {
		t.Fatal(err)
	}
	for name, text := range map[string]string{
		"empty": "", "not base64": "@@@@", "short": sealed[:40], "truncated": sealed[:len(sealed)-24],
	} {
		assertUnreadable(t, name, text, encryptionKey(0))
	}
	for i := range data {
		changed := bytes.Clone(data)
		changed[i] ^= 1
		assertUnreadable(t, "changed byte", base64.URLEncoding.EncodeToString(changed), encryptionKey(0))
	}
	assertUnreadable(t, "wrong key", sealed, encryptionKey(1))
	assertUnreadable(t, "no key", sealed, "")
}

func assertUnreadable(t *testing.T, name, text, encryptionKeys string) {
	t.Helper()
	keys, _ := newTestKeys(t, text, encryptionKeys)
	key, err := keys.Key(t.Context(), &runtimeconfig.Model{SecretRef: sealedRef, ProviderID: "irt_openai"})
	if !errors.Is(err, errUnreadable) || key != "" {
		t.Errorf("%s: Key = %q, %v; want errUnreadable", name, key, err)
	}
}

func TestEncryptionKeysAreChecked(t *testing.T) {
	for _, keys := range []string{"short", "AAAA", encryptionKey(0) + ",x"} {
		if _, err := NewKeys(nil, nil, keys); err == nil {
			t.Errorf("NewKeys accepted %q", keys)
		}
	}
}
