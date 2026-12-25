package trace

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"sync/atomic"
	"time"

	"github.com/redis/go-redis/v9"
)

// Hàng chờ mà FastAPI đọc rồi ghi vào PostgreSQL theo lô (src/services/trace_pipeline.py).
const stream = "vinhub:f04:traces"

const (
	sendTimeout = 250 * time.Millisecond
	// Sau một lần Redis lỗi, ghi thẳng ra file trong khoảng này để request không phải chờ Redis liên tiếp.
	outagePause    = time.Second
	resendInterval = time.Second
	filesPerRead   = 256

	keptSuffix = ".json"
	badSuffix  = ".bad"
)

// ErrUnavailable báo rằng cả Redis và ổ đĩa đều không nhận trace.
var ErrUnavailable = errors.New("no trace store is available")

// Writer gửi trace vào Redis. Redis lỗi thì mỗi trace nằm trong một file cho tới khi Resend gửi được.
//
// Một trace có thể được gửi hai lần, ví dụ khi Redis đã nhận nhưng trả lời quá chậm. FastAPI nhận ra bản trùng theo ID.
type Writer struct {
	client  redis.UniversalClient
	folder  string
	logger  *slog.Logger
	retryAt atomic.Int64 // UnixNano
}

// NewWriter tạo thư mục chứa file tạm và ghi thử, để thiếu quyền ghi thì biết ngay lúc khởi động.
func NewWriter(client redis.UniversalClient, folder string, logger *slog.Logger) (*Writer, error) {
	if err := os.MkdirAll(folder, 0o700); err != nil {
		return nil, fmt.Errorf("create the trace folder: %w", err)
	}
	probe, err := os.CreateTemp(folder, "start.*.tmp")
	if err != nil {
		return nil, fmt.Errorf("write to the trace folder: %w", err)
	}
	if err := errors.Join(probe.Close(), os.Remove(probe.Name())); err != nil {
		return nil, fmt.Errorf("write to the trace folder: %w", err)
	}
	return &Writer{client: client, folder: folder, logger: logger}, nil
}

// Save giữ trace ở nơi chắc chắn rồi mới trả về. Người gọi bỏ đi không làm mất trace.
func (w *Writer) Save(ctx context.Context, record *Record) error {
	ctx = context.WithoutCancel(ctx)
	payload, err := json.Marshal(record)
	if err != nil {
		return fmt.Errorf("write trace %s: %w", record.ID, err)
	}
	if time.Now().UnixNano() >= w.retryAt.Load() {
		if err = w.send(ctx, payload); err == nil {
			return nil
		}
		w.retryAt.Store(time.Now().Add(outagePause).UnixNano())
		w.logger.WarnContext(ctx, "traces are kept on disk", slog.String("reason", "redis is unavailable"))
	}
	if err := w.keep(record.ID, payload); err != nil {
		w.logger.ErrorContext(ctx, "trace was lost", slog.String("request_id", record.ID), slog.String("error", err.Error()))
		return ErrUnavailable
	}
	return nil
}

// send đánh dấu trace là của Go, để FastAPI gửi tiếp sang Langfuse. Trace của Gateway Python thì Python tự gửi.
func (w *Writer) send(ctx context.Context, payload []byte) error {
	ctx, cancel := context.WithTimeout(ctx, sendTimeout)
	defer cancel()
	return w.client.XAdd(ctx, &redis.XAddArgs{Stream: stream, Values: []any{"payload", payload, "source", "go"}}).Err()
}

// keep ghi ra tên tạm rồi mới đổi tên, nên Resend không bao giờ đọc phải file viết dở.
func (w *Writer) keep(id string, payload []byte) error {
	file, err := os.CreateTemp(w.folder, id+".*.tmp")
	if err != nil {
		return err
	}
	_, err = file.Write(payload)
	err = errors.Join(err, file.Sync(), file.Close())
	if err == nil {
		err = os.Rename(file.Name(), filepath.Join(w.folder, id+keptSuffix))
	}
	if err != nil {
		_ = os.Remove(file.Name())
	}
	return err
}

// Resend gửi lại các trace trong thư mục cho tới khi ctx bị hủy. File chưa gửi được thì còn nguyên cho lần chạy sau.
func (w *Writer) Resend(ctx context.Context) {
	ticker := time.NewTicker(resendInterval)
	defer ticker.Stop()
	for {
		sent, err := w.resend(ctx)
		if sent > 0 {
			w.logger.InfoContext(ctx, "kept traces were sent", slog.Int("count", sent))
		}
		if err != nil && !errors.Is(err, errRedis) { // Save đã báo khi Redis lỗi
			w.logger.ErrorContext(ctx, "kept traces cannot be sent", slog.String("error", err.Error()))
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

var errRedis = errors.New("redis is unavailable")

// resend đọc thư mục từng phần, vì sau một lần Redis lỗi lâu có thể có hàng trăm nghìn file.
func (w *Writer) resend(ctx context.Context) (sent int, err error) {
	folder, err := os.Open(w.folder)
	if err != nil {
		return 0, err
	}
	defer func() { _ = folder.Close() }()
	for {
		files, err := folder.ReadDir(filesPerRead)
		if errors.Is(err, io.EOF) {
			return sent, nil
		}
		if err != nil {
			return sent, err
		}
		count, err := w.resendFiles(ctx, files)
		if sent += count; err != nil {
			return sent, err
		}
	}
}

func (w *Writer) resendFiles(ctx context.Context, files []os.DirEntry) (sent int, err error) {
	for _, file := range files {
		if filepath.Ext(file.Name()) != keptSuffix {
			continue
		}
		path := filepath.Join(w.folder, file.Name())
		payload, err := os.ReadFile(path) //nolint:gosec // đường dẫn lấy từ thư mục riêng của Gateway
		switch {
		case errors.Is(err, os.ErrNotExist):
			continue // bản Gateway khác dùng chung thư mục vừa gửi xong
		case err != nil:
			return sent, err
		case !json.Valid(payload):
			// Một trace hỏng làm FastAPI không đọc được cả lô, nên để riêng ra cho người xem.
			w.logger.ErrorContext(ctx, "a kept trace is damaged", slog.String("file", file.Name()))
			if err := os.Rename(path, path+badSuffix); err != nil {
				return sent, err
			}
			continue
		}
		if w.send(ctx, payload) != nil {
			return sent, errRedis // lỗi gốc có thể chứa địa chỉ Redis
		}
		if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
			return sent, err
		}
		sent++
	}
	return sent, nil
}
