package routing

import (
	"sync"
	"time"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/provider"
)

// Breaker ngắt các provider đang lỗi liên tiếp để request không phải chờ chúng. Mọi request dùng chung một Breaker.
type Breaker struct {
	failures int
	openFor  time.Duration

	mu       sync.Mutex
	circuits map[string]*circuit
}

type circuit struct {
	// generation tăng mỗi khi mạch đóng hoặc mở, để kết quả của lượt gọi cũ không ảnh hưởng trạng thái mới.
	generation int
	failures   int
	openUntil  time.Time // zero khi mạch đang đóng
	probing    bool
}

// NewBreaker mở mạch của một provider sau số lỗi liên tiếp là failures, rồi cho thử lại sau openFor.
func NewBreaker(failures int, openFor time.Duration) *Breaker {
	return &Breaker{failures: failures, openFor: openFor, circuits: map[string]*circuit{}}
}

// Open là các provider chưa được gọi lại lúc này.
func (b *Breaker) Open() map[string]bool {
	b.mu.Lock()
	defer b.mu.Unlock()
	open := map[string]bool{}
	for id, state := range b.circuits {
		if time.Now().Before(state.openUntil) {
			open[id] = true
		}
	}
	return open
}

// acquire xin phép gọi provider. Hết thời gian ngắt thì chỉ một request được gọi thử.
func (b *Breaker) acquire(providerID string) (generation int, ok bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	state := b.circuits[providerID]
	if state == nil {
		state = &circuit{}
		b.circuits[providerID] = state
	}
	if !state.openUntil.IsZero() {
		if time.Now().Before(state.openUntil) || state.probing {
			return 0, false
		}
		state.probing = true
	}
	return state.generation, true
}

// finish ghi nhận kết quả của một lượt đã được acquire cho phép.
func (b *Breaker) finish(providerID string, generation int, attempt *Attempt) {
	b.mu.Lock()
	defer b.mu.Unlock()
	state := b.circuits[providerID]
	if state.generation != generation {
		return
	}
	state.probing = false
	if failure := attempt.Failure; failure == provider.Timeout || failure == provider.ServerError || failure == provider.Connection {
		state.failures++
		if state.failures >= b.failures {
			state.generation++
			state.openUntil = time.Now().Add(b.openFor)
		}
		return
	}
	// Lỗi do request hoặc do key không nói lên rằng provider đã chạy lại được, nên không đóng mạch.
	if attempt.Status == StatusSuccess || attempt.Status == StatusError && state.openUntil.IsZero() {
		state.failures = 0
		if !state.openUntil.IsZero() {
			state.generation++
			state.openUntil = time.Time{}
		}
	}
}
