package auth

import (
	"bytes"
	"context"
	"errors"
	"log/slog"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgtype"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/store"
)

type fakeVersions struct{ value string }

func (f *fakeVersions) Current(context.Context) string { return f.value }

type fakeFinder struct {
	row   store.FindKeyRow
	err   error
	calls int
	hash  string
	hook  func()
}

func (f *fakeFinder) FindKey(_ context.Context, hash string) (store.FindKeyRow, error) {
	f.calls++
	f.hash = hash
	if f.hook != nil {
		f.hook()
	}
	return f.row, f.err
}

var (
	activeRow = store.FindKeyRow{ID: "key_1", ApplicationID: "app_1", ApplicationActive: true}
	caller    = Caller{AppID: "app_1", KeyID: "key_1"}
	errDown   = errors.New("connection refused by db.internal:5432")
)

const bearer = "Bearer gw_secret"

func TestAuthenticateReadsTheHeaderLikePython(t *testing.T) {
	for header, valid := range map[string]bool{
		bearer: true, "bearer gw_secret": true, "BEARER gw_secret": true,
		"": false, "Bearer": false, "Bearer ": false, "gw_secret": false, "Basic gw_secret": false, " Bearer gw_secret": false,
	} {
		finder := &fakeFinder{row: activeRow}
		got, err := NewKeys(finder, &fakeVersions{}, time.Minute, slog.New(slog.DiscardHandler)).Authenticate(t.Context(), header)
		if valid && (err != nil || got != caller) || !valid && (!errors.Is(err, ErrInvalidKey) || finder.calls != 0) {
			t.Errorf("%q = %+v, %v after %d lookups", header, got, err, finder.calls)
		}
		// sha256("gw_secret"), giống hash_gateway_key.
		if valid && finder.hash != "e7f078a946435b641cbf0e58980e7f7b20082f00ae234878346b61362d025de2" {
			t.Errorf("hash = %s", finder.hash)
		}
	}
}

func TestAuthenticateRefusals(t *testing.T) {
	disabled := activeRow
	disabled.ApplicationActive = false
	for name, test := range map[string]struct {
		finder fakeFinder
		want   error
	}{
		"unknown key":       {fakeFinder{err: pgx.ErrNoRows}, ErrInvalidKey},
		"disabled app":      {fakeFinder{row: disabled}, ErrAppDisabled},
		"no database":       {fakeFinder{err: errDown}, ErrUnavailable},
		"no table access":   {fakeFinder{err: &pgconn.PgError{Code: "42501"}}, ErrUnavailable},
		"server restarting": {fakeFinder{err: &pgconn.PgError{Code: "57P01"}}, ErrUnavailable},
	} {
		got, err := NewKeys(&test.finder, &fakeVersions{"v1"}, time.Minute, slog.New(slog.DiscardHandler)).Authenticate(t.Context(), bearer)
		if !errors.Is(err, test.want) || got != (Caller{}) {
			t.Errorf("%s = %+v, %v; want %v", name, got, err, test.want)
		}
	}
}

