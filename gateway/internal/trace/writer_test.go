package trace

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"testing/synctest"
	"time"

	"github.com/redis/go-redis/v9"
)

// fakeRedis giữ các trace đã nhận. down thì mọi lệnh lỗi.
type fakeRedis struct {
	redis.UniversalClient
	down     atomic.Bool
	calls    int
	received []string
}

func (f *fakeRedis) XAdd(ctx context.Context, args *redis.XAddArgs) *redis.StringCmd {
	f.calls++
	cmd := redis.NewStringCmd(ctx)
	switch values, _ := args.Values.([]any); {
	case ctx.Err() != nil:
		cmd.SetErr(ctx.Err())
	case f.down.Load():
		cmd.SetErr(errors.New("dial tcp redis.internal:6379: refused"))
	case args.Stream != "vinhub:f04:traces" || len(values) != 4 || values[0] != "payload" || values[2] != "source" || values[3] != "go":
		cmd.SetErr(errors.New("unexpected command"))
	default:
		payload, _ := values[1].([]byte)
		f.received = append(f.received, string(payload))
	}
	return cmd
}

func newWriter(t *testing.T, client *fakeRedis, logs io.Writer) *Writer {
	t.Helper()
	writer, err := NewWriter(client, filepath.Join(t.TempDir(), "traces"), slog.New(slog.NewJSONHandler(logs, nil)))
	if err != nil {
		t.Fatal(err)
	}
	return writer
}

func kept(t *testing.T, writer *Writer) []string {
	t.Helper()
	files, err := os.ReadDir(writer.folder)
	if err != nil {
		t.Fatal(err)
	}
	names := make([]string, len(files))
	for i, file := range files {
		names[i] = file.Name()
	}
	return names
}

func TestTraceGoesToRedis(t *testing.T) {
	client := &fakeRedis{}
	writer := newWriter(t, client, io.Discard)
	ctx, leave := context.WithCancel(t.Context())
	leave() // người gọi đã bỏ đi, trace vẫn phải được ghi

	if err := writer.Save(ctx, &Record{ID: "req_1"}); err != nil || len(client.received) != 1 || len(kept(t, writer)) != 0 {
		t.Errorf("Save = %v, Redis received %q, kept %q", err, client.received, kept(t, writer))
	}
}

func TestRedisOutageLosesNothing(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		client, logs := &fakeRedis{}, &strings.Builder{}
		client.down.Store(true)
		writer := newWriter(t, client, logs)
		var want []string
		for _, id := range []string{"req_1", "req_2", "req_3"} {
			record := &Record{ID: id, CreatedAt: time.Now()}
			if err := writer.Save(t.Context(), record); err != nil {
				t.Fatal(err)
			}
			data, _ := json.Marshal(record)
			want = append(want, string(data))
		}
		if client.calls != 1 {
			t.Errorf("Redis was tried %d times during the pause", client.calls)
		}
		// Tiến trình chết giữa lúc ghi để lại file tạm. File đó không phải là một trace.
		if err := os.WriteFile(filepath.Join(writer.folder, "req_4.1.tmp"), []byte(`{"id"`), 0o600); err != nil {
			t.Fatal(err)
		}

		ctx, stop := context.WithCancel(t.Context())
		go writer.Resend(ctx)
		time.Sleep(3 * time.Second)
		synctest.Wait() // lượt gửi lại đang chạy phải xong rồi mới được đổi client
		if len(client.received) != 0 || len(kept(t, writer)) != 4 {
			t.Errorf("Redis received %q, kept %q", client.received, kept(t, writer))
		}
		client.down.Store(false)
		time.Sleep(2 * time.Second)
		stop()
		synctest.Wait()

		slices.Sort(client.received)
		if !slices.Equal(client.received, want) {
			t.Errorf("Redis received %q; want %q", client.received, want)
		}
		if left := kept(t, writer); !slices.Equal(left, []string{"req_4.1.tmp"}) {
			t.Errorf("left on disk: %q", left)
		}
		if strings.Contains(logs.String(), "redis.internal") {
			t.Errorf("the log shows the Redis address: %s", logs)
		}
	})
}

func TestNoStoreIsAvailable(t *testing.T) {
	client := &fakeRedis{}
	client.down.Store(true)
	writer := newWriter(t, client, io.Discard)
	if err := os.RemoveAll(writer.folder); err != nil {
		t.Fatal(err)
	}
	if err := writer.Save(t.Context(), &Record{ID: "req_1"}); !errors.Is(err, ErrUnavailable) {
		t.Errorf("Save = %v", err)
	}
}

func TestDamagedFileDoesNotBlockTheOthers(t *testing.T) {
	client := &fakeRedis{}
	writer := newWriter(t, client, io.Discard)
	for name, content := range map[string]string{"req_1.json": `{"id":`, "req_2.json": `{"id":"req_2"}`, "note.txt": "x"} {
		if err := os.WriteFile(filepath.Join(writer.folder, name), []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	if sent, err := writer.resend(t.Context()); sent != 1 || err != nil || client.received[0] != `{"id":"req_2"}` {
		t.Errorf("resend = %d, %v; Redis received %q", sent, err, client.received)
	}
	if left := kept(t, writer); !slices.Equal(left, []string{"note.txt", "req_1.json.bad"}) {
		t.Errorf("left on disk: %q", left)
	}
}

func TestFolderThatCannotBeCreated(t *testing.T) {
	file := filepath.Join(t.TempDir(), "file")
	if err := os.WriteFile(file, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := NewWriter(&fakeRedis{}, filepath.Join(file, "traces"), slog.New(slog.DiscardHandler)); err == nil {
		t.Error("NewWriter accepted a folder inside a file")
	}
}