// Key vừa kiểm tra xong được dùng tiếp khi PostgreSQL mất kết nối, trong đúng giới hạn.
func TestLeaseDuringAnOutage(t *testing.T) {
	expiring := activeRow
	expiring.ExpiresAt = pgtype.Timestamptz{Valid: true}
	for name, test := range map[string]struct {
		row     store.FindKeyRow
		before  string // mã phiên bản lúc kiểm tra key
		during  string // mã phiên bản lúc mất kết nối
		wait    time.Duration
		failure error
		allowed bool
	}{
		"just checked":             {activeRow, "v1", "v1", 59 * time.Second, errDown, true},
		"lease is over":            {activeRow, "v1", "v1", time.Minute, errDown, false},
		"key expired meanwhile":    {expiring, "v1", "v1", 10 * time.Second, errDown, false},
		"key not expired yet":      {expiring, "v1", "v1", 9 * time.Second, errDown, true},
		"key or app changed":       {activeRow, "v1", "v2", time.Second, errDown, false},
		"redis unknown meanwhile":  {activeRow, "v1", "", time.Second, errDown, false},
		"redis unknown from start": {activeRow, "", "", time.Second, errDown, false},
		"query itself is broken":   {activeRow, "v1", "v1", time.Second, &pgconn.PgError{Code: "42501"}, false},
	} {
		t.Run(name, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				row := test.row
				if row.ExpiresAt.Valid {
					row.ExpiresAt.Time = time.Now().Add(10 * time.Second)
				}
				finder, versions := &fakeFinder{row: row}, &fakeVersions{test.before}
				keys := NewKeys(finder, versions, time.Minute, slog.New(slog.DiscardHandler))
				if _, err := keys.Authenticate(t.Context(), bearer); err != nil {
					t.Fatal(err)
				}

				time.Sleep(test.wait)
				finder.err, versions.value = test.failure, test.during
				got, err := keys.Authenticate(t.Context(), bearer)

				want := caller
				want.ConfigVersion = test.before
				if test.allowed && (err != nil || got != want) || !test.allowed && !errors.Is(err, ErrUnavailable) {
					t.Errorf("Authenticate = %+v, %v", got, err)
				}
				if _, err := keys.Authenticate(t.Context(), "Bearer another"); !errors.Is(err, ErrUnavailable) {
					t.Errorf("a key without a lease = %v", err)
				}
			})
		})
	}
}

func TestRefusalEndsTheLease(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		finder := &fakeFinder{row: activeRow}
		keys := NewKeys(finder, &fakeVersions{"v1"}, time.Minute, slog.New(slog.DiscardHandler))
		for _, next := range []error{nil, pgx.ErrNoRows, errDown} {
			finder.err = next
			_, err := keys.Authenticate(t.Context(), bearer)
			if next == nil && err != nil || errors.Is(next, errDown) && !errors.Is(err, ErrUnavailable) {
				t.Errorf("after %v: %v", next, err)
			}
		}
	})
}

// Mã đổi trong lúc đang tra key nghĩa là key có thể vừa bị thu hồi, nên lease đó không được dùng.
func TestLeaseUsesTheVersionReadBeforeTheLookup(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		versions := &fakeVersions{"v1"}
		finder := &fakeFinder{row: activeRow, hook: func() { versions.value = "v2" }}
		keys := NewKeys(finder, versions, time.Minute, slog.New(slog.DiscardHandler))
		if _, err := keys.Authenticate(t.Context(), bearer); err != nil {
			t.Fatal(err)
		}
		finder.err = errDown
		if _, err := keys.Authenticate(t.Context(), bearer); !errors.Is(err, ErrUnavailable) {
			t.Errorf("Authenticate = %v", err)
		}
	})
}

func TestOutagePausesLookups(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		log := &bytes.Buffer{}
		finder := &fakeFinder{err: errDown}
		keys := NewKeys(finder, &fakeVersions{}, time.Minute, slog.New(slog.NewJSONHandler(log, nil)))
		for range 3 {
			_, _ = keys.Authenticate(t.Context(), bearer)
		}
		if finder.calls != 1 {
			t.Errorf("%d lookups right after a failure; want 1", finder.calls)
		}
		time.Sleep(outagePause)
		finder.err, finder.row = nil, activeRow
		if got, err := keys.Authenticate(t.Context(), bearer); err != nil || got != caller {
			t.Errorf("after the pause: %+v, %v", got, err)
		}
		if text := log.String(); strings.Contains(text, "db.internal") || strings.Contains(text, "gw_secret") ||
			!strings.Contains(text, `"kind":"connection"`) {
			t.Errorf("log = %s", text)
		}
	})
}

func TestCallerLeavingIsNotAnOutage(t *testing.T) {
	ctx, leave := context.WithCancel(t.Context())
	finder := &fakeFinder{err: context.Canceled, hook: leave}
	keys := NewKeys(finder, &fakeVersions{}, time.Minute, slog.New(slog.DiscardHandler))
	if _, err := keys.Authenticate(ctx, bearer); !errors.Is(err, context.Canceled) {
		t.Errorf("Authenticate = %v", err)
	}
	finder.err, finder.row, finder.hook = nil, activeRow, nil
	if _, err := keys.Authenticate(t.Context(), bearer); err != nil {
		t.Errorf("the next caller got %v", err)
	}
}
